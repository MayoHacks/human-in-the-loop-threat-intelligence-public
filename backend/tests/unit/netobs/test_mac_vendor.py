"""The maker's name Nmap reports for a MAC: kept and dropped with it, and filtered at import."""

import pytest

from app.netobs.nmap_xml import MAX_TEXT_CHARS, parse_nmap_xml
from app.netobs.records import Asset
from app.netobs.text_filter import visible_text_or_none

_SHA = "c" * 64
_MAC = "02:00:00:00:00:10"


def _scan(mac_attributes: str) -> bytes:
    return (
        '<nmaprun scanner="nmap" version="7.94"><host><status state="up"/>'
        '<address addr="192.0.2.10" addrtype="ipv4"/>'
        f'<address addrtype="mac" {mac_attributes}/>'
        "</host></nmaprun>"
    ).encode()


def _asset(mac_attributes: str, *, keep_mac: bool = True) -> Asset:
    parsed = parse_nmap_xml(_scan(mac_attributes), source_sha256=_SHA, keep_mac=keep_mac)
    return parsed.assets[0]


def test_the_maker_is_kept_beside_its_mac() -> None:
    asset = _asset(f'addr="{_MAC}" vendor="  Example Devices "')

    assert (asset.mac_address, asset.mac_vendor) == (_MAC, "Example Devices")


def test_dropping_macs_drops_the_maker_too() -> None:
    asset = _asset(f'addr="{_MAC}" vendor="Example Devices"', keep_mac=False)

    assert (asset.mac_address, asset.mac_vendor) == (None, None)


@pytest.mark.parametrize("attributes", ['vendor="Example Devices"', 'addr="nonsense" vendor="X"'])
def test_a_maker_with_no_usable_mac_is_not_kept(attributes: str) -> None:
    assert _asset(attributes).mac_vendor is None


def test_a_missing_maker_is_none() -> None:
    assert _asset(f'addr="{_MAC}"').mac_vendor is None


_HIDDEN = [
    "&#x202E;",  # bidirectional override
    "&#x2066;",  # bidirectional isolate
    "&#x200B;",  # zero-width space
    "&#xFEFF;",  # byte-order mark
    "&#x9;",  # tab
    "&#xA;",  # newline
    "&#x2028;",  # line separator
    "&#xE000;",  # private use
    "&#x34F;",  # combining grapheme joiner
    "&#xFE0F;",  # variation selector 16
    "&#xE0100;",  # variation selector 17
    "&#x180B;",  # Mongolian free variation selector
    "&#x115F;",  # Hangul choseong filler
    "&#x3164;",  # Hangul filler
    "&#x2800;",  # blank braille cell
]


@pytest.mark.parametrize("reference", _HIDDEN)
def test_a_maker_with_a_hidden_or_control_character_is_left_out_and_the_host_kept(
    reference: str,
) -> None:
    asset = _asset(f'addr="{_MAC}" vendor="Example{reference}Devices"')

    assert (asset.mac_address, asset.mac_vendor) == (_MAC, None)


@pytest.mark.parametrize("reference", _HIDDEN)
@pytest.mark.parametrize("edge", ["{}Example Devices", "Example Devices{}", "{}"])
def test_a_hidden_character_at_either_edge_is_not_trimmed_away(reference: str, edge: str) -> None:
    asset = _asset(f'addr="{_MAC}" vendor="{edge.format(reference)}"')

    assert (asset.mac_address, asset.mac_vendor) == (_MAC, None)


def test_a_maker_of_only_ordinary_spaces_is_none() -> None:
    assert _asset(f'addr="{_MAC}" vendor="   "').mac_vendor is None


def test_a_long_maker_is_cut_to_the_text_limit() -> None:
    asset = _asset(f'addr="{_MAC}" vendor="{"x" * (MAX_TEXT_CHARS + 20)}"')

    assert asset.mac_vendor == "x" * MAX_TEXT_CHARS


def test_the_filter_normalizes_to_nfc_and_keeps_ordinary_non_ascii() -> None:
    assert visible_text_or_none("Cafe\u0301 Devices", max_chars=80) == "Caf\u00e9 Devices"
