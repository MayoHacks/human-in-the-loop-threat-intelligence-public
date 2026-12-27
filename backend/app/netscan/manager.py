"""One scan at a time: the job, its worker thread, cancel, timeout, and the hand-off (ADR-0032 D7).

``ScanManager`` is meant to live on the application state, one per application (work item 19D wires
it; nothing here is a module-level singleton). ``start`` validates everything first (the
attestation, the profile, the target, Nmap, the allowed networks), claims the single job slot
atomically, then runs Nmap in a worker thread, because the web routes are synchronous. A finished
scan is saved as a new import and assessed; a cancelled, failed or timed-out scan saves nothing.

Nothing here logs. A scan's argument list, output, addresses and names are never written anywhere
except the staging XML file (deleted on every outcome) and the stored import. Status carries a
state, counts, and a fixed task label, never a name.
"""

import contextlib
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from ipaddress import IPv4Network
from pathlib import Path
from typing import Literal

from app.clock import Clock
from app.netscan import processes
from app.netscan.discovery import (
    NmapLocation,
    locate_nmap,
    read_attached_subnets,
)
from app.netscan.errors import (
    AttestationMissingError,
    NmapUnavailableError,
    NoScanRunningError,
    RefusalReason,
    ScanAlreadyRunningError,
    ScanError,
    ScanModeError,
    ScanNotCancellableError,
    ScanShuttingDownError,
)
from app.netscan.handoff import Handoff, import_and_assess
from app.netscan.profiles import ProfileName, ScanProfile, build_arguments, get_profile
from app.netscan.progress import Progress, TaskLabel, read_progress
from app.netscan.record import Outcome, ScanAttempt, ScanRecord, read_attempts
from app.netscan.target import (
    AttachedSubnet,
    check_allowed,
    parse_target,
    propose_targets,
)

JobState = Literal[
    "running",
    "importing",
    "assessing",
    "done",
    "failed",
    "cancelled",
    "timed_out",
    "imported_not_assessed",
]
_ACTIVE: frozenset[str] = frozenset({"running", "importing", "assessing"})
FailureCode = Literal[
    "nmap_start_failed",
    "nmap_exit_error",
    "no_result_file",
    "import_failed",
    "stop_failed",
    "internal_error",
]
"""The step that failed, as fixed words: Nmap could not be started; Nmap ran and reported an error
(its exit code accompanies it); it exited normally but wrote no result; the result could not be
saved; the process could not be confirmed stopped; or something unexpected. Never any text from
the scan."""


@dataclass(frozen=True)
class Failure:
    code: FailureCode
    exit_code: int | None = None


_Result = tuple["JobState", "Outcome", str | None, Failure | None]
"""How a scan ended: the final job state, the outcome written to the scan record, the import hash
if one was saved, and (for a failure) which step failed."""


def _ended(state: "JobState", outcome: "Outcome", sha: str | None = None) -> _Result:
    return (state, outcome, sha, None)


def _failed(code: FailureCode, exit_code: int | None = None) -> _Result:
    return ("failed", "failed", None, Failure(code, exit_code))


STAGING_DIR = ".scan-staging"
STAGING_XML = "nmap-scan.xml"
"""The XML file name inside a staging directory; it is also the file name the import records."""


@dataclass(frozen=True)
class JobStatus:
    """What the page may be told about the scan: a state, counts, and a fixed task label."""

    scan_id: str
    state: JobState
    profile: ProfileName
    elapsed_seconds: float
    task: TaskLabel | None
    task_percent: float | None
    remaining_seconds: int | None
    hosts_found: int | None
    import_sha256: str | None
    cancel_requested: bool
    failure: FailureCode | None = None
    exit_code: int | None = None


@dataclass(frozen=True)
class Detection:
    """What the page needs to enable the button: is Nmap usable, and which networks may be
    scanned."""

    nmap_version: str | None
    unavailable_reason: Literal["nmap_missing", "nmap_too_old"] | None
    targets: tuple[str, ...]
    uses_configured_ranges: bool


