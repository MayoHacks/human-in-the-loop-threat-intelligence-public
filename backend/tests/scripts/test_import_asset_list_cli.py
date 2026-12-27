"""CSV importer command tests using an in-process entry point and a temporary data directory."""

import json
from pathlib import Path

import pytest

from app.netobs.importer import ENV_OUTPUT_DIR
from app.netobs.mode import ENV_VAR
from scripts import import_asset_list as cli

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "netobs" / "synthetic_assets.csv"


@pytest.fixture(autouse=True)
def _out_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    out = tmp_path / "out"
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(out))
    return out


def _expect_failure(argv: list[str], capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    return json.loads(captured.err)  # type: ignore[no-any-return]


def test_imports_and_prints_counts_and_hash_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], _out_dir: Path
) -> None:
    monkeypatch.setenv(ENV_VAR, "passive")

    cli.main(["--file", str(FIXTURE), "--attest-own-network"])

    out = capsys.readouterr().out
    payload = json.loads(out)
    assert (payload["host_count"], payload["service_count"], payload["link_count"]) == (3, 3, 0)
    assert payload["already_imported"] is False
    assert payload["mac_addresses_kept"] is True and payload["mac_values_dropped"] == 0
    for private_value in ("192.0.2.10", "asset-alpha.lab.example", "2001:db8", str(_out_dir)):
        assert private_value not in out
    assert (_out_dir / payload["source_sha256"] / "records.json").is_file()


def test_a_malformed_mac_cell_is_counted_not_a_reason_to_reject_the_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv(ENV_VAR, "passive")
    csv_path = tmp_path / "assets.csv"
    csv_path.write_text(
        "address,mac\n192.0.2.10,not-a-mac\n192.0.2.11,00-00-5E-00-53-01\n", encoding="utf-8"
    )

    cli.main(["--file", str(csv_path), "--attest-own-network"])

    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["host_count"] == 2 and payload["mac_values_dropped"] == 1
    assert "00:00:5E" not in out and "00-00-5E" not in out


def test_a_second_run_reports_already_imported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(ENV_VAR, "passive")
    cli.main(["--file", str(FIXTURE), "--attest-own-network"])
    capsys.readouterr()

    cli.main(["--file", str(FIXTURE), "--attest-own-network"])

    assert json.loads(capsys.readouterr().out)["already_imported"] is True


def test_mode_and_attestation_gates_run_before_import(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], _out_dir: Path
) -> None:
    monkeypatch.delenv(ENV_VAR, raising=False)
    error = _expect_failure(["--file", str(FIXTURE), "--attest-own-network"], capsys)
    assert error["error"] == "discovery_disabled"
    assert not _out_dir.exists()

    monkeypatch.setenv(ENV_VAR, "passive")
    error = _expect_failure(["--file", str(FIXTURE)], capsys)
    assert error["error"] == "attestation_required"
    assert not _out_dir.exists()


def test_invalid_input_error_does_not_echo_values_or_paths(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv(ENV_VAR, "passive")
    bad = tmp_path / "private-hostname.csv"
    bad.write_text(
        "address,hostname\nnot-an-address,private-hostname.lab.example\n", encoding="utf-8"
    )

    error = _expect_failure(["--file", str(bad), "--attest-own-network"], capsys)

    serialized = json.dumps(error)
    assert error["error"] == "invalid_observation_file"
    assert "Row 2" in serialized and "address" in serialized
    assert "private-hostname" not in serialized
    assert str(bad) not in serialized


def test_argument_errors_use_fixed_text_without_echoing_unknown_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--unknown", "private-path.csv"])

    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert "invalid command arguments" in captured.err
    assert "private-path.csv" not in captured.err
    assert captured.out == ""
