"""The curated maker list: whole-word matching, and no hint for anything not on it."""

import pytest

from app.netobs.assess.maker_hints import _MAKERS, maker_hint


@pytest.mark.parametrize(
    ("device_type", "name"),
    [(device_type, name) for device_type, names in _MAKERS.items() for name in names],
)
def test_each_listed_maker_hints_at_its_type(device_type: str, name: str) -> None:
    assert maker_hint(f"Example {name.upper()}  Holdings, Ltd.") == device_type


def test_a_listed_name_appears_in_only_one_group() -> None:
    names = [name for group in _MAKERS.values() for name in group]

    assert len(names) == len(set(names))


@pytest.mark.parametrize(
    "vendor",
    [
        None,
        "",
        "Example Devices",
        "Harrison Example",
        "Arlotta Example",
        "Nonaruba Example",
        "Arrisx",  # a letter after
        "Arris2",  # a digit after
        "Arris_gateway",  # an underscore is part of a word
        "Arris\u00e9",  # a non-ASCII letter after
        "\u00e9arris",  # a non-ASCII letter before
    ],
)
def test_an_unlisted_maker_or_a_name_inside_another_word_gives_no_hint(vendor: str | None) -> None:
    assert maker_hint(vendor) is None


@pytest.mark.parametrize("vendor", ["Arris", "Arris Group", "Example, Arris.", "Example (Arris)"])
def test_punctuation_and_spaces_are_boundaries(vendor: str) -> None:
    assert maker_hint(vendor) == "router_gateway"


@pytest.mark.parametrize(
    "name",
    [
        # Makers of many kinds of device: their name says nothing about one device.
        "Ubiquiti",  # switches, access points, cameras, door access, phones
        "Seiko Epson",  # printers, projectors, scanners, robots, watches
        "Ricoh",  # printers, cameras, projectors
        "Canon",
        "Hewlett Packard",
        "HP Inc",
        "TP-Link",
        "Zebra Technologies",
        "Wyze Labs",
        "Samsung Electronics",
        "Sony",
        "Panasonic",
        "LG Electronics",
        "Apple",
        "Huawei Technologies",
        "Xiaomi",
        "Amazon Technologies",
        "Google",
        "Hanwha Aerospace",
    ],
)
def test_makers_of_many_kinds_of_device_stay_off_the_list(name: str) -> None:
    assert maker_hint(f"{name} Co., Ltd.") is None
