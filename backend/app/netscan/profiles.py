"""The two fixed scan profiles and the one place an Nmap argument list is built.

ADR-0032 D6; the values are pinned in ``docs/phase-19/19c-scan-profiles.md`` from the owner's own
measurements. An argument list is a fixed template per profile plus exactly two varying parts: the
output file the server chose, and the validated target network (after ``--``). Nothing a browser,
an environment variable or a file supplies is placed in an argument, and there is no way to ask for
OS detection, scripts, UDP, all ports, aggressive mode, or any user-supplied option.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from ipaddress import IPv4Network
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from app.netscan.errors import UnknownProfileError

ProfileName = Literal["quick", "standard"]

MIN_NMAP_VERSION: tuple[int, int] = (7, 80)
"""The oldest Nmap this feature is known to work with: checked with 7.80 and later."""


@dataclass(frozen=True)
class ScanProfile:
    name: ProfileName
    top_ports: int
    overall_timeout_seconds: int


PROFILES: Mapping[ProfileName, ScanProfile] = MappingProxyType(
    {
        "quick": ScanProfile(name="quick", top_ports=100, overall_timeout_seconds=10 * 60),
        "standard": ScanProfile(name="standard", top_ports=1000, overall_timeout_seconds=90 * 60),
    }
)


def get_profile(name: object) -> ScanProfile:
    """The profile called ``name`` ("quick" or "standard"), or ``UnknownProfileError``."""
    for key, profile in PROFILES.items():
        if key == name:
            return profile
    raise UnknownProfileError


def build_arguments(profile: ScanProfile, target: IPv4Network, output_xml: Path) -> tuple[str, ...]:
    """The arguments that follow the Nmap program, in a fixed order: service-version detection at a
    pinned light intensity, the profile's port count, traceroute, the ``-T3`` timing template, a
    retry limit, a per-device cap, a pinned rate cap (it applies to port scanning and host discovery
    only), periodic progress, the output file, then ``--`` and the target. Name lookups stay at
    Nmap's default (no ``-n``). ``target`` is an already-parsed network, so only its canonical text
    can appear."""
    return (
        "-sV",
        "--version-intensity",
        "2",
        "--top-ports",
        str(profile.top_ports),
        "--traceroute",
        "-T3",
        "--max-retries",
        "2",
        "--host-timeout",
        "10m",
        "--max-rate",
        "100",
        "--stats-every",
        "5s",
        "-oX",
        str(output_xml),
        "--",
        str(target),
    )
