"""Target validation (ADR-0032 D4): a validated network, never a string passed on."""

from ipaddress import IPv4Address, IPv4Network

import pytest

from app.netscan.errors import InvalidAllowedRangesError, TargetRejectedError
from app.netscan.target import (
    PRIVATE_BLOCKS,
    AttachedSubnet,
    check_allowed,
    parse_allowed_ranges,
    parse_target,
    propose_targets,
)


def _attached(address: str, prefix: int) -> AttachedSubnet:
    ip = IPv4Address(address)
    return AttachedSubnet(address=ip, network=IPv4Network((int(ip), prefix), strict=False))


def test_a_private_slash_24_is_accepted_and_returned_as_a_network() -> None:
    assert parse_target("10.99.5.0/24") == IPv4Network("10.99.5.0/24")


def test_narrower_networks_down_to_one_address_are_accepted() -> None:
    assert parse_target("10.99.5.0/28") == IPv4Network("10.99.5.0/28")
    assert parse_target("10.99.5.7/32") == IPv4Network("10.99.5.7/32")


@pytest.mark.parametrize(
    "text",
    [
        "",
        " 10.99.5.0/24",
        "10.99.5.0/24 ",
        "10.99.5.0/24\n",
        "10.99.5.0/24;calc",
        "10.99.5.0/24,10.99.6.0/24",
        "10.99.5.0/24 10.99.6.0/24",
        "10.99.5.1-20",
        "10.99.5.*",
        "10.99.5.0/24/24",
        "10.99.5.0",
        "-sV",
        "--script=x",
        "-10.99.5.0/24",
        "router.example",
        "router.example/24",
        "010.99.5.0/24",
        "10.099.5.0/24",
        "10.99.5/24",
        "10.99.5.0/024",
        "10.99.5.0/24x",
        "10.99.5.0/33",
        "10.99.5.1/24",
        "10.99.5.0/255.255.255.0",
        "::1/128",
        "fd00::/64",
        "::ffff:10.99.5.0/120",
        "2001:db8::/32",
        "１０.99.5.0/24",
        "10.99.5.0/２４",
    ],
)
def test_malformed_and_unusual_forms_are_rejected(text: str) -> None:
    with pytest.raises(TargetRejectedError) as raised:
        parse_target(text)
    assert raised.value.reason == "target_malformed"


@pytest.mark.parametrize("value", [None, 24, b"10.99.5.0/24", ["10.99.5.0/24"], {"a": 1}])
def test_a_non_string_is_rejected(value: object) -> None:
    with pytest.raises(TargetRejectedError):
        parse_target(value)


def test_a_very_long_text_is_rejected() -> None:
    with pytest.raises(TargetRejectedError):
        parse_target("10.99.5.0/24" + " " * 1000)


