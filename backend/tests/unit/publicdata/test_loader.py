"""Read-only loader tests use hand-built invented fixture snapshots."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from app.publicdata._common import ParseLimits
from app.publicdata.epss import parse_epss
from app.publicdata.kev import ParsedKev, parse_kev
from app.publicdata.loader import (
    PublicDatasetLoadError,
    list_snapshots,
    load_latest,
)
from app.publicdata.manifest import build_manifest, manifest_to_json, sha256_hex
from app.publicdata.nvd import parse_nvd_page

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "publicdata"


def _fixture(source: str) -> bytes:
    files = {
        "cisa_kev": "kev_format_fixture.json",
        "epss": "epss_format_fixture.csv",
        "nvd_cve": "nvd_format_fixture.json",
    }
    return (FIX / files[source]).read_bytes()


def _snapshot(
    root: Path,
    source: str,
    raw: bytes,
    retrieved_at: datetime,
    *,
    expected_hash: str | None = None,
) -> Path:
    digest = expected_hash or sha256_hex(raw)
    count: int
    dropped: tuple[str, ...]
    version: str | None
    source_date: date | None
    if source == "cisa_kev":
        parsed_kev = parse_kev(raw, snapshot_sha256=digest)
        count, dropped = len(parsed_kev.entries), ()
        version, source_date = parsed_kev.catalog_version, parsed_kev.released
    elif source == "epss":
        parsed_epss = parse_epss(raw, snapshot_sha256=digest)
        count, dropped = len(parsed_epss.scores), ()
        version, source_date = parsed_epss.model_version, parsed_epss.score_date
    else:
        parsed_nvd = parse_nvd_page(raw, snapshot_sha256=digest)
        count, dropped = len(parsed_nvd.records), parsed_nvd.dropped_reasons
        version, source_date = None, None
    manifest = build_manifest(
        source=source,  # type: ignore[arg-type]
        source_url=f"https://fixture.invalid/{source}",
        file_name="format-fixture.bin",
        retrieved_at=retrieved_at,
        data=raw,
        record_count=count,
        source_version=version,
        source_date=source_date,
        dropped_reasons=dropped,
    )
    directory = root / source / digest
    directory.mkdir(parents=True)
    (directory / "raw.bin").write_bytes(raw)
    (directory / "manifest.json").write_text(manifest_to_json(manifest), encoding="utf-8")
    return directory


def test_loads_hand_built_snapshot_and_checks_its_hash(tmp_path: Path) -> None:
    raw = _fixture("cisa_kev")
    _snapshot(tmp_path, "cisa_kev", raw, datetime(2026, 10, 22, tzinfo=UTC))

    loaded = load_latest(tmp_path, "cisa_kev")

    assert loaded.manifest.sha256 == sha256_hex(raw)
    assert isinstance(loaded.parsed, ParsedKev)
    assert len(loaded.parsed.entries) == loaded.manifest.record_count


def test_refuses_modified_raw_bytes(tmp_path: Path) -> None:
    raw = _fixture("cisa_kev")
    directory = _snapshot(tmp_path, "cisa_kev", raw, datetime(2026, 10, 22, tzinfo=UTC))
    (directory / "raw.bin").write_bytes(raw + b"modified")

    with pytest.raises(PublicDatasetLoadError):
        load_latest(tmp_path, "cisa_kev")


def test_refuses_missing_manifest_and_file_root(tmp_path: Path) -> None:
    directory = _snapshot(
        tmp_path,
        "epss",
        _fixture("epss"),
        datetime(2026, 10, 22, tzinfo=UTC),
    )
    (directory / "manifest.json").unlink()
    with pytest.raises(PublicDatasetLoadError):
        list_snapshots(tmp_path, "epss")

    file_root = tmp_path / "root-file"
    file_root.write_text("x", encoding="utf-8")
    with pytest.raises(PublicDatasetLoadError):
        list_snapshots(file_root, "cisa_kev")


def test_refuses_symlinked_root_when_supported(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    linked = tmp_path / "linked"
    try:
        linked.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are unavailable in this environment")
    with pytest.raises(PublicDatasetLoadError):
        list_snapshots(linked, "cisa_kev")


def test_lists_newest_manifest_first_and_does_not_create_missing_root(tmp_path: Path) -> None:
    old = datetime(2026, 10, 20, tzinfo=UTC)
    new = old + timedelta(days=1)
    first = json.loads(_fixture("cisa_kev"))
    second = dict(first, catalogVersion="0000.00.01")
    one = _snapshot(tmp_path, "cisa_kev", json.dumps(first).encode(), old)
    two = _snapshot(tmp_path, "cisa_kev", json.dumps(second).encode(), new)

    manifests = list_snapshots(tmp_path, "cisa_kev")
    assert [item.sha256 for item in manifests] == [two.name, one.name]

    missing = tmp_path / "not-created"
    assert list_snapshots(missing, "cisa_kev") == ()
    assert not missing.exists()


def test_refuses_manifest_count_mismatch(tmp_path: Path) -> None:
    raw = _fixture("epss")
    directory = _snapshot(tmp_path, "epss", raw, datetime(2026, 10, 22, tzinfo=UTC))
    doc = json.loads((directory / "manifest.json").read_text("utf-8"))
    doc["record_count"] += 1
    (directory / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")

    with pytest.raises(PublicDatasetLoadError):
        load_latest(tmp_path, "epss")


def test_applies_parser_size_limit_before_reading_snapshot(tmp_path: Path) -> None:
    _snapshot(tmp_path, "cisa_kev", _fixture("cisa_kev"), datetime(2026, 10, 22, tzinfo=UTC))
    with pytest.raises(PublicDatasetLoadError):
        load_latest(tmp_path, "cisa_kev", limits=ParseLimits(max_bytes=5))
