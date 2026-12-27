"""Local reports (18H; ADR-0018 and ADR-0030 amendments of 2026-11-24). Synthetic data only.

Imports come from the real importer (the synthetic Nmap fixture) in a temporary directory, and the
saved assessment is the real one with two findings added by hand: a possible
known-exploited match on the web host (it carries a CVE, so its report needs the data notice) and
a baseline deviation on the database host (it does not).
"""

import hashlib
import json
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from app.clock import FixedClock
from app.netobs import labels, reader, reports
from app.netobs.assess.compose import assess_with_rules
from app.netobs.assess.records import Finding, SnapshotDates
from app.netobs.assess.store import save_assessment
from app.netobs.data_notice import DATA_NOTICE
from app.netobs.importer import import_nmap_file

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "netobs" / "synthetic_nmap.xml"
_START = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
WEB, DB = "192.0.2.10", "192.0.2.20"


@pytest.fixture(autouse=True)
def _passive_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")


def _clock(offset_seconds: int = 0) -> FixedClock:
    return FixedClock(_START + timedelta(seconds=offset_seconds))


def _prepare(out: Path, *, save: bool = True, snapshots: bool = True) -> tuple[str, dict[str, str]]:
    """Imports the fixture and saves an assessment with findings on two assets."""
    sha = import_nmap_file(
        FIXTURE, attested=True, clock=_clock(), output_root=out
    ).manifest.source_sha256
    base = assess_with_rules(
        reader.load_import(sha, out),
        None,
        snapshots=SnapshotDates(kev=date(2026, 11, 1), nvd=date(2026, 11, 2))
        if snapshots
        else SnapshotDates(),
    )
    kev = Finding(
        category="kev_version_match",
        rule="kev-version-match-v1",
        confidence="high",
        evidence=("cve:CVE-0000-00099", "service:tcp/443", "match:exact:1.18.0"),
    )
    deviation = Finding(
        category="baseline_deviation",
        rule="baseline-deviation-v2",
        confidence="high",
        evidence=("new-port:tcp/49152",),
    )
    changed = tuple(
        item.model_copy(update={"findings": (kev,)})
        if item.address == WEB
        else item.model_copy(update={"findings": (deviation,)})
        if item.address == DB
        else item
        for item in base.assessments
    )
    if save:
        save_assessment(
            base.model_copy(update={"assessments": changed}), clock=_clock(), output_root=out
        )
    ids = {item.address: item.asset_id for item in base.assessments}
    return sha, ids


def test_a_report_copies_the_assessment_and_is_named_by_its_own_hash(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)

    report = reports.create_report(
        sha,
        ids[WEB],
        ("kev_version_match",),
        "  Looked at this one.  ",
        clock=_clock(60),
        root=tmp_path,
    )

    assert report.import_id == sha and report.note == "Looked at this one."
    assert report.asset.address == WEB and report.asset.subnet == "192.0.2.0/24"
    assert report.asset.hostnames == ("web-1.lab.example",)
    assert [f.category for f in report.findings] == ["kev_version_match"]
    assert report.findings[0].evidence[0] == "cve:CVE-0000-00099"  # copied, not typed
    assert report.device_type is not None and report.display_status in report.statuses
    assert report.assessment.snapshot_kev == date(2026, 11, 1)
    assert "device-type" in report.assessment.rule_versions
    assert report.created_at == _START + timedelta(seconds=60)
    path = tmp_path / "reports" / sha / f"{report.report_id}.json"
    assert path.is_file()
    stored = json.loads(path.read_text("utf-8"))
    assert stored["report_id"] == report.report_id
    assert hashlib.sha256(reports._canonical(report)).hexdigest() == report.report_id
    assert reports.load_report(sha, report.report_id, tmp_path) == report