@pytest.mark.parametrize(
    "text",
    ["192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "127.0.0.0/24", "169.254.1.0/24"]
    + ["100.64.1.0/24", "0.0.0.0/24", "224.0.0.0/24", "198.18.0.0/24"],
)
def test_networks_outside_the_three_private_blocks_are_rejected(text: str) -> None:
    with pytest.raises(TargetRejectedError) as raised:
        parse_target(text)
    assert raised.value.reason == "target_not_private"


def test_every_private_block_is_accepted_by_explicit_containment() -> None:
    for block in PRIVATE_BLOCKS:
        first = next(block.subnets(new_prefix=24))
        assert parse_target(str(first)) == first


@pytest.mark.parametrize("text", ["10.0.0.0/8", "10.99.0.0/16", "10.99.4.0/23"])
def test_a_network_larger_than_a_slash_24_is_rejected(text: str) -> None:
    with pytest.raises(TargetRejectedError) as raised:
        parse_target(text)
    assert raised.value.reason == "target_too_large"


def test_the_rejection_message_never_contains_the_input() -> None:
    with pytest.raises(TargetRejectedError) as raised:
        parse_target("10.99.5.0/24;secret-marker")
    assert "secret-marker" not in str(raised.value)
    assert "10.99" not in str(raised.value)


# --- allowed ranges ---


def test_unset_or_empty_allowed_ranges_mean_the_attached_rule() -> None:
    assert parse_allowed_ranges(None) is None
    assert parse_allowed_ranges("") is None
    assert parse_allowed_ranges("   ") is None


def test_allowed_ranges_are_parsed_as_private_networks() -> None:
    assert parse_allowed_ranges("10.99.0.0/16, 10.98.5.0/24") == (
        IPv4Network("10.99.0.0/16"),
        IPv4Network("10.98.5.0/24"),
    )
    for block in PRIVATE_BLOCKS:
        assert parse_allowed_ranges(str(block)) == (block,)


@pytest.mark.parametrize(
    "raw",
    [
        "192.0.2.0/24",
        "10.99.0.0/16,192.0.2.0/24",
        "0.0.0.0/0",
        "10.0.0.0/7",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "100.64.0.0/10",
        "10.99.0.0/16,",
        ",10.99.0.0/16",
        "10.99.0.0/16,,10.98.0.0/16",
        "10.99.0.5/16",
        "10.99.0.0/16;10.98.0.0/16",
        "router.example",
        "fd00::/8",
        "10.99.0.0",
        "010.99.0.0/16",
    ],
)
def test_a_bad_allowed_range_setting_is_an_error_never_ignored(raw: str) -> None:
    with pytest.raises(InvalidAllowedRangesError):
        parse_allowed_ranges(raw)


# --- the attached-subnet rule ---------------------------------------------------------------------


def test_attached_subnet_of_a_slash_24_is_proposed_as_is() -> None:
    assert propose_targets([_attached("10.99.5.7", 24)]) == (IPv4Network("10.99.5.0/24"),)


def test_a_larger_attached_subnet_proposes_the_slash_24_holding_this_machine() -> None:
    assert propose_targets([_attached("10.99.5.7", 16)]) == (IPv4Network("10.99.5.0/24"),)


def test_non_private_attached_subnets_are_never_proposed() -> None:
    assert propose_targets([_attached("192.0.2.9", 24)]) == ()


def test_proposals_are_sorted_and_deduplicated() -> None:
    attached = [_attached("10.99.7.1", 24), _attached("10.99.5.7", 24), _attached("10.99.5.8", 24)]
    assert propose_targets(attached) == (IPv4Network("10.99.5.0/24"), IPv4Network("10.99.7.0/24"))


def test_a_target_inside_an_attached_subnet_is_allowed_and_can_be_narrowed() -> None:
    attached = [_attached("10.99.5.7", 24)]
    check_allowed(IPv4Network("10.99.5.0/24"), attached=attached, configured_ranges=None)
    check_allowed(IPv4Network("10.99.5.64/28"), attached=attached, configured_ranges=None)


def test_a_target_outside_every_attached_subnet_is_refused() -> None:
    attached = [_attached("10.99.5.7", 24)]
    with pytest.raises(TargetRejectedError) as raised:
        check_allowed(IPv4Network("10.99.6.0/24"), attached=attached, configured_ranges=None)
    assert raised.value.reason == "target_outside_allowed_range"


def test_a_target_cannot_be_widened_beyond_the_attached_subnet() -> None:
    attached = [_attached("10.99.5.7", 28)]
    with pytest.raises(TargetRejectedError):
        check_allowed(IPv4Network("10.99.5.0/24"), attached=attached, configured_ranges=None)


def test_with_no_attached_private_subnet_nothing_is_allowed() -> None:
    with pytest.raises(TargetRejectedError) as raised:
        check_allowed(IPv4Network("10.99.5.0/24"), attached=[], configured_ranges=None)
    assert raised.value.reason == "no_allowed_range"


def test_configured_ranges_replace_the_attached_rule() -> None:
    ranges = (IPv4Network("10.99.0.0/16"),)
    attached = [_attached("10.98.1.1", 24)]
    check_allowed(IPv4Network("10.99.40.0/24"), attached=attached, configured_ranges=ranges)
    with pytest.raises(TargetRejectedError) as raised:
        check_allowed(IPv4Network("10.98.1.0/24"), attached=attached, configured_ranges=ranges)
    assert raised.value.reason == "target_outside_allowed_range"
