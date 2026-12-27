"""Building the scan manager for the application (ADR-0032 D3, D4)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.clock import FixedClock
from app.netscan.errors import InvalidAllowedRangesError
from app.netscan.wiring import ENV_ALLOWED_RANGES, build_scan_manager

CLOCK = FixedClock(datetime(2026, 11, 28, 12, 0, tzinfo=UTC))


@pytest.fixture(autouse=True)
def _observations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETWORK_OBSERVATIONS_DIR", str(tmp_path / "observations"))
    monkeypatch.delenv(ENV_ALLOWED_RANGES, raising=False)


@pytest.mark.parametrize("mode", [None, "off", "passive"])
def test_there_is_no_manager_unless_the_mode_is_active(
    monkeypatch: pytest.MonkeyPatch, mode: str | None, tmp_path: Path
) -> None:
    if mode is None:
        monkeypatch.delenv("NETWORK_DISCOVERY_MODE", raising=False)
    else:
        monkeypatch.setenv("NETWORK_DISCOVERY_MODE", mode)
    assert build_scan_manager(CLOCK) is None
    assert not (tmp_path / "observations").exists()  # nothing was created either


def test_an_active_mode_builds_a_manager_under_the_observations_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "active")
    manager = build_scan_manager(CLOCK)
    assert manager is not None
    assert (tmp_path / "observations").is_dir()
    assert manager.detect().uses_configured_ranges is False


def test_configured_ranges_reach_the_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "active")
    monkeypatch.setenv(ENV_ALLOWED_RANGES, "10.99.0.0/16")
    manager = build_scan_manager(CLOCK)
    assert manager is not None and manager.detect().uses_configured_ranges is True


@pytest.mark.parametrize("mode", [None, "off", "passive", "active"])
def test_a_bad_range_setting_is_an_error_in_every_mode(
    monkeypatch: pytest.MonkeyPatch, mode: str | None
) -> None:
    if mode is None:
        monkeypatch.delenv("NETWORK_DISCOVERY_MODE", raising=False)
    else:
        monkeypatch.setenv("NETWORK_DISCOVERY_MODE", mode)
    monkeypatch.setenv(ENV_ALLOWED_RANGES, "192.0.2.0/24")
    with pytest.raises(InvalidAllowedRangesError):
        build_scan_manager(CLOCK)


def test_the_manager_refuses_when_the_mode_is_changed_after_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "active")
    manager = build_scan_manager(CLOCK)
    assert manager is not None
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    from app.netscan.errors import ScanModeError

    with pytest.raises(ScanModeError):
        manager.start("quick", "10.99.5.0/24", attested=True)
