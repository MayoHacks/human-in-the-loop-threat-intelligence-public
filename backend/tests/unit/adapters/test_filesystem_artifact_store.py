"""Unit and security tests for ``FilesystemArtifactStore`` (ADR-0012 Task #7).

Every test uses ``tmp_path`` (pytest's own isolated per-test temp
directory) as the artifact root -- never a shared or real path.
"""

import hashlib
import os
from pathlib import Path
from uuid import uuid4

import pytest

from app.adapters.filesystem_artifact_store import (
    FilesystemArtifactStore,
    build_filesystem_artifact_store,
)
from app.repositories.errors import (
    ArtifactIntegrityError,
    ArtifactNotFoundError,
    ArtifactPathConfinementError,
    ArtifactTooLargeError,
)
from app.training.artifact import MAX_ARTIFACT_SIZE_BYTES


def _store(tmp_path: Path) -> FilesystemArtifactStore:
    return build_filesystem_artifact_store(tmp_path)


async def test_write_then_read_round_trips_exact_bytes(tmp_path: Path) -> None:
    store = _store(tmp_path)
    payload = b'{"a":1}'
    result = await store.write(uuid4(), payload)

    assert result.checksum == hashlib.sha256(payload).hexdigest()
    assert result.size_bytes == len(payload)

    read_back = await store.read(result.artifact_key)
    assert read_back == payload


async def test_artifact_key_is_relative_and_beneath_root(tmp_path: Path) -> None:
    store = _store(tmp_path)
    training_run_id = uuid4()
    result = await store.write(training_run_id, b"{}")

    assert not Path(result.artifact_key).is_absolute()
    assert result.artifact_key == f"{training_run_id}/model.json"
    on_disk = tmp_path / result.artifact_key
    assert on_disk.resolve().is_relative_to(tmp_path.resolve())


async def test_identical_bytes_produce_identical_checksums(tmp_path: Path) -> None:
    store = _store(tmp_path)
    payload = b'{"stable":true}'
    first = await store.write(uuid4(), payload)
    second = await store.write(uuid4(), payload)
    assert first.checksum == second.checksum


async def test_write_refuses_to_overwrite_an_existing_artifact(tmp_path: Path) -> None:
    store = _store(tmp_path)
    training_run_id = uuid4()
    await store.write(training_run_id, b"{}")

    # This store never reuses a caller-supplied training_run_id in real
    # code, but must still refuse to silently clobber an existing file if
    # a caller (or a bug) ever does.
    with pytest.raises(ArtifactIntegrityError):
        await store.write(training_run_id, b'{"other":1}')


async def test_discard_removes_the_written_artifact(tmp_path: Path) -> None:
    store = _store(tmp_path)
    result = await store.write(uuid4(), b"{}")
    await store.discard(result.artifact_key)

    with pytest.raises(ArtifactNotFoundError):
        await store.read(result.artifact_key)


async def test_discard_is_idempotent_for_missing_artifact(tmp_path: Path) -> None:
    store = _store(tmp_path)
    await store.discard(f"{uuid4()}/model.json")
    await store.discard(f"{uuid4()}/model.json")


async def test_read_unregistered_artifact_key_raises_not_found(tmp_path: Path) -> None:
    store = _store(tmp_path)
    with pytest.raises(ArtifactNotFoundError):
        await store.read(f"{uuid4()}/model.json")


async def test_read_rejects_absolute_path(tmp_path: Path) -> None:
    store = _store(tmp_path)
    absolute = str((tmp_path / "model.json").resolve())
    with pytest.raises(ArtifactPathConfinementError):
        await store.read(absolute)


async def test_read_rejects_parent_traversal(tmp_path: Path) -> None:
    store = _store(tmp_path)
    with pytest.raises(ArtifactPathConfinementError):
        await store.read("../outside/model.json")
    with pytest.raises(ArtifactPathConfinementError):
        await store.read(f"{uuid4()}/../../outside/model.json")


