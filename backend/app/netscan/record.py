"""The scan record: an append-only file with one entry per attempt (ADR-0032 D8).

``<observations dir>/scan-record.jsonl``, beside the imports and equally git-ignored. Each real
attempt writes a **start** entry (time, profile, the validated target network, the Nmap version,
the attestation text) and a **finish** entry (time, outcome, the import hash if one was saved).
A start with no finish is shown as ``interrupted``. A **refused** attempt writes a fixed reason code
and nothing from the request, and is coalesced: the first refusal for a reason in a minute is
written at once, and when that minute has passed one more line says how many further refusals for
that reason were not written, so a hostile page cannot flood the file. Beyond a size cap, refused
entries stop being written altogether (real attempts always are).

The record holds no address from the scan, no host name, and no other scan content. It is a record,
not tamper-proof evidence: a person with file access can edit it by hand.
"""

import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from app.clock import Clock
from app.netobs.records import ATTESTATION_TEXT
from app.netscan.errors import RefusalReason

SCAN_RECORD_FILE = "scan-record.jsonl"
MAX_REFUSAL_BYTES = 2 * 1024 * 1024
"""Once the file is this large, refused entries are no longer written."""

Outcome = Literal["done", "failed", "cancelled", "timed_out", "imported_not_assessed"]
"""How a started scan ended. ``interrupted`` is not written: it is what a start with no finish is
read back as."""


@dataclass(frozen=True)
class ScanAttempt:
    scan_id: str
    started_at: str
    profile: str
    target: str
    nmap_version: str
    attestation: str
    finished_at: str | None
    outcome: str
    """An ``Outcome`` value, or ``interrupted`` for a start that has no finish."""
    import_sha256: str | None


class ScanRecord:
    """Appends entries to the scan record under one observations directory."""

    def __init__(self, root: Path, clock: Clock) -> None:
        self._path = root / SCAN_RECORD_FILE
        self._clock = clock
        self._lock = threading.Lock()
        self._suppressed: dict[str, tuple[int, int]] = {}

    def _append(self, entry: dict[str, Any]) -> None:
        """Appends one line. Raises ``OSError`` if the record is a symlink or not a regular file, so
        a scan whose start cannot be recorded does not run (a refusal write may fail quietly)."""
        if self._path.is_symlink() or (self._path.exists() and not self._path.is_file()):
            raise OSError("The scan record must be a regular file.")
        line = json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if self._path.exists() and self._path.stat().st_size > 0:
            with self._path.open("rb") as existing:
                existing.seek(-1, 2)
                if existing.read(1) != b"\n":
                    line = "\n" + line  # a crash left a partial last line; do not merge into it
        with self._path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)

    def _now(self) -> str:
        return self._clock.now().isoformat()

    def start(self, *, scan_id: str, profile: str, target: str, nmap_version: str) -> None:
        with self._lock:
            self._append(
                {
                    "kind": "start",
                    "scan_id": scan_id,
                    "at": self._now(),
                    "profile": profile,
                    "target": target,
                    "nmap_version": nmap_version,
                    "attestation": ATTESTATION_TEXT,
                }
            )

    def finish(
        self,
        *,
        scan_id: str,
        outcome: Outcome,
        import_sha256: str | None,
        failure: str | None = None,
        exit_code: int | None = None,
    ) -> None:
        """Writes the finish entry. A scan that failed may also carry a fixed ``failure`` code (the
        step that failed) and, if Nmap itself reported an error, its numeric exit code: nothing
        from the scan, only fixed words and one number."""
        entry: dict[str, Any] = {
            "kind": "finish",
            "scan_id": scan_id,
            "at": self._now(),
            "outcome": outcome,
            "import_sha256": import_sha256,
        }
        if failure is not None:
            entry["failure"] = failure
        if exit_code is not None:
            entry["exit_code"] = exit_code
        with self._lock:
            self._append(entry)

    def refused(self, reason: RefusalReason) -> None:
        """Records a refused attempt under its fixed reason code, coalesced per reason and
        minute."""
        with self._lock:
            if self._path.exists() and self._path.stat().st_size >= MAX_REFUSAL_BYTES:
                return
            minute = int(self._clock.now().timestamp() // 60)
            current = self._suppressed.get(reason)
            if current is not None and current[0] == minute:
                self._suppressed[reason] = (minute, current[1] + 1)
                return
            if current is not None and current[1] > 0:
                self._append(
                    {
                        "kind": "refused_more",
                        "reason": reason,
                        "minute": current[0],
                        "count": current[1],
                    }
                )
            self._append({"kind": "refused", "reason": reason, "at": self._now(), "count": 1})
            self._suppressed[reason] = (minute, 0)

    def flush(self) -> None:
        """Writes the pending "further refusals" lines (called at shutdown)."""
        with self._lock:
            for reason, (minute, count) in list(self._suppressed.items()):
                if count > 0:
                    self._append(
                        {"kind": "refused_more", "reason": reason, "minute": minute, "count": count}
                    )
                    self._suppressed[reason] = (minute, 0)


def _entries(path: Path) -> Iterator[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            yield value


def read_attempts(root: Path) -> tuple[ScanAttempt, ...]:
    """Every real attempt in the record, oldest first. A start with no finish reads back as
    ``interrupted``; the caller knows whether that attempt is in fact still running."""
    starts: dict[str, dict[str, Any]] = {}
    finishes: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for entry in _entries(root / SCAN_RECORD_FILE):
        scan_id = entry.get("scan_id")
        if not isinstance(scan_id, str):
            continue
        if entry.get("kind") == "start" and scan_id not in starts:
            starts[scan_id] = entry
            order.append(scan_id)
        elif entry.get("kind") == "finish":
            finishes[scan_id] = entry
    attempts: list[ScanAttempt] = []
    for scan_id in order:
        start = starts[scan_id]
        finish = finishes.get(scan_id)
        attempts.append(
            ScanAttempt(
                scan_id=scan_id,
                started_at=str(start.get("at", "")),
                profile=str(start.get("profile", "")),
                target=str(start.get("target", "")),
                nmap_version=str(start.get("nmap_version", "")),
                attestation=str(start.get("attestation", "")),
                finished_at=str(finish.get("at")) if finish is not None else None,
                outcome=str(finish.get("outcome")) if finish is not None else "interrupted",
                import_sha256=(
                    str(finish["import_sha256"])
                    if finish is not None and finish.get("import_sha256")
                    else None
                ),
            )
        )
    return tuple(attempts)
