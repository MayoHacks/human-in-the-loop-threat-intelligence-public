"""``backend/scripts/accept_baseline.py`` (Phase 18, 18D-2): in-process ``main(argv)`` with a
temporary observations directory."""

import json
from pathlib import Path

import pytest

from app.clock import SystemClock
from app.netobs.importer import ENV_OUTPUT_DIR, import_nmap_file
from app.netobs.mode import ENV_VAR
from scripts import accept_baseline as cli

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "netobs" / "synthetic_nmap.xml"


@pytest.fixture
def sha(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(tmp_path / "out"))
    monkeypatch.setenv(ENV_VAR, "passive")
    result = import_nmap_file(FIXTURE, attested=True, clock=SystemClock())
    return result.manifest.source_sha256


def test_accepts_and_prints_the_record_without_the_attestation_text(
    sha: str, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["--import-id", sha, "--attest-own-network"])

    payload = json.loads(capsys.readouterr().out)
    assert payload["sequence"] == 1 and payload["import_sha256"] == sha
    assert payload["already_current"] is False and "attestation" not in payload


def test_show_prints_the_current_baseline_or_none(
    sha: str, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["--show"])
    assert json.loads(capsys.readouterr().out) == {"baseline": None}

    cli.main(["--import-id", sha, "--attest-own-network"])
    capsys.readouterr()
    cli.main(["--show"])
    assert json.loads(capsys.readouterr().out)["import_sha256"] == sha


def _fail(argv: list[str], capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    parsed: dict[str, str] = json.loads(captured.err)
    return parsed


def test_refuses_without_the_attestation(sha: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert _fail(["--import-id", sha], capsys)["error"] == "attestation_required"


def test_refuses_when_the_mode_is_off(
    sha: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(ENV_VAR, "off")
    assert (
        _fail(["--import-id", sha, "--attest-own-network"], capsys)["error"] == "discovery_disabled"
    )


def test_refuses_an_unknown_import_and_a_missing_id_with_fixed_text(
    sha: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    err = _fail(["--import-id", "e" * 64, "--attest-own-network"], capsys)
    assert err["error"] == "import_not_found" and str(tmp_path) not in json.dumps(err)
    assert _fail(["--attest-own-network"], capsys)["error"] == "missing_import_id"