async def test_discard_never_deletes_outside_the_root(tmp_path: Path) -> None:
    store = _store(tmp_path)
    outside_file = tmp_path.parent / f"unrelated-{uuid4()}.txt"
    outside_file.write_text("do not delete me")
    try:
        await store.discard(f"../{outside_file.name}")
        assert outside_file.exists()
    finally:
        outside_file.unlink(missing_ok=True)


async def test_read_rejects_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.json"
    secret.write_text('{"leaked": true}')

    link = root / "escape.json"
    try:
        link.symlink_to(secret)
    except OSError:
        pytest.skip("symlink creation not permitted in this environment")

    store = build_filesystem_artifact_store(root)
    with pytest.raises(ArtifactPathConfinementError):
        await store.read("escape.json")


async def test_read_rejects_symlinked_directory_escape(tmp_path: Path) -> None:
    root = tmp_path / "root2"
    root.mkdir()
    outside = tmp_path / "outside2"
    outside.mkdir()
    (outside / "model.json").write_text("{}")

    link_dir = root / "linked"
    try:
        link_dir.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation not permitted in this environment")

    store = build_filesystem_artifact_store(root)
    with pytest.raises(ArtifactPathConfinementError):
        await store.read("linked/model.json")


async def test_read_rejects_windows_junction_escape(tmp_path: Path) -> None:
    """``Path.is_symlink()`` does not detect an NTFS junction (verified: it
    returns ``False`` for one), so this specifically proves the
    ``Path.resolve()`` + ``is_relative_to`` containment check -- not the
    symlink check -- is what actually blocks a junction-based escape."""
    import sys

    if sys.platform != "win32":
        pytest.skip("Windows junctions are a Windows-only filesystem feature")

    import _winapi

    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "model.json").write_text('{"leaked": true}')

    link_dir = root / "linked"
    try:
        _winapi.CreateJunction(str(outside), str(link_dir))
    except OSError:
        pytest.skip("junction creation not permitted in this environment")

    assert not link_dir.is_symlink()  # documents the exact gap this test guards against

    store = build_filesystem_artifact_store(root)
    with pytest.raises(ArtifactPathConfinementError):
        await store.read("linked/model.json")


async def test_read_rejects_oversized_artifact(tmp_path: Path) -> None:
    store = _store(tmp_path)
    training_run_id = uuid4()
    target_dir = tmp_path / str(training_run_id)
    target_dir.mkdir(parents=True)
    oversized = target_dir / "model.json"
    oversized.write_bytes(b"0" * (MAX_ARTIFACT_SIZE_BYTES + 1))

    with pytest.raises(ArtifactTooLargeError):
        await store.read(f"{training_run_id}/model.json")


async def test_read_rejects_directory_at_final_path(tmp_path: Path) -> None:
    store = _store(tmp_path)
    training_run_id = uuid4()
    target_dir = tmp_path / str(training_run_id) / "model.json"
    target_dir.mkdir(parents=True)

    with pytest.raises(ArtifactIntegrityError):
        await store.read(f"{training_run_id}/model.json")


async def test_failed_write_cleans_up_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    training_run_id = uuid4()

    def _boom(*_args: object, **_kwargs: object) -> None:
        raise OSError("simulated os.replace failure")

    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(OSError):
        await store.write(training_run_id, b"{}")

    target_dir = tmp_path / str(training_run_id)
    leftovers = list(target_dir.glob("*")) if target_dir.exists() else []
    assert leftovers == [], f"temp file(s) left behind after failed write: {leftovers}"


async def test_write_is_atomic_from_the_callers_perspective(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller can never observe a partially written final artifact file:
    it either does not exist yet, or exists with its complete, correct
    content -- never a truncated/partial state."""
    store = _store(tmp_path)
    training_run_id = uuid4()
    final_path = tmp_path / str(training_run_id) / "model.json"

    real_replace = os.replace

    def _check_then_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        # At the instant just before the atomic rename, the final path
        # must not exist yet.
        assert not final_path.exists()
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _check_then_replace)
    payload = b'{"atomic":true}'
    await store.write(training_run_id, payload)
    assert final_path.read_bytes() == payload
