"""Finding Nmap and the attached subnets (ADR-0032 D4, D6): nothing is installed or downloaded."""

import sys
from collections.abc import Callable, Sequence
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

import pytest

from app.netscan.discovery import (
    NMAP_FILE_NAME,
    NmapLocation,
    locate_nmap,
    parse_interfaces,
    probe_nmap,
    read_attached_subnets,
)
from app.netscan.errors import NmapUnavailableError
from app.netscan.profiles import MIN_NMAP_VERSION
from app.netscan.target import AttachedSubnet
from tests.unit.netscan.conftest import LISTING


def _capture(code: int, text: str) -> Callable[..., tuple[int, str] | None]:
    return lambda program, arguments: (code, text)


def test_a_current_nmap_is_accepted_and_its_version_recorded() -> None:
    found = probe_nmap(("nmap",), capture=_capture(0, "Nmap version 7.94 ( https://nmap.org )\n"))
    assert found == NmapLocation(program=("nmap",), version="7.94")


def test_the_owners_checked_version_is_the_minimum() -> None:
    assert MIN_NMAP_VERSION == (7, 80)
    probe_nmap(("nmap",), capture=_capture(0, "Nmap version 7.80 ( https://nmap.org )"))


@pytest.mark.parametrize("text", ["Nmap version 7.70 ( x )", "Nmap version 6.47 ( x )"])
def test_an_older_nmap_is_refused_with_a_fixed_reason(text: str) -> None:
    with pytest.raises(NmapUnavailableError) as raised:
        probe_nmap(("nmap",), capture=_capture(0, text))
    assert raised.value.reason == "nmap_too_old"


@pytest.mark.parametrize(
    "result", [None, (1, "Nmap version 7.94 ( x )"), (0, "not nmap"), (0, ""), (0, "Ncat 7.94")]
)
def test_a_missing_or_unreadable_program_is_reported_as_missing(
    result: tuple[int, str] | None,
) -> None:
    with pytest.raises(NmapUnavailableError) as raised:
        probe_nmap(("nmap",), capture=lambda program, arguments: result)
    assert raised.value.reason == "nmap_missing"


def test_a_real_subprocess_probe_works_with_the_fake(
    fake_nmap: Callable[..., tuple[str, ...]],
) -> None:
    found = probe_nmap(fake_nmap("ok", "7.94"))
    assert found.version == "7.94"
    assert found.program[0] == sys.executable


def _program(directory: Path, name: str = NMAP_FILE_NAME) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text("", encoding="utf-8")
    return path


def test_locate_uses_an_install_folder_before_the_path(tmp_path: Path) -> None:
    installed = _program(tmp_path / "installed")
    on_path = _program(tmp_path / "bin")
    seen: list[str] = []

    def capture(program: object, arguments: object) -> tuple[int, str]:
        seen.append(str(program))
        return 0, "Nmap version 7.94 ( x )"

    found = locate_nmap(path_dirs=[str(on_path.parent)], install_paths=[installed], capture=capture)
    assert found.program == (str(installed.resolve()),)
    assert len(seen) == 1


def test_locate_falls_back_to_the_path(tmp_path: Path) -> None:
    on_path = _program(tmp_path / "bin")
    found = locate_nmap(
        path_dirs=[str(tmp_path / "empty"), str(on_path.parent)],
        install_paths=[tmp_path / "missing" / NMAP_FILE_NAME],
        capture=_capture(0, "Nmap version 7.94 ( x )"),
    )
    assert found.program == (str(on_path.resolve()),)


def test_locate_reports_missing_when_nothing_is_found(tmp_path: Path) -> None:
    with pytest.raises(NmapUnavailableError) as raised:
        locate_nmap(path_dirs=[str(tmp_path)], install_paths=[tmp_path / "nope"])
    assert raised.value.reason == "nmap_missing"


def test_a_program_in_the_working_directory_is_never_run_and_the_next_one_is_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    planted = _program(tmp_path / "work")
    real = _program(tmp_path / "bin")
    monkeypatch.chdir(planted.parent)
    called: list[str] = []

    def capture(program: Sequence[str], arguments: object) -> tuple[int, str]:
        called.append(program[0])
        return 0, "Nmap version 7.94 ( x )"

    found = locate_nmap(
        path_dirs=[str(planted.parent), str(real.parent)], install_paths=[], capture=capture
    )
    assert called == [str(real.resolve())]
    assert found.program == (str(real.resolve()),)


@pytest.mark.parametrize("entry", ["", ".", "bin", "..\bin", "./bin"])
def test_empty_and_relative_path_entries_are_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    _program(tmp_path / "bin")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(NmapUnavailableError):
        locate_nmap(path_dirs=[entry], install_paths=[], capture=_capture(0, "Nmap version 7.94"))


@pytest.mark.parametrize("name", ["nmap.bat", "nmap.cmd", "nmap.ps1", "nmap2.exe", "nmap.exe.txt"])
def test_only_a_program_named_exactly_nmap_is_accepted(tmp_path: Path, name: str) -> None:
    script = _program(tmp_path / "bin", name)
    called: list[object] = []

    def capture(program: object, arguments: object) -> tuple[int, str]:
        called.append(program)
        return 0, "Nmap version 7.94 ( x )"

    with pytest.raises(NmapUnavailableError):
        locate_nmap(path_dirs=[str(script.parent)], install_paths=[script], capture=capture)
    assert called == []


# --- the interface listing ---


def test_only_up_private_non_loopback_interfaces_become_attached_subnets() -> None:
    assert parse_interfaces(LISTING) == (
        AttachedSubnet(address=IPv4Address("10.99.5.7"), network=IPv4Network("10.99.5.0/24")),
    )


def test_interfaces_after_the_routes_heading_are_ignored() -> None:
    text = LISTING + "10.99.9.1/24 ethernet up\n"
    assert len(parse_interfaces(text)) == 1


@pytest.mark.parametrize(
    "text", ["", "garbage", "************ INTERFACES ************\n", "\x00\x01"]
)
def test_unreadable_listings_give_no_subnets_and_raise_nothing(text: str) -> None:
    assert parse_interfaces(text) == ()


def test_an_out_of_range_octet_or_prefix_is_skipped() -> None:
    assert (
        parse_interfaces("eth0 10.99.5.999/24 ethernet up\neth1 10.99.5.7/99 ethernet up\n") == ()
    )


def test_duplicate_interfaces_are_reported_once() -> None:
    line = "eth0 (x) 10.99.5.7/24 ethernet up 1500\n"
    assert len(parse_interfaces(line * 3)) == 1


def test_reading_subnets_runs_only_the_interface_listing() -> None:
    calls: list[tuple[object, object]] = []

    def capture(program: object, arguments: object) -> tuple[int, str]:
        calls.append((program, arguments))
        return 0, LISTING

    location = NmapLocation(program=("nmap",), version="7.94")
    assert len(read_attached_subnets(location, capture=capture)) == 1
    assert calls == [(("nmap",), ("--iflist",))]


def test_a_failed_listing_gives_no_subnets() -> None:
    location = NmapLocation(program=("nmap",), version="7.94")
    assert read_attached_subnets(location, capture=_capture(1, LISTING)) == ()
    assert read_attached_subnets(location, capture=lambda program, arguments: None) == ()
