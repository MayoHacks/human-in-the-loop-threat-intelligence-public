"""Reading a running scan's progress from the XML file Nmap is writing (ADR-0032 D7).

With ``--stats-every`` Nmap writes ``<taskprogress>`` records into the XML while it runs (the owner
checked this on their machine). Each record is the progress of one task (a ping scan, a port scan,
service detection, traceroute), so its percentage is **not** the percentage of the whole scan. This
module therefore returns the current task's name and percentage and never computes an overall
figure; the page shows the task, and a bar that does not invent a number. Only counts and a fixed
set of task labels leave this module: never a name, an address, or any text from the file.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

TaskLabel = Literal[
    "discovering_hosts", "resolving_names", "scanning_ports", "detecting_services", "tracing_routes"
]

_TAIL_BYTES = 128 * 1024
_MAX_COUNTED_BYTES = 8 * 1024 * 1024
_TASK_PROGRESS = re.compile(rb"<taskprogress\b[^>]*>")
_TASK = re.compile(rb'\btask="([^"]{1,80})"')
_PERCENT = re.compile(rb'\bpercent="([0-9]{1,3}(?:\.[0-9]{1,4})?)"')
_REMAINING = re.compile(rb'\bremaining="([0-9]{1,9})"')

_LABELS: tuple[tuple[bytes, TaskLabel], ...] = (
    (b"Ping Scan", "discovering_hosts"),
    (b"ARP Ping Scan", "discovering_hosts"),
    (b"Parallel DNS resolution", "resolving_names"),
    (b"SYN Stealth Scan", "scanning_ports"),
    (b"Connect Scan", "scanning_ports"),
    (b"Service scan", "detecting_services"),
    (b"Traceroute", "tracing_routes"),
)


@dataclass(frozen=True)
class Progress:
    """What can be said about a running scan without inventing a figure."""

    task: TaskLabel | None = None
    task_percent: float | None = None
    remaining_seconds: int | None = None
    hosts_found: int | None = None


def _label(task: bytes) -> TaskLabel | None:
    for prefix, label in _LABELS:
        if task.startswith(prefix):
            return label
    return None


def read_progress(path: Path) -> Progress:
    """Progress from ``path``, or an empty ``Progress`` if the file is missing, unreadable, or has
    no progress records yet. Never raises."""
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if size <= _MAX_COUNTED_BYTES:
                data = handle.read(_MAX_COUNTED_BYTES)
                hosts: int | None = data.count(b"<host>") + data.count(b"<host ")
                tail = data[-_TAIL_BYTES:]
            else:
                hosts = None
                handle.seek(size - _TAIL_BYTES)
                tail = handle.read(_TAIL_BYTES)
    except OSError:
        return Progress()
    records = _TASK_PROGRESS.findall(tail)
    if not records:
        return Progress(hosts_found=hosts)
    last = records[-1]
    task = _TASK.search(last)
    percent = _PERCENT.search(last)
    remaining = _REMAINING.search(last)
    value = float(percent.group(1)) if percent is not None else None
    return Progress(
        task=_label(task.group(1)) if task is not None else None,
        task_percent=min(value, 100.0) if value is not None else None,
        remaining_seconds=int(remaining.group(1)) if remaining is not None else None,
        hosts_found=hosts,
    )
