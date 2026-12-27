"""The scan job: one at a time, cancel, timeout, hand-off, and nothing leaked (ADR-0032 D7, D8).

Every scan here runs a fake Nmap (a Python script), never a real one, and sends nothing anywhere.
Addresses are the invented private range 10.99.0.0/16 and the documentation ranges.
"""

import json
import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

import pytest

from app.clock import FixedClock
from app.netscan import manager as manager_module
from app.netscan import processes as processes_module
from app.netscan.discovery import NmapLocation
from app.netscan.errors import (
    AttestationMissingError,
    NmapUnavailableError,
    NoScanRunningError,
    ScanAlreadyRunningError,
    ScanError,
    ScanModeError,
    ScanNotCancellableError,
    ScanShuttingDownError,
    TargetRejectedError,
    UnknownProfileError,
)
from app.netscan.handoff import HandoffResult
from app.netscan.manager import STAGING_DIR, STAGING_XML, JobStatus, ScanManager
from app.netscan.profiles import ScanProfile, build_arguments, get_profile
from app.netscan.record import SCAN_RECORD_FILE
from app.netscan.target import AttachedSubnet
from tests.unit.netscan.conftest import FIXTURE, pid_alive, wait_for

CLOCK = FixedClock(datetime(2026, 11, 27, 12, 0, tzinfo=UTC))
TARGET = "10.99.5.0/24"
ATTACHED = (AttachedSubnet(address=IPv4Address("10.99.5.7"), network=IPv4Network(TARGET)),)
FinishedStates = {"done", "failed", "cancelled", "timed_out", "imported_not_assessed"}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    observations = tmp_path / "observations"
    observations.mkdir()
    snapshots = tmp_path / "public-data"
    snapshots.mkdir()
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    monkeypatch.setenv("NETWORK_OBSERVATIONS_DIR", str(observations))
    monkeypatch.setenv("PUBLIC_DATA_SNAPSHOT_DIR", str(snapshots))
    return observations


def _manager(root: Path, program: tuple[str, ...], **overrides: object) -> ScanManager:
    options: dict[str, object] = {
        "root": root,
        "clock": CLOCK,
        "mode_allows_scan": lambda: True,
        "locate": lambda: NmapLocation(program=program, version="7.94"),
        "attached": lambda location: ATTACHED,
        "poll_seconds": 0.02,
    }
    options.update(overrides)
    return ScanManager(**options)  # type: ignore[arg-type]


def _wait_finished(manager: ScanManager, timeout: float = 30.0) -> JobStatus:
    assert wait_for(
        lambda: (s := manager.status()) is not None and s.state in FinishedStates, timeout
    ), "the scan did not finish"
    status = manager.status()
    assert status is not None
    return status


def _imports(root: Path) -> list[str]:
    return sorted(p.name for p in root.iterdir() if re.fullmatch(r"[0-9a-f]{64}", p.name))


def _record_lines(root: Path) -> list[dict[str, object]]:
    path = root / SCAN_RECORD_FILE
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


# --- a finished scan ---


