"""MAC address helpers (ADR-0030, the MAC amendment of 2026-11-26).

Pure functions over text, with no I/O. A MAC is kept locally by default; it is used only to
recognize the same host across two scans (``baseline-deviation-v3``), and only when it is a *usable
identity*: universally administered, unicast, and not a placeholder. This module never logs or
prints one.
"""

import re

_COLON = re.compile(r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$")
_HYPHEN = re.compile(r"^[0-9A-Fa-f]{2}(-[0-9A-Fa-f]{2}){5}$")

LOCALLY_ADMINISTERED_BIT = 0x02
"""Second-least-significant bit of the first byte: set for locally administered (private, random,
or software-assigned) addresses, which can change per network and so are never an identity."""
MULTICAST_BIT = 0x01
"""Least-significant bit of the first byte: set for group (multicast or broadcast) addresses."""


def normalize_mac(text: str | None) -> str | None:
    """The upper-case colon form of ``text``, or ``None`` when it is not a MAC address.

    Accepts the colon form Nmap writes and the hyphen form Windows prints (``00-1A-...``); anything
    else (wrong length, mixed separators, extra characters) is not a MAC."""
    if text is None:
        return None
    value = text.strip()
    if _COLON.fullmatch(value) is not None:
        return value.upper()
    if _HYPHEN.fullmatch(value) is not None:
        return value.replace("-", ":").upper()
    return None


def is_usable_identity(mac: str) -> bool:
    """True when ``mac`` (normalized) can identify one device across scans.

    It must be universally administered (a locally administered MAC can change per network), unicast
    (a group address is not one device), and not the all-zero placeholder some firmware reports."""
    normalized = normalize_mac(mac)
    if normalized is None:
        return False
    first = int(normalized[:2], 16)
    if first & LOCALLY_ADMINISTERED_BIT or first & MULTICAST_BIT:
        return False
    return normalized != "00:00:00:00:00:00"
