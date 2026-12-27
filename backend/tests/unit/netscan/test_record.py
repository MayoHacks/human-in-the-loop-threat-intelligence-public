"""The scan record (ADR-0032 D8): append-only, no scan content, and refusals cannot flood it."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.clock import FixedClock
from app.netobs.records import ATTESTATION_TEXT
from app.netscan.errors import RefusalReason
from app.netscan.record import (
    MAX_REFUSAL_BYTES,
    SCAN_RECORD_FILE,
    ScanRecord,
    read_attempts,
)

START = datetime(2026, 11, 27, 12, 0, 0, tzinfo=UTC)


def _lines(root: Path) -> list[dict[str, object]]:
    path = root / SCAN_RECORD_FILE
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def _record(tmp_path: Path) -> tuple[ScanRecord, FixedClock]:
    clock = FixedClock(START)
    return ScanRecord(tmp_path, clock), clock


def test_a_finished_attempt_has_a_start_and_a_finish_entry(tmp_path: Path) -> None:
    record, clock = _record(tmp_path)
    record.start(scan_id="a1", profile="quick", target="10.99.5.0/24", nmap_version="7.94")
    clock.advance(timedelta(seconds=90))
    record.finish(scan_id="a1", outcome="done", import_sha256="f" * 64)

    start, finish = _lines(tmp_path)
    assert start["kind"] == "start" and finish["kind"] == "finish"
    assert start["attestation"] == ATTESTATION_TEXT
    assert start["target"] == "10.99.5.0/24" and start["nmap_version"] == "7.94"
    assert finish["outcome"] == "done" and finish["import_sha256"] == "f" * 64
    (attempt,) = read_attempts(tmp_path)
    assert attempt.outcome == "done" and attempt.import_sha256 == "f" * 64
    assert attempt.started_at != attempt.finished_at


def test_a_start_with_no_finish_reads_back_as_interrupted(tmp_path: Path) -> None:
    record, _ = _record(tmp_path)
    record.start(scan_id="a1", profile="standard", target="10.99.5.0/28", nmap_version="7.94")
    (attempt,) = read_attempts(tmp_path)
    assert attempt.outcome == "interrupted"
    assert attempt.finished_at is None and attempt.import_sha256 is None


def test_attempts_are_listed_oldest_first_and_a_failed_one_has_no_import(tmp_path: Path) -> None:
    record, _ = _record(tmp_path)
    record.start(scan_id="a1", profile="quick", target="10.99.5.0/24", nmap_version="7.94")
    record.finish(scan_id="a1", outcome="failed", import_sha256=None)
    record.start(scan_id="a2", profile="quick", target="10.99.5.0/24", nmap_version="7.94")
    record.finish(scan_id="a2", outcome="imported_not_assessed", import_sha256="e" * 64)
    first, second = read_attempts(tmp_path)
    assert (first.scan_id, first.outcome, first.import_sha256) == ("a1", "failed", None)
    assert (second.scan_id, second.outcome) == ("a2", "imported_not_assessed")


def test_the_file_is_only_ever_appended_to(tmp_path: Path) -> None:
    record, _ = _record(tmp_path)
    record.start(scan_id="a1", profile="quick", target="10.99.5.0/24", nmap_version="7.94")
    first = (tmp_path / SCAN_RECORD_FILE).read_bytes()
    record.finish(scan_id="a1", outcome="cancelled", import_sha256=None)
    assert (tmp_path / SCAN_RECORD_FILE).read_bytes().startswith(first)


def test_a_refused_attempt_writes_only_a_fixed_reason(tmp_path: Path) -> None:
    record, _ = _record(tmp_path)
    record.refused("target_malformed")
    (entry,) = _lines(tmp_path)
    assert set(entry) == {"kind", "reason", "at", "count"}
    assert entry["reason"] == "target_malformed" and entry["count"] == 1
    assert read_attempts(tmp_path) == ()  # a refusal is not an attempt that ran


def test_ten_thousand_refusals_in_a_minute_write_one_line_not_ten_thousand(tmp_path: Path) -> None:
    record, _ = _record(tmp_path)
    for _ in range(10_000):
        record.refused("attestation_missing")
    assert len(_lines(tmp_path)) == 1


def test_the_next_minute_adds_one_line_carrying_the_suppressed_count(tmp_path: Path) -> None:
    record, clock = _record(tmp_path)
    for _ in range(50):
        record.refused("target_malformed")
    clock.advance(timedelta(seconds=61))
    record.refused("target_malformed")
    kinds = [(line["kind"], line.get("count")) for line in _lines(tmp_path)]
    assert kinds == [("refused", 1), ("refused_more", 49), ("refused", 1)]


def test_each_reason_is_coalesced_separately(tmp_path: Path) -> None:
    record, _ = _record(tmp_path)
    reasons: list[RefusalReason] = ["target_malformed", "attestation_missing", "nmap_missing"]
    for reason in reasons:
        for _ in range(5):
            record.refused(reason)
    assert [line["reason"] for line in _lines(tmp_path)] == reasons


def test_flush_writes_the_pending_count_once(tmp_path: Path) -> None:
    record, _ = _record(tmp_path)
    for _ in range(4):
        record.refused("scan_already_running")
    record.flush()
    record.flush()
    assert [(line["kind"], line.get("count")) for line in _lines(tmp_path)] == [
        ("refused", 1),
        ("refused_more", 3),
    ]


def test_a_sustained_flood_stays_bounded_by_the_size_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.netscan.record.MAX_REFUSAL_BYTES", 20_000)
    record, clock = _record(tmp_path)
    reasons: list[RefusalReason] = ["target_malformed", "attestation_missing", "nmap_missing"]
    for _ in range(300):
        for reason in reasons:
            record.refused(reason)
        clock.advance(timedelta(seconds=61))
    size = (tmp_path / SCAN_RECORD_FILE).stat().st_size
    assert 20_000 <= size < 20_000 + 1024


def test_real_attempts_are_still_recorded_when_the_file_is_over_the_cap(tmp_path: Path) -> None:
    record, _ = _record(tmp_path)
    filler = "x" * MAX_REFUSAL_BYTES + "\n"
    (tmp_path / SCAN_RECORD_FILE).write_text(filler, encoding="utf-8", newline="\n")
    record.refused("target_malformed")
    assert (tmp_path / SCAN_RECORD_FILE).stat().st_size == MAX_REFUSAL_BYTES + 1
    record.start(scan_id="a1", profile="quick", target="10.99.5.0/24", nmap_version="7.94")
    assert read_attempts(tmp_path)[0].scan_id == "a1"


def test_garbage_lines_are_skipped_when_reading(tmp_path: Path) -> None:
    record, _ = _record(tmp_path)
    record.start(scan_id="a1", profile="quick", target="10.99.5.0/24", nmap_version="7.94")
    with (tmp_path / SCAN_RECORD_FILE).open("a", encoding="utf-8") as handle:
        handle.write('not json\n[1, 2]\n{"kind": "start"}\n')
    assert [a.scan_id for a in read_attempts(tmp_path)] == ["a1"]


def test_a_missing_record_reads_as_no_attempts(tmp_path: Path) -> None:
    assert read_attempts(tmp_path) == ()


def test_a_symlinked_or_non_regular_record_stops_a_real_attempt_but_not_a_refusal(
    tmp_path: Path,
) -> None:
    (tmp_path / SCAN_RECORD_FILE).mkdir()
    record, _ = _record(tmp_path)
    with pytest.raises(OSError):
        record.start(scan_id="a1", profile="quick", target="10.99.5.0/24", nmap_version="7.94")
    with pytest.raises(OSError):
        record.refused("target_malformed")  # the manager suppresses this one; the record reports it


def test_a_partial_last_line_is_not_merged_into_the_next_entry(tmp_path: Path) -> None:
    (tmp_path / SCAN_RECORD_FILE).write_text('{"kind":"start","scan_id":"old', encoding="utf-8")
    record, _ = _record(tmp_path)
    record.start(scan_id="a1", profile="quick", target="10.99.5.0/24", nmap_version="7.94")
    assert [a.scan_id for a in read_attempts(tmp_path)] == ["a1"]


def test_a_failed_finish_may_carry_a_fixed_reason_and_a_number_and_nothing_else(
    tmp_path: Path,
) -> None:
    record, _ = _record(tmp_path)
    record.start(scan_id="a1", profile="quick", target="10.99.5.0/24", nmap_version="7.94")
    record.finish(
        scan_id="a1", outcome="failed", import_sha256=None, failure="nmap_exit_error", exit_code=1
    )
    _, finish = _lines(tmp_path)
    assert (finish["failure"], finish["exit_code"]) == ("nmap_exit_error", 1)
    assert set(finish) == {
        "kind",
        "scan_id",
        "at",
        "outcome",
        "import_sha256",
        "failure",
        "exit_code",
    }


def test_a_finish_without_a_failure_adds_neither_field(tmp_path: Path) -> None:
    record, _ = _record(tmp_path)
    record.start(scan_id="a1", profile="quick", target="10.99.5.0/24", nmap_version="7.94")
    record.finish(scan_id="a1", outcome="done", import_sha256="f" * 64)
    _, finish = _lines(tmp_path)
    assert "failure" not in finish and "exit_code" not in finish