def test_only_the_chosen_categories_are_recorded(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    note_only = reports.create_report(
        sha, ids[WEB], (), "no category, just a note", clock=_clock(), root=tmp_path
    )
    assert note_only.findings == ()
    chosen = reports.create_report(
        sha, ids[DB], ("baseline_deviation",), "", clock=_clock(1), root=tmp_path
    )
    assert [f.category for f in chosen.findings] == ["baseline_deviation"]
    assert chosen.note == ""


def test_a_bad_choice_is_refused_and_writes_nothing(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)

    def refuse(asset: str, categories: tuple[str, ...], note: str) -> None:
        with pytest.raises(reports.ReportInvalidError):
            reports.create_report(sha, asset, categories, note, clock=_clock(), root=tmp_path)

    refuse("not-an-asset", (), "note")  # an asset that is not in the import
    refuse(ids[WEB], ("baseline_deviation",), "")  # a category that asset does not have
    refuse(ids[WEB], ("not_a_category",), "")
    refuse(ids[WEB], (), "   ")  # nothing chosen and nothing written
    refuse(ids[WEB], (), "x" * (reports.MAX_NOTE_CHARS + 1))
    refuse(ids[WEB], (), "a\x00b")
    assert not (tmp_path / "reports").exists()


def test_a_note_at_the_limit_is_accepted(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    report = reports.create_report(
        sha, ids[WEB], (), "y" * reports.MAX_NOTE_CHARS, clock=_clock(), root=tmp_path
    )
    assert len(report.note) == reports.MAX_NOTE_CHARS


def test_no_saved_assessment_and_an_unknown_or_malformed_import_are_refused(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path, save=False)
    with pytest.raises(reader.AssessmentNotFoundError):
        reports.create_report(sha, ids[WEB], (), "note", clock=_clock(), root=tmp_path)
    with pytest.raises(reader.ImportNotFoundError):
        reports.create_report("a" * 64, ids[WEB], (), "note", clock=_clock(), root=tmp_path)
    for bad in ("../x", "A" * 64, "g" * 64, "a" * 63, ""):
        with pytest.raises(reader.ImportNotFoundError):
            reports.create_report(bad, ids[WEB], (), "note", clock=_clock(), root=tmp_path)
        with pytest.raises(reader.ImportNotFoundError):
            reports.list_reports(bad, tmp_path)
        with pytest.raises(reader.ImportNotFoundError):
            reports.load_report(bad, "a" * 64, tmp_path)
        with pytest.raises(reports.ReportNotFoundError):
            reports.load_report(sha, bad, tmp_path)


def test_a_second_report_is_a_second_file_and_the_same_one_twice_is_one(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    first = reports.create_report(sha, ids[WEB], (), "same note", clock=_clock(0), root=tmp_path)
    again = reports.create_report(sha, ids[WEB], (), "same note", clock=_clock(0), root=tmp_path)
    later = reports.create_report(sha, ids[WEB], (), "same note", clock=_clock(5), root=tmp_path)
    assert again.report_id == first.report_id != later.report_id
    files = list((tmp_path / "reports" / sha).glob("*.json"))
    assert len(files) == 2  # nothing was replaced; no temporary file was left behind
    assert not list((tmp_path / "reports" / sha).glob(".*.tmp"))


def test_the_per_import_cap_is_enforced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sha, ids = _prepare(tmp_path)
    monkeypatch.setattr(reports, "MAX_REPORTS_PER_IMPORT", 2)
    for second in (0, 1):
        reports.create_report(sha, ids[WEB], (), "n", clock=_clock(second), root=tmp_path)
    with pytest.raises(reports.ReportLimitError):
        reports.create_report(sha, ids[WEB], (), "n", clock=_clock(2), root=tmp_path)


def test_reports_are_listed_newest_first_and_junk_is_skipped(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    old = reports.create_report(
        sha, ids[WEB], ("kev_version_match",), "", clock=_clock(0), root=tmp_path
    )
    new = reports.create_report(
        sha, ids[DB], ("baseline_deviation",), "note", clock=_clock(30), root=tmp_path
    )
    directory = tmp_path / "reports" / sha
    (directory / "notes.txt").write_text("not a report", encoding="utf-8")
    (directory / ("b" * 64 + ".json")).write_text("{not json", encoding="utf-8")

    listed = reports.list_reports(sha, tmp_path)

    assert [s.report_id for s in listed] == [new.report_id, old.report_id]
    assert listed[0].categories == ("baseline_deviation",) and listed[0].has_note
    assert listed[1].has_note is False and listed[1].asset_id == ids[WEB]
    fresh = tmp_path / "fresh"  # an import that has no reports yet
    fresh_sha = import_nmap_file(
        FIXTURE, attested=True, clock=_clock(), output_root=fresh
    ).manifest.source_sha256
    assert reports.list_reports(fresh_sha, fresh) == ()


def test_a_report_that_was_altered_or_renamed_is_refused(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    report = reports.create_report(sha, ids[WEB], (), "original", clock=_clock(), root=tmp_path)
    path = tmp_path / "reports" / sha / f"{report.report_id}.json"

    altered = json.loads(path.read_text("utf-8"))
    altered["note"] = "changed after the fact"
    path.write_text(json.dumps(altered), encoding="utf-8")
    with pytest.raises(reader.UnreadableImportError):
        reports.load_report(sha, report.report_id, tmp_path)

    path.write_text(report.model_dump_json(), encoding="utf-8")
    other = path.with_name("c" * 64 + ".json")
    path.rename(other)  # right content, wrong name
    with pytest.raises(reader.UnreadableImportError):
        reports.load_report(sha, "c" * 64, tmp_path)

    path_back = other.with_name(f"{report.report_id}.json")
    other.rename(path_back)
    stray = tmp_path / "reports" / ("d" * 64)
    stray.mkdir()
    (stray / path_back.name).write_text(report.model_dump_json(), encoding="utf-8")
    with pytest.raises(reader.UnreadableImportError):  # a report that belongs to another import
        reports.load_report("d" * 64, report.report_id, tmp_path)


def test_an_unknown_report_is_not_found_and_an_oversized_file_is_refused(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    with pytest.raises(reports.ReportNotFoundError):
        reports.load_report(sha, "e" * 64, tmp_path)
    report = reports.create_report(sha, ids[WEB], (), "n", clock=_clock(), root=tmp_path)
    path = tmp_path / "reports" / sha / f"{report.report_id}.json"
    path.write_text(" " * (reports._MAX_REPORT_BYTES + 1), encoding="utf-8")
    with pytest.raises(reader.UnreadableImportError):
        reports.load_report(sha, report.report_id, tmp_path)


def test_a_symlinked_reports_directory_is_refused(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    elsewhere = tmp_path.parent / "elsewhere"
    elsewhere.mkdir()
    try:
        (tmp_path / "reports").symlink_to(elsewhere, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this file system cannot create symlinks")
    with pytest.raises(reports.ReportNotSavedError):
        reports.create_report(sha, ids[WEB], (), "n", clock=_clock(), root=tmp_path)
    assert list(elsewhere.iterdir()) == []
    assert reports.list_reports(sha, tmp_path) == ()
    with pytest.raises(reports.ReportNotFoundError):
        reports.load_report(sha, "a" * 64, tmp_path)


def test_the_subnet_of_an_address() -> None:
    assert reports._subnet("192.0.2.77") == "192.0.2.0/24"
    assert reports._subnet("2001:db8::40") == "2001:db8::/64"


def test_the_markdown_export_is_labeled_and_fences_everything_from_outside(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    hostile = "```\n## Injected heading\n````\n[link](http://example.test)\n"
    report = reports.create_report(
        sha, ids[DB], ("baseline_deviation",), hostile, clock=_clock(), root=tmp_path
    )

    text = reports.render_markdown(report)

    assert text.startswith("# Report on one device")
    assert "Contains local network data" in text
    assert "Machine assessment, not reviewed by a person" in text
    assert "new-port:tcp/49152" in text and "192.0.2.20" in text
    # The note sits inside a fence longer than any backtick run it contains, so it cannot close it.
    fence_lines = [
        line
        for line in text.splitlines()
        if line.startswith("`") and line.strip("`") in ("", "text")
    ]
    assert "`````text" in text
    assert text.count("`````") == 2 and fence_lines
    inside = text.split("`````text\n", 1)[1].split("\n`````", 1)[0]
    assert inside == hostile.strip("\n") or inside == hostile.rstrip("\n")
    assert "## Injected heading" in inside


def test_the_data_notice_travels_with_anything_derived_from_the_public_datasets(
    tmp_path: Path,
) -> None:
    sha, ids = _prepare(tmp_path)
    with_cve = reports.create_report(
        sha, ids[WEB], ("kev_version_match",), "", clock=_clock(), root=tmp_path
    )
    # A baseline deviation alone has no CVE, but it shows the snapshot dates of the data used.
    dated = reports.create_report(
        sha, ids[DB], ("baseline_deviation",), "", clock=_clock(), root=tmp_path
    )
    assert reports.report_data_notice(with_cve) == DATA_NOTICE
    assert DATA_NOTICE in reports.render_markdown(with_cve)
    assert "CVE-0000-00099" in reports.render_markdown(with_cve)
    assert reports.report_data_notice(dated) == DATA_NOTICE
    # A Bad or Good status is itself derived from that data, with or without a snapshot date.
    for status in ("bad", "good"):
        derived = dated.model_copy(
            update={
                "statuses": (status,),
                "display_status": status,
                "assessment": dated.assessment.model_copy(
                    update={"snapshot_kev": None, "snapshot_nvd": None}
                ),
                "findings": (),
            }
        )
        assert reports.report_data_notice(derived) == DATA_NOTICE, status


def test_a_report_with_nothing_from_the_public_datasets_carries_no_notice(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path, snapshots=False)
    report = reports.create_report(
        sha, ids[DB], ("baseline_deviation",), "", clock=_clock(), root=tmp_path
    )
    assert report.assessment.snapshot_kev is None and report.assessment.snapshot_nvd is None
    assert report.display_status not in ("bad", "good")
    assert reports.report_data_notice(report) is None
    assert "Data sources and licenses" not in reports.render_markdown(report)


def test_the_status_is_worded_as_a_possible_match_or_no_known_issues_never_vulnerable_or_safe(
    tmp_path: Path,
) -> None:
    sha, ids = _prepare(tmp_path)
    base = reports.create_report(sha, ids[WEB], (), "n", clock=_clock(), root=tmp_path)

    def worded(status: str) -> str:
        return reports.render_markdown(
            base.model_copy(update={"statuses": (status,), "display_status": status})
        )

    good = worded("good")
    assert "- Status: Good: no known issues as of 2026-11-01;" in good  # the oldest snapshot date
    assert "not a statement that the device is safe" in good
    bad = worded("bad")
    assert "- Status: Bad: a possible match to a known-exploited vulnerability" in bad
    assert "not a finding that the device is vulnerable" in bad
    assert "- Status: Suspicious: differs from the accepted baseline" in worded("suspicious")
    assert "- Status: Normal: matches the accepted baseline" in worded("normal")
    assert "- Status: Unknown: could not be assessed" in worded("unknown")
    for status in ("good", "bad", "suspicious", "normal", "unknown"):
        assert f"- Status: {status}" not in worded(status)  # never the bare word


def test_without_snapshot_dates_good_says_so_instead_of_inventing_a_date(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path, snapshots=False)
    base = reports.create_report(sha, ids[WEB], (), "n", clock=_clock(), root=tmp_path)
    good = base.model_copy(update={"statuses": ("good",), "display_status": "good"})
    assert "no known issues as of the snapshot dates;" in reports.status_words(good)


def test_a_device_without_a_type_or_findings_still_renders(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    report = reports.create_report(
        sha, ids["2001:db8::40"], (), "only a note", clock=_clock(), root=tmp_path
    )
    text = reports.render_markdown(report)
    assert "None chosen; see the note." in text and "only a note" in text


def test_a_report_too_large_to_read_back_is_refused_before_anything_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha, ids = _prepare(tmp_path)
    monkeypatch.setattr(reports, "_MAX_REPORT_BYTES", 400)  # smaller than any report
    with pytest.raises(reports.ReportInvalidError, match="more recorded detail"):
        reports.create_report(sha, ids[WEB], (), "a note", clock=_clock(), root=tmp_path)
    assert not (tmp_path / "reports").exists()


def test_every_report_that_is_saved_can_be_read_back(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    report = reports.create_report(
        sha,
        ids[WEB],
        ("kev_version_match",),
        "n" * reports.MAX_NOTE_CHARS,
        clock=_clock(),
        root=tmp_path,
    )
    path = tmp_path / "reports" / sha / f"{report.report_id}.json"
    assert path.stat().st_size <= reports._MAX_REPORT_BYTES
    assert reports.load_report(sha, report.report_id, tmp_path) == report
    assert [s.report_id for s in reports.list_reports(sha, tmp_path)] == [report.report_id]


def test_concurrent_creates_cannot_pass_the_per_import_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha, ids = _prepare(tmp_path)
    monkeypatch.setattr(reports, "MAX_REPORTS_PER_IMPORT", 1)
    start = threading.Barrier(8)

    def create(second: int) -> str:
        start.wait()  # release every writer at once
        try:
            reports.create_report(sha, ids[WEB], (), "n", clock=_clock(second), root=tmp_path)
        except reports.ReportLimitError:
            return "limit"
        return "saved"

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(create, range(8)))

    assert outcomes.count("saved") == 1 and outcomes.count("limit") == 7
    assert len(list((tmp_path / "reports" / sha).glob("*.json"))) == 1
    assert len(reports.list_reports(sha, tmp_path)) == 1  # nothing created is ever hidden
    assert not list((tmp_path / "reports" / sha).glob(".*.tmp"))


def test_a_symlinked_report_file_or_import_directory_is_refused(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    report = reports.create_report(sha, ids[WEB], (), "real", clock=_clock(), root=tmp_path)
    directory = tmp_path / "reports" / sha
    real_file = directory / f"{report.report_id}.json"

    outside = tmp_path.parent / "outside_reports"
    outside.mkdir(exist_ok=True)
    copy = outside / "copy.json"
    copy.write_text(real_file.read_text("utf-8"), encoding="utf-8")
    real_file.unlink()
    try:
        real_file.symlink_to(copy)
    except (OSError, NotImplementedError):
        pytest.skip("this file system cannot create symlinks")
    with pytest.raises(reader.UnreadableImportError):  # a symlinked report file
        reports.load_report(sha, report.report_id, tmp_path)
    assert reports.list_reports(sha, tmp_path) == ()  # and it is skipped, never listed

    real_file.unlink()
    moved = tmp_path / "reports" / "moved"
    directory.rename(moved)
    directory.symlink_to(moved, target_is_directory=True)
    with pytest.raises(reports.ReportNotFoundError):  # a symlinked per-import directory
        reports.load_report(sha, report.report_id, tmp_path)
    assert reports.list_reports(sha, tmp_path) == ()
    with pytest.raises(reports.ReportNotSavedError):
        reports.create_report(sha, ids[WEB], (), "n", clock=_clock(), root=tmp_path)


_BEFORE_LABELS = (
    Path(__file__).resolve().parents[2] / "fixtures" / "netobs" / "report_before_labels.json"
)


def test_a_report_made_before_labels_existed_still_reads_and_verifies(tmp_path: Path) -> None:
    """ADR-0030 amendment of 2026-11-26, item 4i: the label field is left out of the canonical form
    when absent, so a report written by the code that preceded labels (a fixture, byte for byte)
    still verifies against its own hash. It was made from invented synthetic data."""
    stored = json.loads(_BEFORE_LABELS.read_text("utf-8"))
    assert "label" not in stored  # written by the code that came before labels
    directory = tmp_path / "reports" / stored["import_id"]
    directory.mkdir(parents=True)
    (tmp_path / stored["import_id"]).mkdir()  # listing wants the import itself to exist
    shutil.copyfile(_BEFORE_LABELS, directory / f"{stored['report_id']}.json")

    loaded = reports.load_report(stored["import_id"], stored["report_id"], tmp_path)
    listed = reports.list_reports(stored["import_id"], tmp_path)

    assert loaded.label is None
    assert [s.report_id for s in listed] == [stored["report_id"]]
    assert "## Your label" not in reports.render_markdown(loaded)


def test_a_report_copies_the_current_name_and_the_name_is_part_of_its_identity(
    tmp_path: Path,
) -> None:
    sha, ids = _prepare(tmp_path)
    without = reports.create_report(
        sha, ids[WEB], ("kev_version_match",), "n", clock=_clock(60), root=tmp_path
    )
    labels.apply_action(
        sha, ids[WEB], "set", name="Hallway printer", based_on=0, confirm_unlock=False,
        clock=_clock(61), root=tmp_path,
    )  # fmt: skip

    skipped = reports.create_report(
        sha, ids[WEB], ("kev_version_match",), "n", clock=_clock(60), root=tmp_path
    )
    copied = reports.create_report(
        sha, ids[WEB], ("kev_version_match",), "n", clock=_clock(60), include_label=True,
        root=tmp_path,
    )  # fmt: skip
    unnamed = reports.create_report(
        sha, ids[DB], ("baseline_deviation",), "n", clock=_clock(60), include_label=True,
        root=tmp_path,
    )  # fmt: skip

    assert without.report_id == skipped.report_id and skipped.label is None
    assert copied.label is not None and copied.label.name == "Hallway printer"
    assert copied.label.as_of == _clock(60).now()
    assert copied.report_id != skipped.report_id
    assert unnamed.label is None
    stored = reports.load_report(sha, copied.report_id, tmp_path)
    assert stored.label == copied.label
    markdown = reports.render_markdown(stored)
    assert "## Your label" in markdown and "Hallway printer" in markdown
    assert markdown.index("## Your label") < markdown.index("## Inferred type")


def test_a_report_whose_copied_name_was_edited_on_disk_no_longer_verifies(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    labels.apply_action(
        sha, ids[WEB], "set", name="Hallway printer", based_on=0, confirm_unlock=False,
        clock=_clock(1), root=tmp_path,
    )  # fmt: skip
    report = reports.create_report(
        sha, ids[WEB], ("kev_version_match",), "n", clock=_clock(60), include_label=True,
        root=tmp_path,
    )  # fmt: skip
    path = tmp_path / "reports" / sha / f"{report.report_id}.json"
    path.write_text(path.read_text("utf-8").replace("Hallway printer", "Someone else"), "utf-8")

    with pytest.raises(reader.UnreadableImportError):
        reports.load_report(sha, report.report_id, tmp_path)


def test_a_markdown_name_cannot_break_out_of_its_fence(tmp_path: Path) -> None:
    sha, ids = _prepare(tmp_path)
    labels.apply_action(
        sha, ids[WEB], "set", name="``` # Not a heading ```", based_on=0, confirm_unlock=False,
        clock=_clock(1), root=tmp_path,
    )  # fmt: skip
    report = reports.create_report(
        sha, ids[WEB], ("kev_version_match",), "n", clock=_clock(60), include_label=True,
        root=tmp_path,
    )  # fmt: skip

    markdown = reports.render_markdown(report)

    assert "````text\n``` # Not a heading ```\n````" in markdown
