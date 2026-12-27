"""Snapshot storage tests use temporary directories outside the repository."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.publicdata.manifest import build_manifest, manifest_to_json, sha256_hex
from app.publicdata_fetch.store import FetchRefusedError, store_snapshot


def test_valid_fixture_is_stored_once_and_repeat_leaves_it_unchanged(tmp_path: Path) -> None:
    raw = b"invented fixture bytes"
    digest = sha256_hex(raw)
    manifest = build_manifest(
        source="cisa_kev",
        source_url="https://www.cisa.gov/example",
        file_name="format-fixture.json",
        retrieved_at=datetime(2026, 10, 22, tzinfo=UTC),
        data=raw,
        record_count=0,
    )
    first = store_snapshot(
        tmp_path,
        source="cisa_kev",
        sha256=digest,
        raw=raw,
        manifest_json=manifest_to_json(manifest),
    )
    before = (first.directory / "manifest.json").read_bytes()
    second = store_snapshot(
        tmp_path,
        source="cisa_kev",
        sha256=digest,
        raw=b"different bytes must not replace it",
        manifest_json="different metadata",
    )

    assert first.already_stored is False
    assert second.already_stored is True
    assert (first.directory / "raw.bin").read_bytes() == raw
    assert (first.directory / "manifest.json").read_bytes() == before
    assert manifest.sha256 == sha256_hex((first.directory / "raw.bin").read_bytes())
    assert not any(path.name.startswith(".staging-") for path in first.directory.parent.iterdir())


def test_root_rejects_file_and_unignored_repository_path(tmp_path: Path) -> None:
    file = tmp_path / "not-a-directory"
    file.write_text("x", encoding="utf-8")
    with pytest.raises(FetchRefusedError):
        store_snapshot(
            file,
            source="cisa_kev",
            sha256="a" * 64,
            raw=b"x",
            manifest_json="{}",
        )

    repository_root = Path(__file__).resolve().parents[4]
    with pytest.raises(FetchRefusedError):
        store_snapshot(
            repository_root / "unignored-test-output",
            source="cisa_kev",
            sha256="a" * 64,
            raw=b"x",
            manifest_json="{}",
        )


def test_root_rejects_symlink_when_supported(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    linked = tmp_path / "linked"
    try:
        linked.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are unavailable in this environment")
    with pytest.raises(FetchRefusedError):
        store_snapshot(
            linked,
            source="cisa_kev",
            sha256="a" * 64,
            raw=b"x",
            manifest_json="{}",
        )
