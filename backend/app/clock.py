"""Injectable clock abstraction (ADR-0007, ADR-0009).

ADR-0007 forbids wall-clock reads inside the pure Phase 2 modules; ADR-0009
extends that same rule to the Phase 3A application/API boundary, where an
HTTP request handler is a new source of nondeterminism that Phase 2 never
had to consider. Every timestamp-producing call in the application and API
layers must take a ``Clock`` rather than calling ``datetime.now()``
directly, so tests -- and any future deterministic replay -- can control
time explicitly.

``now()`` is deliberately synchronous: reading a clock is not I/O, so it
must never be awaited or given a chance to yield control to another task
mid-read.
"""

from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    """Returns the current instant. Always timezone-aware UTC."""

    def now(self) -> datetime: ...


class SystemClock:
    """Real wall-clock time. Production wiring only -- never used by tests,
    which need reproducible timestamps instead."""

    def now(self) -> datetime:
        return datetime.now(UTC)


class FixedClock:
    """A deterministic clock for tests.

    Starts at a fixed, caller-supplied instant and returns that same
    instant from every ``now()`` call until ``advance`` is explicitly
    called. It never advances on its own -- there is no hidden timer and no
    relationship to real elapsed time -- so a test's timestamps stay fully
    under the test's control.
    """

    def __init__(self, start: datetime) -> None:
        if start.tzinfo is None or start.utcoffset() != timedelta(0):
            raise ValueError("FixedClock start must be timezone-aware UTC")
        self._current = start

    def now(self) -> datetime:
        return self._current

    def advance(self, delta: timedelta) -> None:
        """Move the clock forward (or backward) by ``delta``. Only way the
        current instant ever changes -- ``now()`` alone never mutates it."""
        self._current = self._current + delta
