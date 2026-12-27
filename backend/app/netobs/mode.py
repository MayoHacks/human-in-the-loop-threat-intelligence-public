"""The ``NETWORK_DISCOVERY_MODE`` setting (ADR-0030 D4, ADR-0032 D3), read like other modes.

``off`` (the default, and the value when unset) refuses imports; ``passive`` enables the import and
read-only views, and the application still sends nothing to any host; ``active`` includes
everything ``passive`` allows and additionally lets the owner start a scan of their own network
from the dashboard (Phase 19, ADR-0032), and nothing else sends a packet. Any other value is an
error, never a silent default. The mode is read when the application starts and the scan routes
answer per request, so a test that sets the variable and builds the application sees it.

Three gates, each used where its meaning is exact:

- ``require_data_mode()``: ``passive`` or ``active``. The import, assessment, baseline, summary and
  read-only view code uses it, so everything that works in ``passive`` works in ``active``.
- ``require_active_mode()``: ``active`` only. The scan routes and the scan manager use it.
- ``require_passive_mode()``: exactly ``passive``. Kept for any caller that must stay passive-only;
  no caller needs it today.
"""

import os
from typing import Literal

from app.netobs.errors import (
    DiscoveryDisabledError,
    ScanDisabledError,
    UnknownDiscoveryModeError,
)

NetworkDiscoveryMode = Literal["off", "passive", "active"]

ENV_VAR = "NETWORK_DISCOVERY_MODE"


def get_network_discovery_mode() -> NetworkDiscoveryMode:
    """Returns ``"off"``, ``"passive"`` or ``"active"``; raises for any other value."""
    raw = os.environ.get(ENV_VAR, "off")
    if raw == "off":
        return "off"
    if raw == "passive":
        return "passive"
    if raw == "active":
        return "active"
    raise UnknownDiscoveryModeError


def require_data_mode() -> None:
    """Raises ``DiscoveryDisabledError`` unless the mode is ``passive`` or ``active``."""
    if get_network_discovery_mode() == "off":
        raise DiscoveryDisabledError


def require_active_mode() -> None:
    """Raises ``ScanDisabledError`` unless the mode is ``active``."""
    if get_network_discovery_mode() != "active":
        raise ScanDisabledError


def require_passive_mode() -> None:
    """Raises ``DiscoveryDisabledError`` unless the mode is exactly ``passive``."""
    if get_network_discovery_mode() != "passive":
        raise DiscoveryDisabledError
