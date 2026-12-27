"""Which device makers hint at a device type (ADR-0030, the vendor amendment of 2026-11-26, item 3).

A small, hand-curated, versioned list. It names real companies: that is public product-category
knowledge, not data about anyone's network. It is advisory only. A device chooses its own hardware
address, a rebranded module or a reassigned prefix gives a wrong maker, and Nmap's table goes out of
date. A maker of many kinds of device (computers, phones, chips, radio modules, or a mix such as
routers and smart plugs, or switches and cameras and door locks) is deliberately absent: its name
says nothing about what a device is. A test names makers that must stay off the list.
"""

from __future__ import annotations

import re
from typing import Literal

MAKER_HINTS_VERSION = "maker-hints-v1"

MakerHintType = Literal["camera", "printer", "router_gateway", "network_device"]

_MAKERS: dict[MakerHintType, tuple[str, ...]] = {
    "camera": (
        "amcrest",
        "arlo",
        "axis communications",
        "dahua",
        "foscam",
        "hanwha techwin",
        "hanwha vision",
        "hikvision",
        "reolink",
        "vivotek",
    ),
    "printer": (
        "brother industries",
        "kyocera document",
        "lexmark",
        "xerox",
    ),
    # Internet gateways and set-top boxes.
    "router_gateway": (
        "actiontec",
        "arcadyan",
        "arris",
        "calix",
        "commscope",
        "humax",
        "routerboard",
        "sagemcom",
        "technicolor",
        "vantiva",
    ),
    # Network gear: switches, access points, mesh Wi-Fi.
    "network_device": (
        "aruba",
        "eero",
        "juniper networks",
        "netgear",
        "ruckus",
        "zyxel",
    ),
}

# Whole words only (a Unicode letter, digit or underscore on either side is no boundary), so "arris"
# does not match inside another company's name.
_PATTERNS: tuple[tuple[MakerHintType, re.Pattern[str]], ...] = tuple(
    (
        device_type,
        re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, names))})(?!\w)"),
    )
    for device_type, names in _MAKERS.items()
)


def maker_hint(vendor: str | None) -> MakerHintType | None:
    """The type a maker's name hints at, or ``None``. The name itself is never returned, so it
    cannot reach an evidence string, an assessment, or a report."""
    if not vendor:
        return None
    normalized = " ".join(vendor.casefold().split())
    for device_type, pattern in _PATTERNS:
        if pattern.search(normalized):
            return device_type
    return None
