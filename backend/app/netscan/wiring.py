"""Building the scan manager for the application (ADR-0032 D3, D4, D7).

The one module that decides whether a scan manager exists at all: only when the mode is ``active``
at startup. It reads the optional ``NETWORK_SCAN_ALLOWED_RANGES`` setting (an invalid value stops
the application starting, never a silent fallback) and resolves the observations directory the same
way the importer does. The API imports this module, not the importer.
"""

import os

from app.clock import Clock
from app.netobs.importer import get_observations_root
from app.netobs.mode import get_network_discovery_mode
from app.netscan.manager import ScanManager
from app.netscan.target import parse_allowed_ranges

ENV_ALLOWED_RANGES = "NETWORK_SCAN_ALLOWED_RANGES"


def _mode_allows_scan() -> bool:
    return get_network_discovery_mode() == "active"


def build_scan_manager(clock: Clock) -> ScanManager | None:
    """The scan manager, or ``None`` unless ``NETWORK_DISCOVERY_MODE=active``. Raises
    ``InvalidAllowedRangesError`` for a bad ``NETWORK_SCAN_ALLOWED_RANGES`` whatever the mode, so
    a wrong setting is caught at startup and not on the first scan."""
    ranges = parse_allowed_ranges(os.environ.get(ENV_ALLOWED_RANGES))
    if get_network_discovery_mode() != "active":
        return None
    return ScanManager(
        root=get_observations_root(),
        clock=clock,
        mode_allows_scan=_mode_allows_scan,
        configured_ranges=ranges,
    )
