"""Committed network fixtures must be synthetic (``docs/local-network-data.md``).

Every IP address literal in a committed fixture must be in a documentation range (RFC 5737 for
IPv4, RFC 3849 for IPv6) or an invented private range, and every host name must end in
``.example`` or ``.invalid``. This is a guard against someone committing real scan output.
"""

import csv
import io
import ipaddress
import re
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "netobs"
_ALLOWED_NETWORKS = [
    ipaddress.ip_network(n)
    for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32", "10.99.0.0/16")
]
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IPV6 = re.compile(r"[0-9A-Fa-f:]*:[0-9A-Fa-f:]+")
_NAME = re.compile(r'name="([^"]+)"')
_MAC = re.compile(r'addr="([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})"')


def _fixture_files() -> list[Path]:
    return sorted(p for p in FIXTURES.rglob("*") if p.is_file())


def _addresses(path: Path, text: str) -> set[str]:
    if path.suffix == ".csv":
        return {row["address"] for row in csv.DictReader(io.StringIO(text)) if row.get("address")}
    return set(_IPV4.findall(text)) | set(_IPV6.findall(text))


def _hostnames(path: Path, text: str) -> list[str]:
    if path.suffix == ".csv":
        return [row["hostname"] for row in csv.DictReader(io.StringIO(text)) if row.get("hostname")]
    return _NAME.findall(text)


def _macs(path: Path, text: str) -> list[str]:
    if path.suffix == ".csv":
        return [row["mac"] for row in csv.DictReader(io.StringIO(text)) if row.get("mac")]
    return _MAC.findall(text)


def _assert_addresses_are_synthetic(path: Path, text: str) -> None:
    for literal in _addresses(path, text):
        try:
            address = ipaddress.ip_address(literal)
        except ValueError:
            continue  # a version string such as 7.94.0.1, not an address
        assert any(address in net for net in _ALLOWED_NETWORKS), (
            f"{path.name} contains an address outside the documentation ranges: {literal}"
        )


def test_there_is_at_least_one_fixture() -> None:
    assert _fixture_files()


@pytest.mark.parametrize("path", _fixture_files(), ids=lambda p: p.name)
def test_addresses_are_documentation_or_invented_private(path: Path) -> None:
    text = path.read_text("utf-8")
    _assert_addresses_are_synthetic(path, text)


def test_fixture_guard_rejects_an_address_outside_the_synthetic_ranges() -> None:
    text = "address,hostname\n100.64.0.1,asset.example\n"

    with pytest.raises(AssertionError):
        _assert_addresses_are_synthetic(Path("synthetic_assets.csv"), text)


@pytest.mark.parametrize("path", _fixture_files(), ids=lambda p: p.name)
def test_host_names_end_in_example_or_invalid(path: Path) -> None:
    for name in _hostnames(path, path.read_text("utf-8")):
        if "." not in name:
            continue
        assert name.endswith((".example", ".invalid")), f"{path.name}: {name}"


_DOCUMENTATION_MAC_PREFIX = "00:00:5E:00:53:"
"""RFC 9542 (which obsoletes RFC 7042), section 2.1.4: ``00-00-5E-00-53-00`` to ``-FF`` is assigned
for unicast documentation use, so no real device carries one. It is the only universally
administered range a fixture may use (the MAC amendment of 2026-11-26 needs one to test host
identity); every other fixture MAC must be locally administered."""


def _is_synthetic_mac(mac: str) -> bool:
    if mac.upper().startswith(_DOCUMENTATION_MAC_PREFIX):
        return True
    return bool(int(mac.split(":")[0], 16) & 0x02)  # locally administered


@pytest.mark.parametrize("path", _fixture_files(), ids=lambda p: p.name)
def test_mac_addresses_are_locally_administered_or_in_the_documentation_range(path: Path) -> None:
    for mac in _macs(path, path.read_text("utf-8")):
        assert _is_synthetic_mac(mac), f"{path.name}: {mac} could belong to a real device"


def test_the_synthetic_mac_rule_accepts_only_what_it_means_to() -> None:
    assert _is_synthetic_mac("02:00:00:00:00:10")  # locally administered
    assert _is_synthetic_mac("00:00:5e:00:53:ff")  # the documentation range, either case
    # Built from parts so that this file carries no MAC-shaped literal that could belong to a real
    # device (the repository-wide check in tests/security would rightly flag one). 00-00-5E-00-01-xx
    # is a real VRRP block, one byte away from the documentation range.
    for parts in (
        ("00", "00", "5E", "00", "01", "01"),
        ("00", "1A", "2B", "3C", "4D", "5E"),
        ("00", "00", "5E", "00", "54", "01"),
    ):
        assert not _is_synthetic_mac(":".join(parts))
