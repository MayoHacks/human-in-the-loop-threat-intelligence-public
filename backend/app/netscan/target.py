"""Scan targets: what counts as the owner's own network, and a validated network, never a string.

ADR-0032 D4. The browser sends a target as text; this module turns it into exactly one IPv4
network of at most 256 addresses or refuses it, and decides whether it lies inside the networks
this machine is attached to (or the owner's configured ranges). Nothing that is not a parsed
``IPv4Network`` ever reaches an argument list. No networking module is imported: addresses are
parsed with the standard ``ipaddress`` module only.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network

from app.netscan.errors import InvalidAllowedRangesError, TargetRejectedError

PRIVATE_BLOCKS: tuple[IPv4Network, ...] = (
    IPv4Network("10.0.0.0/8"),
    IPv4Network("172.16.0.0/12"),
    IPv4Network("192.168.0.0/16"),
)
"""The three RFC 1918 blocks. Containment in these is checked explicitly, never with Python's
``is_private``, which is also true for loopback, link-local, documentation and reserved ranges and
false for the 100.64/10 range (ADR-0032 D4)."""

_OCTET = r"(?:0|[1-9][0-9]{0,2})"
_DOTTED = rf"{_OCTET}(?:\.{_OCTET}){{3}}"
_TARGET = re.compile(rf"({_DOTTED})/(0|[1-9][0-9]?)")
"""One dotted-quad IPv4 address (no leading zeros, no short forms), a slash, and a prefix written
without a leading zero. No whitespace, list separator, range syntax, hostname, IPv6 form, or
leading dash can match."""
_RANGE = re.compile(rf"({_DOTTED})/([89]|1[0-9]|2[0-9]|3[0-2])")
_MAX_TARGET_LENGTH = 18


def _in_private_blocks(network: IPv4Network) -> bool:
    return any(network.subnet_of(block) for block in PRIVATE_BLOCKS)


def parse_target(text: object) -> IPv4Network:
    """Returns the one IPv4 network ``text`` names, or raises ``TargetRejectedError``.

    Accepted: ``a.b.c.d/p`` with ``p`` from 24 to 32, the host bits clear, inside RFC 1918. A /24
    is the largest target, so a scan is never more than 256 addresses."""
    if not isinstance(text, str) or len(text) > _MAX_TARGET_LENGTH or not text.isascii():
        raise TargetRejectedError("target_malformed")
    match = _TARGET.fullmatch(text)
    if match is None:
        raise TargetRejectedError("target_malformed")
    prefix = int(match.group(2))
    if prefix > 32:
        raise TargetRejectedError("target_malformed")
    try:
        network = IPv4Network(text, strict=True)
    except ValueError:
        raise TargetRejectedError("target_malformed") from None
    if not _in_private_blocks(network):
        raise TargetRejectedError("target_not_private")
    if prefix < 24:
        raise TargetRejectedError("target_too_large")
    return network


def parse_allowed_ranges(raw: str | None) -> tuple[IPv4Network, ...] | None:
    """Parses ``NETWORK_SCAN_ALLOWED_RANGES``: ``None`` when unset or empty (the attached-subnet
    rule applies), otherwise a tuple of ranges, each inside RFC 1918. Anything else raises
    ``InvalidAllowedRangesError``, so a bad setting fails at startup and is never silently ignored
    (ADR-0032 D4)."""
    if raw is None or raw.strip() == "":
        return None
    networks: list[IPv4Network] = []
    for part in raw.split(","):
        item = part.strip()
        if _RANGE.fullmatch(item) is None:
            raise InvalidAllowedRangesError
        try:
            network = IPv4Network(item, strict=True)
        except ValueError:
            raise InvalidAllowedRangesError from None
        if not _in_private_blocks(network):
            raise InvalidAllowedRangesError
        networks.append(network)
    return tuple(networks)


@dataclass(frozen=True)
class AttachedSubnet:
    """A subnet this machine is directly attached to, with this machine's own address in it."""

    address: IPv4Address
    network: IPv4Network


def propose_targets(attached: Iterable[AttachedSubnet]) -> tuple[IPv4Network, ...]:
    """The networks the page may propose: each attached private subnet, or, when it is larger than
    a /24, the /24 that holds this machine's own address. Sorted and de-duplicated."""
    proposals: set[IPv4Network] = set()
    for subnet in attached:
        if not _in_private_blocks(subnet.network):
            continue
        if subnet.network.prefixlen >= 24:
            proposals.add(subnet.network)
        else:
            proposals.add(IPv4Network((int(subnet.address) & 0xFFFFFF00, 24)))
    return tuple(sorted(proposals))


def check_allowed(
    target: IPv4Network,
    *,
    attached: Iterable[AttachedSubnet],
    configured_ranges: tuple[IPv4Network, ...] | None,
) -> None:
    """Raises ``TargetRejectedError`` unless ``target`` is permitted.

    With ``NETWORK_SCAN_ALLOWED_RANGES`` set, the target must lie inside one of those ranges.
    Otherwise it must lie inside a subnet this machine is attached to. A target may be narrowed to
    part of an allowed network, never widened beyond it."""
    if configured_ranges is not None:
        if not any(target.subnet_of(allowed) for allowed in configured_ranges):
            raise TargetRejectedError("target_outside_allowed_range")
        return
    subnets = tuple(a.network for a in attached if _in_private_blocks(a.network))
    if not subnets:
        raise TargetRejectedError("no_allowed_range")
    if not any(target.subnet_of(subnet) for subnet in subnets):
        raise TargetRejectedError("target_outside_allowed_range")
