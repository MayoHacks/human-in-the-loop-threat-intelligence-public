"""The two fixed profiles and the one argument builder (ADR-0032 D6; the 19C scan-profiles note)."""

from ipaddress import IPv4Network
from pathlib import Path

import pytest

from app.netscan.errors import UnknownProfileError
from app.netscan.profiles import PROFILES, build_arguments, get_profile

OUTPUT = Path("staging") / "nmap-scan.xml"
TARGET = IPv4Network("10.99.5.0/24")


def test_the_quick_arguments_are_exactly_the_pinned_list() -> None:
    assert build_arguments(get_profile("quick"), TARGET, OUTPUT) == (
        "-sV",
        "--version-intensity",
        "2",
        "--top-ports",
        "100",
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
        str(OUTPUT),
        "--",
        "10.99.5.0/24",
    )


def test_standard_differs_from_quick_only_in_the_port_count() -> None:
    quick = build_arguments(get_profile("quick"), TARGET, OUTPUT)
    standard = build_arguments(get_profile("standard"), TARGET, OUTPUT)
    differing = [(a, b) for a, b in zip(quick, standard, strict=True) if a != b]
    assert differing == [("100", "1000")]


def test_the_timeouts_are_the_pinned_values() -> None:
    assert get_profile("quick").overall_timeout_seconds == 10 * 60
    assert get_profile("standard").overall_timeout_seconds == 90 * 60


def test_the_target_is_last_and_follows_a_double_dash() -> None:
    for profile in PROFILES.values():
        arguments = build_arguments(profile, TARGET, OUTPUT)
        assert arguments[-2:] == ("--", "10.99.5.0/24")
        assert arguments.count("--") == 1


@pytest.mark.parametrize("name", ["quick", "standard"])
def test_nothing_that_widens_a_scan_can_be_produced(name: str) -> None:
    arguments = build_arguments(get_profile(name), TARGET, OUTPUT)
    forbidden = {
        "-O",
        "-A",
        "-sC",
        "-sU",
        "-sS",
        "-sT",
        "-p",
        "-p-",
        "-n",
        "-R",
        "-T4",
        "-T5",
        "--script",
        "--unprivileged",
        "--privileged",
        "--osscan-guess",
        "--min-rate",
        "-iL",
        "-iR",
        "--exclude",
        "--excludefile",
    }
    assert forbidden.isdisjoint(arguments)
    assert not any(a.startswith("--script") for a in arguments)
    assert "--max-rate" in arguments  # the pinned rate cap stays in every profile
    assert "--host-timeout" in arguments  # and so does the per-device cap


def test_only_the_output_path_and_the_target_vary_between_calls() -> None:
    first = build_arguments(get_profile("quick"), IPv4Network("10.99.5.0/24"), Path("a.xml"))
    second = build_arguments(get_profile("quick"), IPv4Network("10.99.6.0/28"), Path("b.xml"))
    changed = [(a, b) for a, b in zip(first, second, strict=True) if a != b]
    assert changed == [("a.xml", "b.xml"), ("10.99.5.0/24", "10.99.6.0/28")]


@pytest.mark.parametrize("name", ["", "QUICK", "full", "quick ", None, 1, "-A", ["quick"]])
def test_an_unknown_profile_is_refused(name: object) -> None:
    with pytest.raises(UnknownProfileError):
        get_profile(name)
