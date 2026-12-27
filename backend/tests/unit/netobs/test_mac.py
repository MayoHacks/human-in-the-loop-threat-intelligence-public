"""MAC helpers (ADR-0030 MAC amendment, 2026-11-26). Only addresses that cannot belong to a real
device appear here: locally administered ones, and the ranges RFC 9542 (which obsoletes RFC 7042,
section 2.1.4) assigns for documentation: unicast ``00-00-5E-00-53-00`` to ``-FF`` and multicast
``01-00-5E-90-10-00`` to ``-FF``."""

import pytest

from app.netobs.mac import is_usable_identity, normalize_mac

DOC_UNICAST = "00:00:5E:00:53:01"
DOC_MULTICAST = "01:00:5E:90:10:01"
LOCAL = "02:00:00:00:00:10"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (DOC_UNICAST, DOC_UNICAST),
        ("00:00:5e:00:53:01", DOC_UNICAST),
        ("00-00-5E-00-53-01", DOC_UNICAST),  # the form Windows prints
        ("00-00-5e-00-53-01", DOC_UNICAST),
        ("  00:00:5E:00:53:01  ", DOC_UNICAST),
        (LOCAL, LOCAL),
    ],
)
def test_normalize_accepts_colon_and_hyphen_forms(text: str, expected: str) -> None:
    assert normalize_mac(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "not-a-mac",
        "00:00:5E:00:53",  # too short
        "00:00:5E:00:53:01:02",  # too long
        "00:00:5E-00:53-01",  # mixed separators
        "0000.5E00.5301",  # dotted form is not accepted
        "00:00:5E:00:53:0G",  # not hex
        "000:00:5E:00:53:01",
    ],
)
def test_normalize_rejects_anything_that_is_not_a_mac(text: str | None) -> None:
    assert normalize_mac(text) is None


def test_a_universally_administered_unicast_mac_is_a_usable_identity() -> None:
    assert is_usable_identity(DOC_UNICAST) is True
    assert is_usable_identity("00-00-5e-00-53-01") is True


@pytest.mark.parametrize(
    "mac",
    [
        LOCAL,  # locally administered: private Wi-Fi addresses can change per network
        "0A:00:00:00:00:01",  # locally administered (second-least-significant bit set)
        DOC_MULTICAST,  # a group address is not one device
        "FF:FF:FF:FF:FF:FF",  # broadcast
        "00:00:00:00:00:00",  # the placeholder some firmware reports
        "garbage",
        "",
    ],
)
def test_other_macs_are_not_usable_identities(mac: str) -> None:
    assert is_usable_identity(mac) is False