def test_a_finished_scan_is_saved_as_a_new_import_and_assessed(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(root, fake_nmap("ok"))
    started = manager.start("quick", TARGET, attested=True)
    assert started.state in {"running", "importing", "assessing", "done"}
    final = _wait_finished(manager)

    assert final.state == "done"
    (import_id,) = _imports(root)
    assert final.import_sha256 == import_id
    manifest = json.loads((root / import_id / "manifest.json").read_text("utf-8"))
    assert manifest["source_file_name"] == STAGING_XML
    assert manifest["attestation"].startswith("I attest")
    assert (root / "assessments" / f"{import_id}.json").is_file()
    assert not (root / STAGING_DIR / started.scan_id).exists()
    start, finish = _record_lines(root)
    assert (start["kind"], start["target"], start["profile"]) == ("start", TARGET, "quick")
    assert (finish["kind"], finish["outcome"], finish["import_sha256"]) == (
        "finish",
        "done",
        import_id,
    )


def test_a_second_scan_of_the_same_output_adds_no_second_import(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(root, fake_nmap("ok"))
    manager.start("quick", TARGET, attested=True)
    _wait_finished(manager)
    manager.start("standard", TARGET, attested=True)
    final = _wait_finished(manager)
    assert final.state == "done" and final.profile == "standard"
    assert len(_imports(root)) == 1  # the fake writes identical bytes, so the hash is the same
    assert len(manager.attempts()) == 2


def test_the_hand_off_is_not_reached_unless_the_scan_succeeded(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    calls: list[object] = []

    def handoff(*args: object, **kwargs: object) -> HandoffResult:
        calls.append(args)
        return HandoffResult(import_sha256="a" * 64, assessed=True)

    manager = _manager(root, fake_nmap("fail"), handoff=handoff)
    manager.start("quick", TARGET, attested=True)
    final = _wait_finished(manager)
    assert final.state == "failed" and final.import_sha256 is None
    assert calls == []
    assert _imports(root) == []
    assert not (root / STAGING_DIR / final.scan_id).exists()
    assert _record_lines(root)[-1]["outcome"] == "failed"


def test_an_unreadable_result_fails_and_saves_nothing(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(root, fake_nmap("garbage"))
    manager.start("quick", TARGET, attested=True)
    final = _wait_finished(manager)
    assert final.state == "failed"
    assert _imports(root) == []
    assert not (root / "assessments").exists()


def test_a_failed_assessment_keeps_the_import_and_says_so(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> object:
        raise RuntimeError("assessment broke")

    monkeypatch.setattr("app.netscan.handoff.run_assessment", broken)
    manager = _manager(root, fake_nmap("ok"))
    manager.start("quick", TARGET, attested=True)
    final = _wait_finished(manager)
    assert final.state == "imported_not_assessed"
    (import_id,) = _imports(root)
    assert final.import_sha256 == import_id
    assert _record_lines(root)[-1]["outcome"] == "imported_not_assessed"
    assert not (root / "assessments" / f"{import_id}.json").exists()


def test_a_bug_in_the_worker_never_leaves_the_job_running(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    def explode(*args: object, **kwargs: object) -> HandoffResult:
        raise ValueError("boom")

    manager = _manager(root, fake_nmap("ok"), handoff=explode)
    manager.start("quick", TARGET, attested=True)
    assert _wait_finished(manager).state == "failed"
    assert _imports(root) == []


# --- cancel, timeout, shutdown --------------------------------------------------------------------


def test_cancel_stops_the_whole_process_tree_and_saves_nothing(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(root, fake_nmap("hang"))
    started = manager.start("quick", TARGET, attested=True)
    child_file = root / STAGING_DIR / started.scan_id / f"{STAGING_XML}.child"
    assert wait_for(child_file.is_file)
    child = int(child_file.read_text("utf-8"))
    assert pid_alive(child)

    assert manager.cancel().cancel_requested is True
    final = _wait_finished(manager)
    assert final.state == "cancelled"
    assert wait_for(lambda: not pid_alive(child), 15), "the child process survived the cancel"
    assert _imports(root) == []
    assert not (root / STAGING_DIR / started.scan_id).exists()
    assert _record_lines(root)[-1]["outcome"] == "cancelled"


def test_the_overall_timeout_stops_the_scan_and_saves_nothing(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    quick = ScanProfile("quick", 100, 1)
    monkeypatch.setattr(manager_module, "get_profile", lambda name: quick)
    manager = _manager(root, fake_nmap("hang"))
    started = manager.start("quick", TARGET, attested=True)
    final = _wait_finished(manager)
    assert final.state == "timed_out"
    assert _imports(root) == []
    assert not (root / STAGING_DIR / started.scan_id).exists()
    assert _record_lines(root)[-1]["outcome"] == "timed_out"


def test_cancel_with_nothing_running_is_an_error(root: Path) -> None:
    manager = _manager(root, ("unused",))
    with pytest.raises(NoScanRunningError):
        manager.cancel()


def test_cancel_after_the_scan_finished_is_too_late(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    release = threading.Event()
    reached = threading.Event()

    def slow_handoff(
        xml_path: Path, *, clock: object, root: Path, on_assessing: Callable[[], None]
    ) -> HandoffResult:
        reached.set()
        release.wait(15)
        return HandoffResult(import_sha256="b" * 64, assessed=True)

    manager = _manager(root, fake_nmap("ok"), handoff=slow_handoff)
    manager.start("quick", TARGET, attested=True)
    assert reached.wait(15)
    status = manager.status()
    assert status is not None and status.state == "importing"
    with pytest.raises(ScanNotCancellableError):
        manager.cancel()
    release.set()
    final = _wait_finished(manager)
    assert final.state == "done" and final.import_sha256 == "b" * 64


def test_shutdown_stops_a_running_scan_and_flushes_the_record(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(root, fake_nmap("hang"))
    started = manager.start("quick", TARGET, attested=True)
    assert wait_for(lambda: (root / STAGING_DIR / started.scan_id).is_dir())
    manager.shutdown()
    status = manager.status()
    assert status is not None and status.state == "cancelled"


def test_staging_left_by_a_dead_process_is_removed_when_the_manager_starts(root: Path) -> None:
    leftover = root / STAGING_DIR / "old"
    leftover.mkdir(parents=True)
    (leftover / STAGING_XML).write_text("<nmaprun>old scan content</nmaprun>", encoding="utf-8")
    _manager(root, ("unused",))
    assert not (root / STAGING_DIR).exists()


# --- one at a time ---


def test_two_simultaneous_requests_start_exactly_one_scan(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    spawned: list[tuple[str, ...]] = []
    real_spawn = processes_module.spawn

    def counting_spawn(program: tuple[str, ...], arguments: tuple[str, ...]) -> object:
        spawned.append(arguments)
        return real_spawn(program, arguments)

    monkeypatch.setattr(processes_module, "spawn", counting_spawn)
    manager = _manager(root, fake_nmap("slow"))
    barrier = threading.Barrier(6)
    outcomes: list[str] = []
    lock = threading.Lock()

    def attempt() -> None:
        barrier.wait(10)
        try:
            manager.start("quick", TARGET, attested=True)
            result = "started"
        except ScanAlreadyRunningError:
            result = "refused"
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=attempt) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)

    assert sorted(outcomes) == ["refused"] * 5 + ["started"]
    _wait_finished(manager)
    assert len(spawned) == 1
    starts = [line for line in _record_lines(root) if line["kind"] == "start"]
    refusals = [line for line in _record_lines(root) if line["kind"] == "refused"]
    assert len(starts) == 1 and len(refusals) == 1  # five refusals, coalesced into one line


def test_a_new_scan_can_start_after_the_last_one_finished(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(root, fake_nmap("fail"))
    manager.start("quick", TARGET, attested=True)
    _wait_finished(manager)
    manager.start("quick", TARGET, attested=True)
    assert _wait_finished(manager).state == "failed"
    assert len(manager.attempts()) == 2


# --- refusals ---


@pytest.mark.parametrize(
    ("profile", "target", "attested", "error", "reason"),
    [
        ("quick", TARGET, False, AttestationMissingError, "attestation_missing"),
        ("quick", TARGET, None, AttestationMissingError, "attestation_missing"),
        ("quick", TARGET, "true", AttestationMissingError, "attestation_missing"),
        ("quick", TARGET, 1, AttestationMissingError, "attestation_missing"),
        ("full", TARGET, True, UnknownProfileError, "unknown_profile"),
        ("quick", "10.99.5.0/24;calc", True, TargetRejectedError, "target_malformed"),
        ("quick", "-sV", True, TargetRejectedError, "target_malformed"),
        ("quick", "192.0.2.0/24", True, TargetRejectedError, "target_not_private"),
        ("quick", "10.99.0.0/16", True, TargetRejectedError, "target_too_large"),
        ("quick", "10.99.6.0/24", True, TargetRejectedError, "target_outside_allowed_range"),
    ],
)
def test_a_refused_request_starts_no_process_and_is_recorded_by_reason_only(
    root: Path,
    fake_nmap: Callable[..., tuple[str, ...]],
    monkeypatch: pytest.MonkeyPatch,
    profile: object,
    target: object,
    attested: object,
    error: type[ScanError],
    reason: str,
) -> None:
    spawned: list[object] = []
    monkeypatch.setattr(processes_module, "spawn", lambda *a, **k: spawned.append(a))
    manager = _manager(root, fake_nmap("ok"))
    with pytest.raises(error):
        manager.start(profile, target, attested=attested)
    assert spawned == []
    assert manager.status() is None
    (line,) = _record_lines(root)
    assert line["kind"] == "refused" and line["reason"] == reason
    text = (root / SCAN_RECORD_FILE).read_text("utf-8")
    assert "calc" not in text and "-sV" not in text and "10.99" not in text


def test_missing_nmap_refuses_the_scan_with_a_fixed_reason(root: Path) -> None:
    def missing() -> NmapLocation:
        raise NmapUnavailableError("nmap_missing")

    manager = _manager(root, ("unused",), locate=missing)
    with pytest.raises(NmapUnavailableError):
        manager.start("quick", TARGET, attested=True)
    assert _record_lines(root)[0]["reason"] == "nmap_missing"


def test_configured_ranges_replace_the_attached_rule(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(
        root,
        fake_nmap("fail"),
        configured_ranges=(IPv4Network("10.99.0.0/16"),),
        attached=lambda location: (),
    )
    manager.start("quick", "10.99.40.0/24", attested=True)
    _wait_finished(manager)
    with pytest.raises(TargetRejectedError):
        manager.start("quick", "10.98.1.0/24", attested=True)


def test_only_the_validated_network_reaches_the_argument_list(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, ...]] = []
    real_spawn = processes_module.spawn

    def spy(program: tuple[str, ...], arguments: tuple[str, ...]) -> object:
        seen.append(arguments)
        return real_spawn(program, arguments)

    monkeypatch.setattr(processes_module, "spawn", spy)
    manager = _manager(root, fake_nmap("fail"))
    started = manager.start("quick", "10.99.5.64/28", attested=True)
    _wait_finished(manager)
    xml = root / STAGING_DIR / started.scan_id / STAGING_XML
    assert seen == [build_arguments(get_profile("quick"), IPv4Network("10.99.5.64/28"), xml)]


# --- nothing leaks ---


def test_nothing_is_logged_or_printed_and_the_record_holds_no_scan_content(
    root: Path,
    fake_nmap: Callable[..., tuple[str, ...]],
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(0)
    manager = _manager(root, fake_nmap("ok"))
    manager.start("quick", TARGET, attested=True)
    _wait_finished(manager)
    manager.shutdown()

    assert caplog.records == []
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""
    scan_text = FIXTURE.read_text("utf-8")
    scanned = set(re.findall(r'addr="([0-9.]+)"', scan_text))
    names = set(re.findall(r'<hostname name="([^"]+)"', scan_text))
    assert scanned and names
    record_text = (root / SCAN_RECORD_FILE).read_text("utf-8")
    for token in scanned | names:
        assert token not in record_text


def test_status_carries_only_a_state_counts_and_a_fixed_label(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(root, fake_nmap("hang"))
    manager.start("quick", TARGET, attested=True)

    def has_progress() -> bool:
        status = manager.status()
        return status is not None and status.task is not None

    assert wait_for(has_progress)
    status = manager.status()
    assert status is not None
    assert (status.state, status.task, status.task_percent) == ("running", "scanning_ports", 42.5)
    assert status.remaining_seconds == 30 and status.hosts_found == 1
    assert set(vars(status)) == {
        "scan_id",
        "state",
        "profile",
        "elapsed_seconds",
        "task",
        "task_percent",
        "remaining_seconds",
        "hosts_found",
        "import_sha256",
        "cancel_requested",
        "failure",
        "exit_code",
    }
    manager.cancel()
    _wait_finished(manager)


# --- detection ---


def test_detection_proposes_the_attached_network(root: Path) -> None:
    manager = _manager(root, ("unused",))
    detected = manager.detect()
    assert detected.nmap_version == "7.94" and detected.unavailable_reason is None
    assert detected.targets == (TARGET,) and detected.uses_configured_ranges is False


def test_detection_reports_a_missing_or_old_nmap(root: Path) -> None:
    for reason in ("nmap_missing", "nmap_too_old"):

        def unavailable(reason: str = reason) -> NmapLocation:
            raise NmapUnavailableError(reason)  # type: ignore[arg-type]

        detected = _manager(root, ("unused",), locate=unavailable).detect()
        assert detected.unavailable_reason == reason
        assert detected.targets == () and detected.nmap_version is None


def test_detection_with_configured_ranges_offers_only_networks_inside_them(root: Path) -> None:
    manager = _manager(
        root,
        ("unused",),
        configured_ranges=(IPv4Network("10.98.0.0/16"), IPv4Network("10.97.1.0/24")),
    )
    detected = manager.detect()
    assert detected.uses_configured_ranges is True
    assert detected.targets == ("10.97.1.0/24",)


# --- the mode gate and small contracts ---


def test_the_manager_refuses_on_its_own_when_the_mode_does_not_allow_a_scan(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    spawned: list[object] = []
    located: list[object] = []
    monkeypatch.setattr(processes_module, "spawn", lambda *a, **k: spawned.append(a))

    def locate() -> NmapLocation:
        located.append(1)
        return NmapLocation(program=fake_nmap("ok"), version="7.94")

    manager = _manager(root, ("unused",), mode_allows_scan=lambda: False, locate=locate)
    with pytest.raises(ScanModeError):
        manager.start("quick", TARGET, attested=True)
    assert spawned == [] and located == []  # nothing was looked up or started
    assert manager.status() is None
    (line,) = _record_lines(root)
    assert line["kind"] == "refused" and line["reason"] == "mode_not_active"


def test_a_failed_refusal_write_does_not_replace_the_refusal(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = _manager(root, ("unused",))

    def broken(reason: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(manager._record, "refused", broken)
    with pytest.raises(AttestationMissingError):
        manager.start("quick", TARGET, attested=False)


def test_the_saved_import_follows_the_importers_mac_default(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(root, fake_nmap("ok"))
    manager.start("quick", TARGET, attested=True)
    _wait_finished(manager)
    (import_id,) = _imports(root)
    manifest = json.loads((root / import_id / "manifest.json").read_text("utf-8"))
    assert manifest["mac_addresses_kept"] is True  # the importer's default, not a choice made here


def test_the_scan_errors_other_than_start_refusals_carry_no_refusal_reason() -> None:
    assert NoScanRunningError().reason is None
    assert ScanNotCancellableError().reason is None
    assert ScanModeError().reason == "mode_not_active"


def test_after_shutdown_no_new_scan_can_start(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    spawned: list[object] = []
    monkeypatch.setattr(processes_module, "spawn", lambda *a, **k: spawned.append(a))
    manager = _manager(root, fake_nmap("ok"))
    manager.shutdown()
    with pytest.raises(ScanShuttingDownError):
        manager.start("quick", TARGET, attested=True)
    assert spawned == [] and manager.status() is None
    assert _record_lines(root)[-1]["reason"] == "shutting_down"


def test_a_scan_that_cannot_be_stopped_is_failed_and_blocks_new_scans_until_it_is_gone(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    real_stop = processes_module.stop_tree
    handles: list[object] = []

    def refuses(process: object) -> bool:
        handles.append(process)
        return False

    monkeypatch.setattr(processes_module, "stop_tree", refuses)
    manager = _manager(root, fake_nmap("hang"))
    started = manager.start("quick", TARGET, attested=True)
    child_file = root / STAGING_DIR / started.scan_id / f"{STAGING_XML}.child"
    assert wait_for(child_file.is_file)
    manager.cancel()
    final = _wait_finished(manager)
    assert (final.state, final.failure) == ("failed", "stop_failed")  # honest, not "cancelled"

    # the process is still alive, so no second scan may start, however often it is asked
    for _ in range(2):
        with pytest.raises(ScanAlreadyRunningError):
            manager.start("quick", TARGET, attested=True)
    assert len(handles) >= 3  # each start tried to stop it again

    # once a stop works, the retained process is stopped and a new scan can start
    monkeypatch.setattr(processes_module, "stop_tree", real_stop)
    manager.start("quick", TARGET, attested=True)
    manager.cancel()
    assert _wait_finished(manager).state == "cancelled"


def test_shutdown_overlapping_a_start_never_lets_nmap_launch_afterwards(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    spawned: list[object] = []
    monkeypatch.setattr(processes_module, "spawn", lambda *a, **k: spawned.append(a))
    manager = _manager(root, fake_nmap("hang"))
    shutdown_returned = threading.Event()
    real_start = manager._record.start

    def start_then_shutdown_in_the_gap(**kwargs: str) -> None:
        # the slot is claimed and the worker is not started yet: shut down in this window
        real_start(**kwargs)

        def close() -> None:
            manager.shutdown()
            shutdown_returned.set()

        threading.Thread(target=close, daemon=True).start()
        assert wait_for(lambda: manager._closed, 10)
        assert not shutdown_returned.is_set()  # it is waiting for the claimed job to finish

    monkeypatch.setattr(manager._record, "start", start_then_shutdown_in_the_gap)
    manager.start("quick", TARGET, attested=True)
    assert shutdown_returned.wait(30), "shutdown never returned"
    status = manager.status()
    assert status is not None and status.state == "cancelled"
    assert spawned == []  # Nmap was never launched
    assert _imports(root) == []


def test_a_job_always_reports_a_final_state_even_if_cleanup_raises(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(path: Path) -> None:
        raise RuntimeError("cleanup broke")

    monkeypatch.setattr(manager_module, "_remove_staging", broken)
    manager = _manager(root, fake_nmap("fail"))
    manager.start("quick", TARGET, attested=True)
    assert _wait_finished(manager).state == "failed"
    manager.start("quick", TARGET, attested=True)  # the slot was released
    _wait_finished(manager)


def test_a_record_that_cannot_be_written_stops_the_scan_before_it_starts(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    spawned: list[object] = []
    monkeypatch.setattr(processes_module, "spawn", lambda *a, **k: spawned.append(a))
    (root / SCAN_RECORD_FILE).mkdir()  # a directory where the file should be
    manager = _manager(root, fake_nmap("ok"))
    with pytest.raises(OSError):
        manager.start("quick", TARGET, attested=True)
    assert spawned == []
    status = manager.status()
    assert status is not None and status.state == "failed"


# --- why a scan failed: fixed words and Nmap's exit code, nothing else ---


def _finish_entry(root: Path) -> dict[str, object]:
    return [line for line in _record_lines(root) if line["kind"] == "finish"][-1]


def test_nmap_reporting_an_error_is_recorded_with_its_exit_code(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(root, fake_nmap("fail"))
    manager.start("quick", TARGET, attested=True)
    final = _wait_finished(manager)
    assert (final.state, final.failure, final.exit_code) == ("failed", "nmap_exit_error", 3)
    finish = _finish_entry(root)
    assert (finish["failure"], finish["exit_code"]) == ("nmap_exit_error", 3)


def test_a_normal_exit_with_no_result_file_is_its_own_reason(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(root, fake_nmap("noxml"))
    manager.start("quick", TARGET, attested=True)
    final = _wait_finished(manager)
    assert (final.state, final.failure, final.exit_code) == ("failed", "no_result_file", None)
    assert "exit_code" not in _finish_entry(root)


def test_a_result_that_cannot_be_saved_is_its_own_reason(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(root, fake_nmap("garbage"))
    manager.start("quick", TARGET, attested=True)
    final = _wait_finished(manager)
    assert (final.state, final.failure) == ("failed", "import_failed")


def test_nmap_that_cannot_be_started_is_its_own_reason(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def cannot_start(*args: object, **kwargs: object) -> object:
        raise OSError("no such program")

    monkeypatch.setattr(processes_module, "spawn", cannot_start)
    manager = _manager(root, fake_nmap("ok"))
    manager.start("quick", TARGET, attested=True)
    final = _wait_finished(manager)
    assert (final.state, final.failure) == ("failed", "nmap_start_failed")


def test_an_unexpected_error_in_the_worker_is_reported_as_internal(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> object:
        raise RuntimeError("secret-marker should never be shown")

    monkeypatch.setattr(manager_module, "build_arguments", broken)
    manager = _manager(root, fake_nmap("ok"))
    manager.start("quick", TARGET, attested=True)
    final = _wait_finished(manager)
    assert (final.state, final.failure) == ("failed", "internal_error")
    assert "secret-marker" not in (root / SCAN_RECORD_FILE).read_text("utf-8")


def test_a_scan_that_did_not_fail_carries_no_failure(
    root: Path, fake_nmap: Callable[..., tuple[str, ...]]
) -> None:
    manager = _manager(root, fake_nmap("ok"))
    manager.start("quick", TARGET, attested=True)
    final = _wait_finished(manager)
    assert (final.state, final.failure, final.exit_code) == ("done", None, None)
    finish = _finish_entry(root)
    assert "failure" not in finish and "exit_code" not in finish