class _Job:
    def __init__(self, scan_id: str, profile: ScanProfile, started: float) -> None:
        self.scan_id = scan_id
        self.profile = profile
        self.started = started
        self.finished: float | None = None
        self.state: JobState = "running"
        self.progress = Progress()
        self.import_sha256: str | None = None
        self.failure: Failure | None = None
        self.cancel = threading.Event()
        self.done = threading.Event()
        """Set once the job has published its final state."""


class ScanManager:
    def __init__(
        self,
        *,
        root: Path,
        clock: Clock,
        mode_allows_scan: Callable[[], bool],
        configured_ranges: tuple[IPv4Network, ...] | None = None,
        locate: Callable[[], NmapLocation] = locate_nmap,
        attached: Callable[[NmapLocation], tuple[AttachedSubnet, ...]] = read_attached_subnets,
        handoff: Handoff = import_and_assess,
        monotonic: Callable[[], float] = time.monotonic,
        poll_seconds: float = 0.5,
        new_id: Callable[[], str] = lambda: uuid.uuid4().hex,
    ) -> None:
        self._root = root
        self._clock = clock
        self._mode_allows_scan = mode_allows_scan
        self._configured = configured_ranges
        self._locate = locate
        self._attached = attached
        self._handoff = handoff
        self._monotonic = monotonic
        self._poll = poll_seconds
        self._new_id = new_id
        self._record = ScanRecord(root, clock)
        self._lock = threading.Lock()
        self._job: _Job | None = None
        self._closed = False
        self._unstopped: processes.Process | None = None
        """A scan process that could not be confirmed stopped; no new scan starts while it lives."""
        self.remove_stale_staging()

    # --- what the page may ask -------------------------------------------------------------

    def detect(self) -> Detection:
        """Whether Nmap is usable and which networks may be proposed. Starts no scan."""
        try:
            location = self._locate()
        except NmapUnavailableError as exc:
            return Detection(None, _unavailable(exc), (), self._configured is not None)
        attached = self._attached(location)
        proposals = propose_targets(attached)
        if self._configured is not None:
            inside = [p for p in proposals if any(p.subnet_of(r) for r in self._configured)]
            fixed = [r for r in self._configured if r.prefixlen >= 24]
            proposals = tuple(sorted({*inside, *fixed}))
        return Detection(
            nmap_version=location.version,
            unavailable_reason=None,
            targets=tuple(str(p) for p in proposals),
            uses_configured_ranges=self._configured is not None,
        )

    def start(self, profile_name: object, target_text: object, *, attested: object) -> JobStatus:
        """Validates the request and starts the scan, or raises a ``ScanError`` after recording the
        refusal under its fixed reason code. At most one scan runs: the slot is claimed here,
        atomically, before any scan process exists."""
        try:
            return self._start(profile_name, target_text, attested)
        except ScanError as exc:
            if exc.reason is not None:
                # A failed write must not replace the refusal the caller is about to see.
                with contextlib.suppress(OSError):
                    self._record.refused(exc.reason)
            raise

    def _start(self, profile_name: object, target_text: object, attested: object) -> JobStatus:
        # Defence in depth: the routes answer 404 unless the mode is active (ADR-0032 D3), and the
        # manager refuses on its own too, before it looks for Nmap or creates anything.
        if not self._mode_allows_scan():
            raise ScanModeError
        if attested is not True:
            raise AttestationMissingError
        profile = get_profile(profile_name)
        target = parse_target(target_text)
        location = self._locate()
        attached = self._attached(location) if self._configured is None else ()
        check_allowed(target, attached=attached, configured_ranges=self._configured)

        scan_id = self._new_id()
        self._retry_unstopped()
        with self._lock:
            if self._closed:
                raise ScanShuttingDownError
            if self._job is not None and self._job.state in _ACTIVE:
                raise ScanAlreadyRunningError
            if self._unstopped is not None:
                raise ScanAlreadyRunningError
            job = _Job(scan_id, profile, self._monotonic())
            self._job = job
        try:
            self._record.start(
                scan_id=scan_id,
                profile=profile.name,
                target=str(target),
                nmap_version=location.version,
            )
            thread = threading.Thread(
                target=self._run,
                args=(job, location, target),
                name="scan-worker",
                daemon=True,
            )
            thread.start()
        except BaseException:
            self._finish(job, "failed", "failed", None)
            raise
        return self._snapshot(job)

    def status(self) -> JobStatus | None:
        """The current job, or the last one this process ran (``None`` before any)."""
        with self._lock:
            job = self._job
        return self._snapshot(job) if job is not None else None

    def cancel(self) -> JobStatus:
        """Stops a running scan (the process tree). Once the scan has finished and is being
        imported, it is too late and ``ScanNotCancellableError`` is raised; with nothing running,
        ``NoScanRunningError``."""
        with self._lock:
            job = self._job
            if job is None or job.state not in _ACTIVE:
                raise NoScanRunningError
            if job.state != "running":
                raise ScanNotCancellableError
            job.cancel.set()
        return self._snapshot(job)

    def record_refusal(self, reason: RefusalReason) -> None:
        """Records a request the route refused before it reached ``start`` (a failed protection
        layer), by fixed reason code only and coalesced. A failed write is not reported."""
        with contextlib.suppress(OSError):
            self._record.refused(reason)

    def attempts(self) -> tuple[ScanAttempt, ...]:
        """The scan record's real attempts, oldest first."""
        return read_attempts(self._root)

    def shutdown(self) -> None:
        """Stops a running scan and waits until its job has finished; called when the application
        stops. After this no new scan starts, and a start that was already claimed but has not yet
        launched Nmap is cancelled before it does."""
        with self._lock:
            self._closed = True
            job = self._job
        if job is not None and not job.done.is_set():
            job.cancel.set()
            job.done.wait(timeout=90)
        self._retry_unstopped()
        # A record that cannot be written must not stop the rest of the shutdown (the engine).
        with contextlib.suppress(OSError):
            self._record.flush()

    def _retry_unstopped(self) -> None:
        """Tries again to stop a scan process that an earlier stop could not confirm gone."""
        with self._lock:
            process = self._unstopped
        if process is None:
            return
        if process.poll() is not None or processes.stop_tree(process):
            with self._lock:
                if self._unstopped is process:
                    self._unstopped = None

    def remove_stale_staging(self) -> None:
        """Deletes staging files left by a process that died mid-scan: they hold scan content."""
        staging = self._root / STAGING_DIR
        if staging.is_dir() and not staging.is_symlink():
            _remove_tree(staging)

    # --- the worker ------------------------------------------------------------------------

    def _snapshot(self, job: _Job) -> JobStatus:
        with self._lock:
            end = job.finished if job.finished is not None else self._monotonic()
            progress = job.progress
            return JobStatus(
                scan_id=job.scan_id,
                state=job.state,
                profile=job.profile.name,
                elapsed_seconds=max(0.0, end - job.started),
                task=progress.task,
                task_percent=progress.task_percent,
                remaining_seconds=progress.remaining_seconds,
                hosts_found=progress.hosts_found,
                import_sha256=job.import_sha256,
                cancel_requested=job.cancel.is_set(),
                failure=job.failure.code if job.failure is not None else None,
                exit_code=job.failure.exit_code if job.failure is not None else None,
            )

    def _set_state(self, job: _Job, state: JobState) -> None:
        with self._lock:
            job.state = state

    def _begin_importing(self, job: _Job) -> bool:
        """Moves a finished scan to ``importing`` unless a cancel was already accepted. Checked and
        set under the lock that ``cancel`` takes, so a cancel that was accepted is always honoured
        and a cancel that arrives later is refused as too late."""
        with self._lock:
            if job.cancel.is_set():
                return False
            job.state = "importing"
            return True

    def _finish(
        self,
        job: _Job,
        state: JobState,
        outcome: Outcome,
        sha: str | None,
        failure: Failure | None = None,
    ) -> None:
        """Writes the finish entry, then publishes the final state, so a final state always means
        the scan record is complete. A failed write is not reported anywhere: there is no safe place
        for it, and the state the page sees must still become final."""
        with contextlib.suppress(OSError):
            self._record.finish(
                scan_id=job.scan_id,
                outcome=outcome,
                import_sha256=sha,
                failure=failure.code if failure is not None else None,
                exit_code=failure.exit_code if failure is not None else None,
            )
        with self._lock:
            job.state = state
            job.import_sha256 = sha
            job.failure = failure
            job.finished = self._monotonic()
        job.done.set()

    def _run(self, job: _Job, location: NmapLocation, target: IPv4Network) -> None:
        staging = self._root / STAGING_DIR / job.scan_id
        result: _Result = _failed("internal_error")
        try:
            result = self._scan(job, location, target, staging)
        except Exception:
            result = _failed("internal_error")
        finally:
            # The scan's files are gone before the job reports a final state, and the job always
            # reports one, so the single job slot can never stay claimed. A cleanup error is not
            # allowed to escape the thread: an unhandled exception would print a traceback.
            with contextlib.suppress(Exception):
                _remove_staging(staging)
            self._finish(job, *result)

    def _scan(
        self, job: _Job, location: NmapLocation, target: IPv4Network, staging: Path
    ) -> _Result:
        if (self._root / STAGING_DIR).is_symlink():
            return _failed("internal_error")
        if job.cancel.is_set():  # a shutdown or cancel that arrived before Nmap was launched
            return _ended("cancelled", "cancelled")
        staging.mkdir(parents=True, exist_ok=True)
        xml = staging / STAGING_XML
        arguments = build_arguments(job.profile, target, xml)
        try:
            process = processes.spawn(location.program, arguments)
        except OSError:
            return _failed("nmap_start_failed")

        deadline = job.started + job.profile.overall_timeout_seconds
        ticks = 0
        while process.poll() is None:
            if job.cancel.is_set():
                if self._stop(process):
                    return _ended("cancelled", "cancelled")
                return _failed("stop_failed")
            if self._monotonic() >= deadline:
                if self._stop(process):
                    return _ended("timed_out", "timed_out")
                return _failed("stop_failed")
            ticks += 1
            if ticks % 2 == 0:
                self._update_progress(job, xml)
            job.cancel.wait(self._poll)

        if process.returncode != 0 or not xml.is_file():
            if job.cancel.is_set():
                return _ended("cancelled", "cancelled")
            if process.returncode != 0:
                return _failed("nmap_exit_error", process.returncode)
            return _failed("no_result_file")
        self._update_progress(job, xml)
        if not self._begin_importing(job):
            return _ended("cancelled", "cancelled")
        try:
            result = self._handoff(
                xml,
                clock=self._clock,
                root=self._root,
                on_assessing=lambda: self._set_state(job, "assessing"),
            )
        except Exception:
            return _failed("import_failed")
        if result.assessed:
            return _ended("done", "done", result.import_sha256)
        return _ended("imported_not_assessed", "imported_not_assessed", result.import_sha256)

    def _stop(self, process: processes.Process) -> bool:
        """Stops the scan's process tree. If that cannot be confirmed, the handle is kept so a later
        start or shutdown tries again, and no new scan starts until the process is gone."""
        if processes.stop_tree(process):
            return True
        with self._lock:
            self._unstopped = process
        return False

    def _update_progress(self, job: _Job, xml: Path) -> None:
        progress = read_progress(xml)
        with self._lock:
            job.progress = progress


def _remove_tree(path: Path) -> None:
    """Deletes a directory tree, retrying briefly because Windows can keep a file open for a moment
    after the process that held it was killed."""
    for attempt in range(20):
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.1 * (attempt + 1) ** 0.5)
        else:
            return
    shutil.rmtree(path, ignore_errors=True)


def _remove_staging(staging: Path) -> None:
    """Deletes one scan's staging directory, then its parent if that is now empty."""
    _remove_tree(staging)
    with contextlib.suppress(OSError):
        staging.parent.rmdir()


def _unavailable(exc: NmapUnavailableError) -> Literal["nmap_missing", "nmap_too_old"]:
    return "nmap_too_old" if exc.reason == "nmap_too_old" else "nmap_missing"
