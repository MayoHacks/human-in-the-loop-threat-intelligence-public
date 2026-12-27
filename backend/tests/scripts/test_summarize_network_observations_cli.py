"""Summary command privacy, selection, and mode-gate tests."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.clock import FixedClock
from app.netobs.importer import ENV_OUTPUT_DIR, import_asset_list_file
from app.netobs.mode import ENV_VAR
from scripts import summarize_network_observations as cli

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "netobs" / "synthetic_assets.csv"
CLOCK = FixedClock(datetime(2026, 11, 20, 12, 0, tzinfo=UTC))


@pytest.fixture(autouse=True)
def _out_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    out = tmp_path / "out"
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(out))
    monkeypatch.setenv(ENV_VAR, "passive")
    return out


def _expect_failure(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert isinstance(exc.value.code, int)
    return exc.value.code, captured.err


def test_summary_prints_only_aggregates_and_does_not_modify_the_import(
    capsys: pytest.CaptureFixture[str], _out_dir: Path
) -> None:
    imported = import_asset_list_file(FIXTURE, attested=True, clock=CLOCK)
    records_path = imported.output_dir / "records.json"
    before = records_path.read_bytes()

    cli.main(["--source-sha256", imported.manifest.source_sha256])

    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["totals"] == {"hosts": 3, "service_observations": 3, "links": 0}
    assert "192.0.2.10" not in out
    assert "asset-alpha.lab.example" not in out
    assert "02:00:00:00:00:10" not in out
    assert str(_out_dir) not in out
    assert records_path.read_bytes() == before


def test_list_reports_hash_counts_and_import_time_without_observation_values(
    capsys: pytest.CaptureFixture[str], _out_dir: Path
) -> None:
    imported = import_asset_list_file(FIXTURE, attested=True, clock=CLOCK)

    cli.main(["--list"])

    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload == {
        "imports": [
            {
                "source_sha256": imported.manifest.source_sha256,
                "host_count": 3,
                "service_count": 3,
                "link_count": 0,
                "imported_at": "2026-11-20T12:00:00Z",
            }
        ]
    }
    assert "192.0.2.10" not in out
    assert "asset-alpha.lab.example" not in out
    assert str(_out_dir) not in out


def test_list_on_an_empty_root_is_read_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], _out_dir: Path
) -> None:
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(_out_dir / "missing"))
    assert not (_out_dir / "missing").exists()

    cli.main(["--list"])

    assert json.loads(capsys.readouterr().out) == {"imports": []}
    assert not (_out_dir / "missing").exists()


def test_mode_off_and_bad_hash_fail_with_fixed_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], _out_dir: Path
) -> None:
    monkeypatch.delenv(ENV_VAR, raising=False)
    code, err = _expect_failure(["--list"], capsys)
    assert code == 1
    assert json.loads(err)["error"] == "discovery_disabled"
    assert str(_out_dir) not in err

    monkeypatch.setenv(ENV_VAR, "passive")
    code, err = _expect_failure(["--source-sha256", "../private-path"], capsys)
    assert code == 1
    assert json.loads(err) == {
        "error": "invalid_observation_import",
        "message": "The source hash is invalid.",
    }
    assert "private-path" not in err
    assert str(_out_dir) not in err


def test_missing_import_and_argument_errors_do_not_echo_paths(
    capsys: pytest.CaptureFixture[str], _out_dir: Path
) -> None:
    code, err = _expect_failure(["--source-sha256", "b" * 64], capsys)
    assert code == 1
    assert json.loads(err)["message"] == "The selected import is missing or unreadable."
    assert str(_out_dir) not in err

    code, err = _expect_failure(["--other", "private-path"], capsys)
    assert code == 2
    assert "invalid command arguments" in err
    assert "private-path" not in err
    assert str(_out_dir) not in err
