"""Durable, filesystem-backed ``ArtifactStore`` adapter (ADR-0012 Task #7).

The default runtime artifact store: bytes are written atomically beneath a
single configured root directory (``app.config.get_artifact_root()``) and
persist across process restarts, unlike ``app.adapters.memory_artifact_store
.InMemoryArtifactStore`` (test/development only, explicitly never durable).

**Path confinement.** Every path this adapter ever touches is derived only
from an internally generated ``training_run_id`` (a ``UUID``, on ``write``)
or an ``artifact_key`` string an implementation of this same Protocol
previously returned (on ``read``/``discard``) -- never a caller-supplied
filesystem path. Every resolved path is verified to fall beneath the
configured root (``Path.resolve()`` + ``is_relative_to``, which is
symlink-safe because ``resolve()`` fully dereferences every symlink/
junction in the path before the containment check runs) and every existing
path component is additionally checked for a symlink/junction *before* that
resolve happens, so an escape attempt is rejected at the first suspicious
component rather than relying on the final containment check alone.

**Atomic write.** Per Python's own documented guarantee that ``os.replace``
is atomic when source and destination share a filesystem, this adapter
always writes to a temporary file in the *same destination directory* as
the final artifact, ``fsync``s it, closes it, and only then calls
``os.replace`` -- never writes directly into the final path. A crash or
exception at any point before the final ``os.replace`` leaves, at worst, an
orphaned temporary file next to (never in place of) the final artifact;
this adapter's own cleanup removes that temp file on every caught failure.
"""

import hashlib
import os
import tempfile
from pathlib import Path, PurePosixPath, PureWindowsPath
from uuid import UUID

from app.repositories.artifact_store import ArtifactWriteResult
from app.repositories.errors import (
    ArtifactIntegrityError,
    ArtifactNotFoundError,
    ArtifactPathConfinementError,
    ArtifactTooLargeError,
)
from app.training.artifact import MAX_ARTIFACT_SIZE_BYTES

_ARTIFACT_FILE_NAME = "model.json"


class FilesystemArtifactStore:
    """Durable ``ArtifactStore`` -- one JSON file per model, beneath a
    single configured root, one subdirectory per ``training_run_id``.

    ``root`` must already exist and be a real directory (see
    ``app.config.get_artifact_root``, which validates this at application
    startup) -- this adapter never creates the root itself, only the
    per-training-run subdirectory beneath it.
    """

    def __init__(self, root: Path) -> None:
        resolved_root = root.resolve()
        if not resolved_root.is_dir():
            raise ArtifactPathConfinementError(
                f"artifact root {resolved_root} does not exist or is not a directory"
            )
        self._root = resolved_root

    def _resolve_confined(self, relative: str, *, must_exist: bool) -> Path:
        """Resolves ``relative`` beneath ``self._root``, rejecting an
        absolute path, a parent-traversal segment, or any symlink/junction
        along the way, before ever calling ``Path.resolve()``.

        Raises ``ArtifactPathConfinementError`` for any confinement
        violation, or if the fully resolved path is not beneath the
        resolved root.
        """
        candidate = PurePosixPath(relative)
        is_absolute = (
            not relative
            or candidate.is_absolute()
            or PureWindowsPath(relative).is_absolute()
            or relative.startswith(("\\", "/"))
            or ":" in PureWindowsPath(relative).drive
        )
        if is_absolute or relative != candidate.as_posix():
            raise ArtifactPathConfinementError(
                f"artifact_key {relative!r} is not a bare relative path"
            )
        if ".." in candidate.parts:
            raise ArtifactPathConfinementError(
                f"artifact_key {relative!r} contains a parent-traversal segment"
            )

        walked = self._root
        for part in candidate.parts:
            walked = walked / part
            if walked.exists() and walked.is_symlink():
                raise ArtifactPathConfinementError(
                    f"path component {walked} is a symlink or junction; refusing to follow it"
                )

        resolved = walked.resolve()
        if not resolved.is_relative_to(self._root):
            raise ArtifactPathConfinementError(
                f"resolved artifact path {resolved} escapes the configured artifact root"
            )
        if must_exist:
            if not resolved.exists():
                raise ArtifactNotFoundError(f"no artifact stored for artifact_key={relative!r}")
            if not resolved.is_file():
                raise ArtifactIntegrityError(
                    f"resolved artifact path {resolved} is not a regular file"
                )
        return resolved

    async def write(self, training_run_id: UUID, payload: bytes) -> ArtifactWriteResult:
        relative_key = f"{training_run_id}/{_ARTIFACT_FILE_NAME}"
        target_dir = self._root / str(training_run_id)
        if target_dir.exists() and target_dir.is_symlink():
            raise ArtifactPathConfinementError(
                f"training-run artifact directory {target_dir} is a symlink or junction"
            )
        resolved_target_dir = target_dir.resolve()
        if not resolved_target_dir.is_relative_to(self._root):
            raise ArtifactPathConfinementError(
                f"resolved artifact directory {resolved_target_dir} escapes the artifact root"
            )
        resolved_target_dir.mkdir(parents=True, exist_ok=True)

        final_path = resolved_target_dir / _ARTIFACT_FILE_NAME
        if final_path.exists():
            raise ArtifactIntegrityError(
                f"an artifact already exists for training_run_id={training_run_id}; "
                "refusing to overwrite an existing artifact"
            )

        expected_checksum = hashlib.sha256(payload).hexdigest()

        tmp_path: Path | None = None
        try:
            fd, tmp_name = tempfile.mkstemp(
                dir=resolved_target_dir, prefix=".model.tmp-", suffix=".json"
            )
            tmp_path = Path(tmp_name)
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, final_path)
            tmp_path = None
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

        readback = final_path.read_bytes()
        actual_checksum = hashlib.sha256(readback).hexdigest()
        if actual_checksum != expected_checksum or readback != payload:
            raise ArtifactIntegrityError(
                f"artifact write verification failed for training_run_id={training_run_id}: "
                "readback bytes/checksum did not match what was written"
            )

        return ArtifactWriteResult(
            artifact_key=relative_key, checksum=actual_checksum, size_bytes=len(readback)
        )

    async def read(self, artifact_key: str) -> bytes:
        resolved = self._resolve_confined(artifact_key, must_exist=True)
        size = resolved.stat().st_size
        if size > MAX_ARTIFACT_SIZE_BYTES:
            raise ArtifactTooLargeError(
                f"artifact at artifact_key={artifact_key!r} is {size} bytes, exceeding the "
                f"approved maximum of {MAX_ARTIFACT_SIZE_BYTES} bytes; refusing to read it"
            )
        return resolved.read_bytes()

    async def discard(self, artifact_key: str) -> None:
        try:
            resolved = self._resolve_confined(artifact_key, must_exist=False)
        except ArtifactPathConfinementError:
            # A confinement violation on discard is still refused -- never
            # silently "succeed" on a path outside the root -- but a
            # discard call must remain safe to attempt defensively, so this
            # is the one place a confinement error is deliberately not
            # re-raised: there is nothing this store is willing to delete
            # outside its own root, registered or not.
            return
        if resolved.exists() and resolved.is_file() and not resolved.is_symlink():
            resolved.unlink(missing_ok=True)


def build_filesystem_artifact_store(root: Path) -> FilesystemArtifactStore:
    """Constructs a ``FilesystemArtifactStore`` rooted at ``root``.

    ``root`` must already exist as a real directory -- see
    ``app.config.get_artifact_root``, which validates this before this
    function is ever called from the application/CLI wiring layer.
    """
    return FilesystemArtifactStore(root)
