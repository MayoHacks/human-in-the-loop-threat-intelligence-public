"""``backend/scripts/import_network_observations.py`` (Phase 18, ADR-0030).

In-process ``main(argv)``, ``SystemExit`` for the exit code, and the output directory redirected to
a temporary path."""

import json
from pathlib import Path

import pytest

from app.netobs.importer import ENV_OUTPUT_DIR
from app.netobs.mode import ENV_VAR
from scripts import import_network_observations as cli

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "netobs" / "synthetic_nmap.xml"


@pytest.fixture(autouse=True)
def _out_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    out = tmp_path / "out"
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(out))
    return out


def test_imports_and_prints_counts_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], _out_dir: Path
) -> None:
    monkeypatch.setenv(ENV_VAR, "passive")

    cli.main(["--file", str(FIXTURE), "--attest-own-network"])

    out = capsys.readouterr().out
    payload = json.loads(out)
    assert (payload["host_count"], payload["service_count"], payload["link_count"]) == (3, 6, 2)
    assert payload["already_imported"] is False
    assert payload["mac_addresses_kept"] is True  # kept locally by default
    # The output names no address, host name, MAC, or path.
    for secret in ("192.0.2", "example", "2001:db8", "02:00:00", str(_out_dir)):
        assert secret not in out
    assert (_out_dir / payload["source_sha256"] / "records.json").is_file()


def test_drop_mac_drops_them_and_keep_mac_is_accepted_and_does_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv(ENV_VAR, "passive")

    cli.main(["--file", str(FIXTURE), "--attest-own-network", "--keep-mac"])
    assert json.loads(capsys.readouterr().out)["mac_addresses_kept"] is True

    monkeypatch.setenv(ENV_OUTPUT_DIR, str(tmp_path / "other"))
    cli.main(["--file", str(FIXTURE), "--attest-own-network", "--drop-mac"])
    assert json.loads(capsys.readouterr().out)["mac_addresses_kept"] is False


def test_a_repeat_with_the_other_mac_setting_is_refused_in_fixed_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(ENV_VAR, "passive")
    cli.main(["--file", str(FIXTURE), "--attest-own-network"])
    capsys.readouterr()

    with pytest.raises(SystemExit) as exc:
        cli.main(["--file", str(FIXTURE), "--attest-own-network", "--drop-mac"])

    assert exc.value.code == 1
    captured = capsys.readouterr()
    error = json.loads(captured.err)
    assert captured.out == "" and error["error"] == "mac_setting_conflict"
    assert "192.0.2" not in captured.err and "02:00" not in captured.err


def test_a_second_run_reports_already_imported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(ENV_VAR, "passive")
    cli.main(["--file", str(FIXTURE), "--attest-own-network"])
    capsys.readouterr()

    cli.main(["--file", str(FIXTURE), "--attest-own-network"])

    assert json.loads(capsys.readouterr().out)["already_imported"] is True


def _expect_failure(argv: list[str], capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    return json.loads(captured.err)  # type: ignore[no-any-return]


def test_refuses_when_the_mode_is_off(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], _out_dir: Path
) -> None:
    monkeypatch.delenv(ENV_VAR, raising=False)
    error = _expect_failure(["--file", str(FIXTURE), "--attest-own-network"], capsys)
    assert error["error"] == "discovery_disabled"
    assert not _out_dir.exists()


def test_active_mode_is_refused_for_an_unknown_value_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(ENV_VAR, "bogus")
    error = _expect_failure(["--file", str(FIXTURE), "--attest-own-network"], capsys)
    assert error["error"] == "unknown_discovery_mode"


def test_refuses_without_the_attestation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(ENV_VAR, "passive")
    error = _expect_failure(["--file", str(FIXTURE)], capsys)
    assert error["error"] == "attestation_required"


def test_an_unsafe_file_is_reported_without_its_path(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv(ENV_VAR, "passive")
    bad = tmp_path / "secret-name.xml"
    bad.write_text('<!DOCTYPE nmaprun [<!ENTITY a "x">]><nmaprun scanner="nmap"/>')

    error = _expect_failure(["--file", str(bad), "--attest-own-network"], capsys)

    assert error["error"] == "unsafe_input"
    assert "secret-name" not in json.dumps(error)


def test_requires_a_file_argument() -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code == 2
