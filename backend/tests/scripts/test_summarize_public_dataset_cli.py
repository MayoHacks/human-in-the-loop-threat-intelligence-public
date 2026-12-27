"""CLI tests for JSON summaries and fixed errors."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.publicdata.epss import parse_epss
from app.publicdata.manifest import build_manifest, manifest_to_json, sha256_hex
from scripts import summarize_public_dataset

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "publicdata" / "epss_format_fixture.csv"


def _write_epss_snapshot(root: Path) -> None:
    raw = FIX.read_bytes()
    digest = sha256_hex(raw)
    parsed = parse_epss(raw, snapshot_sha256=digest)
    manifest = build_manifest(
        source="epss",
        source_url="https://fixture.invalid/epss",
        file_name="format-fixture.csv",
        retrieved_at=datetime(2026, 10, 22, tzinfo=UTC),
        data=raw,
        record_count=len(parsed.scores),
        source_version=parsed.model_version,
        source_date=parsed.score_date,
    )
    directory = root / "epss" / digest
    directory.mkdir(parents=True)
    (directory / "raw.bin").write_bytes(raw)
    (directory / "manifest.json").write_text(manifest_to_json(manifest), encoding="utf-8")


def test_cli_prints_valid_json_for_built_snapshot(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_epss_snapshot(tmp_path)
    summarize_public_dataset.main(["--root", str(tmp_path)])

    result = json.loads(capsys.readouterr().out)
    assert result["sources"]["epss"]["latest"]["record_count"] == 4
    assert "not present" in result["sources"]["cisa_kev"]["status"]


def test_cli_bad_root_uses_fixed_error(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    bad_root = tmp_path / "root-file"
    bad_root.write_text("private local contents", encoding="utf-8")
    with pytest.raises(SystemExit) as caught:
        summarize_public_dataset.main(["--root", str(bad_root)])

    assert caught.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error == {
        "error": "invalid_snapshot",
        "message": "The selected public data snapshot is missing or unreadable.",
    }
    assert "private" not in json.dumps(error)
