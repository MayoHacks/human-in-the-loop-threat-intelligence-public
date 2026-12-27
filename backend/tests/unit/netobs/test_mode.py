"""``NETWORK_DISCOVERY_MODE`` (ADR-0030 D4, ADR-0032 D3): off by default, passive enables the data
paths, active includes everything passive allows and is the only mode that allows a scan."""

import pytest

from app.netobs.errors import (
    DiscoveryDisabledError,
    ScanDisabledError,
    UnknownDiscoveryModeError,
)
from app.netobs.mode import (
    ENV_VAR,
    get_network_discovery_mode,
    require_active_mode,
    require_data_mode,
    require_passive_mode,
)


def test_unset_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_VAR, raising=False)
    assert get_network_discovery_mode() == "off"


@pytest.mark.parametrize("value", ["off", "passive", "active"])
def test_valid_values(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(ENV_VAR, value)
    assert get_network_discovery_mode() == value


@pytest.mark.parametrize(
    "value", ["", "Passive", "Active", "on", "true", "scan", " passive", "active "]
)
def test_unknown_values_are_errors_never_a_silent_default(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(ENV_VAR, value)
    with pytest.raises(UnknownDiscoveryModeError):
        get_network_discovery_mode()


def test_the_unknown_mode_message_names_all_three_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR, "bogus")
    with pytest.raises(UnknownDiscoveryModeError, match="off, passive, active"):
        get_network_discovery_mode()


def test_the_data_gate_refuses_only_when_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_VAR, raising=False)
    with pytest.raises(DiscoveryDisabledError):
        require_data_mode()
    for value in ("passive", "active"):  # active includes everything passive allows
        monkeypatch.setenv(ENV_VAR, value)
        require_data_mode()


def test_the_scan_gate_allows_only_active(monkeypatch: pytest.MonkeyPatch) -> None:
    for value in (None, "off", "passive"):
        if value is None:
            monkeypatch.delenv(ENV_VAR, raising=False)
        else:
            monkeypatch.setenv(ENV_VAR, value)
        with pytest.raises(ScanDisabledError):
            require_active_mode()
    monkeypatch.setenv(ENV_VAR, "active")
    require_active_mode()


def test_the_passive_only_gate_is_still_exact(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_VAR, raising=False)
    with pytest.raises(DiscoveryDisabledError):
        require_passive_mode()
    monkeypatch.setenv(ENV_VAR, "active")
    with pytest.raises(DiscoveryDisabledError):
        require_passive_mode()
    monkeypatch.setenv(ENV_VAR, "passive")
    require_passive_mode()
