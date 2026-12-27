"""Finding the Nmap the person installed, and the subnets this machine is attached to.

ADR-0032 D4, D6. Nothing is installed, downloaded, bundled or updated. Subnet detection uses
Nmap's own interface listing (``nmap --iflist``), which only describes this machine and sends
nothing, so this package needs no socket code. The listing's text is parsed tolerantly (the owner
checked that it shows the adapter, address and netmask; the exact layout is not pinned here) and
only private, up, non-loopback IPv4 interfaces are kept.
"""

import os
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from ipaddress import AddressValueError, IPv4Address, IPv4Interface, NetmaskValueError
from pathlib import Path

from app.netscan import processes
from app.netscan.errors import NmapUnavailableError
from app.netscan.profiles import MIN_NMAP_VERSION
from app.netscan.target import PRIVATE_BLOCKS, AttachedSubnet

_VERSION = re.compile(r"Nmap version (\d{1,3})\.(\d{1,3})")
_INTERFACE_LINE = re.compile(
    r"(?P<ip>\d{1,3}(?:\.\d{1,3}){3})/(?P<prefix>\d{1,2})\s+(?P<type>[A-Za-z]+)\s+(?P<up>up|down)\b",
    re.IGNORECASE,
)
Capture = Callable[[Sequence[str], Sequence[str]], tuple[int, str] | None]


@dataclass(frozen=True)
class NmapLocation:
    """A usable Nmap: the program (a path, or in tests a launcher plus a script) and its version
    as ``major.minor`` text."""

    program: tuple[str, ...]
    version: str


def probe_nmap(program: Sequence[str], *, capture: Capture = processes.capture) -> NmapLocation:
    """Runs ``program --version`` and returns the location, or raises ``NmapUnavailableError``
    (missing, unreadable output, or older than ``MIN_NMAP_VERSION``)."""
    result = capture(program, ("--version",))
    if result is None or result[0] != 0:
        raise NmapUnavailableError("nmap_missing")
    match = _VERSION.search(result[1])
    if match is None:
        raise NmapUnavailableError("nmap_missing")
    found = (int(match.group(1)), int(match.group(2)))
    if found < MIN_NMAP_VERSION:
        raise NmapUnavailableError("nmap_too_old")
    return NmapLocation(program=tuple(program), version=f"{found[0]}.{found[1]}")


NMAP_FILE_NAME = "nmap.exe" if sys.platform == "win32" else "nmap"
"""The only file name accepted for the program: never a ``.bat`` or ``.cmd`` script, which Windows
would run through ``cmd.exe``."""


def _standard_install_paths() -> list[Path]:
    paths: list[Path] = []
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(variable)
        if base:
            paths.append(Path(base) / "Nmap" / NMAP_FILE_NAME)
    return paths


def _path_candidates(path_dirs: Sequence[str]) -> list[Path]:
    """``NMAP_FILE_NAME`` in each absolute directory of the system path. Empty and relative entries
    are skipped (they mean "the current directory"), so a program planted in the folder the server
    was started from is never found, and the next real entry is still tried."""
    found: list[Path] = []
    for entry in path_dirs:
        if entry and os.path.isabs(entry):
            found.append(Path(entry) / NMAP_FILE_NAME)
    return found


def locate_nmap(
    *,
    path_dirs: Sequence[str] | None = None,
    install_paths: Sequence[Path] | None = None,
    capture: Capture = processes.capture,
) -> NmapLocation:
    """Looks for Nmap in its standard install folders, then in the directories on the system path,
    and probes the first one found. Only a regular file named exactly ``NMAP_FILE_NAME`` that does
    not sit in the current working directory is considered."""
    candidates: list[Path] = list(
        install_paths if install_paths is not None else _standard_install_paths()
    )
    candidates.extend(
        _path_candidates(
            path_dirs if path_dirs is not None else os.environ.get("PATH", "").split(os.pathsep)
        )
    )
    cwd = Path.cwd().resolve()
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            if (
                not resolved.is_file()
                or resolved.parent == cwd
                or candidate.name.lower() != NMAP_FILE_NAME
            ):
                continue
        except OSError:
            continue
        return probe_nmap((str(resolved),), capture=capture)
    raise NmapUnavailableError("nmap_missing")


def parse_interfaces(listing: str) -> tuple[AttachedSubnet, ...]:
    """Reads ``nmap --iflist`` text and returns each up, non-loopback, private IPv4 interface as an
    attached subnet. Lines that do not match are ignored; nothing is raised for odd input."""
    interfaces = listing.split("ROUTES", 1)[0]
    found: list[AttachedSubnet] = []
    for line in interfaces.splitlines():
        match = _INTERFACE_LINE.search(line)
        if match is None:
            continue
        if match.group("up").lower() != "up" or match.group("type").lower() == "loopback":
            continue
        try:
            interface = IPv4Interface(f"{match.group('ip')}/{match.group('prefix')}")
        except (AddressValueError, NetmaskValueError, ValueError):
            continue
        if not any(interface.network.subnet_of(block) for block in PRIVATE_BLOCKS):
            continue
        address: IPv4Address = interface.ip
        found.append(AttachedSubnet(address=address, network=interface.network))
    return tuple(dict.fromkeys(found))


def read_attached_subnets(
    location: NmapLocation, *, capture: Capture = processes.capture
) -> tuple[AttachedSubnet, ...]:
    """The private subnets this machine is attached to, from Nmap's interface listing; empty if the
    listing cannot be read."""
    result = capture(location.program, ("--iflist",))
    if result is None or result[0] != 0:
        return ()
    return parse_interfaces(result[1])
