"""Atomic local storage for immutable public data snapshots (ADR-0029 D5)."""

import json
import os
import secrets
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.publicdata.records import SourceId


class FetchError(Exception):
    """A fixed-text fetch, parse, or storage error."""

    code = "fetch_error"


class FetchRefusedError(FetchError):
    """A fixed-text safety or rate refusal."""

    code = "fetch_refused"

    def __init__(self, message: str = "The fetch was refused by a safety or rate limit.") -> None:
        super().__init__(message)


ENV_SNAPSHOT_DIR = "PUBLIC_DATA_SNAPSHOT_DIR"
_DEFAULT_ROOT = Path(__file__).resolve().parents[2] / ".local-public-data"
_REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class StoreResult:
    directory: Path
    already_stored: bool


def check_snapshot_root(root: Path) -> Path:
    """Reject unsafe roots, following the output-directory policy of netobs.importer."""
    resolved = root.resolve()
    if root.is_symlink() or (resolved.exists() and not resolved.is_dir()):
        raise FetchRefusedError(
            "The snapshot directory must be a real directory, not a symlink or file."
        )
    inside_repo = resolved == _REPO_ROOT or _REPO_ROOT in resolved.parents
    inside_default = resolved == _DEFAULT_ROOT or _DEFAULT_ROOT in resolved.parents
    if inside_repo and not inside_default:
        raise FetchRefusedError(
            "A snapshot directory inside the repository must be the git-ignored default."
        )
    return resolved


def get_snapshot_root(*, create: bool = True) -> Path:
    configured = os.environ.get(ENV_SNAPSHOT_DIR)
    root = check_snapshot_root(Path(configured) if configured else _DEFAULT_ROOT)
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return root


def store_snapshot(
    root: Path,
    *,
    source: SourceId,
    sha256: str,
    raw: bytes,
    manifest_json: str,
) -> StoreResult:
    safe_root = check_snapshot_root(root)
    safe_root.mkdir(parents=True, exist_ok=True)
    source_dir = safe_root / source
    if source_dir.is_symlink():
        raise FetchRefusedError("The snapshot directory contains an unsafe path.")
    source_dir.mkdir(exist_ok=True)
    target = source_dir / sha256
    if target.is_symlink():
        raise FetchRefusedError("The snapshot directory contains an unsafe path.")
    if target.exists():
        if not target.is_dir():
            raise FetchRefusedError("The snapshot directory contains an unsafe path.")
        return StoreResult(target, True)

    # Not tempfile.mkdtemp, which on Windows gives the folder a private permission list that can
    # leave the finished snapshot folder unreadable by its own owner; a plain mkdir inherits the
    # parent's permissions.
    staging = source_dir / f".staging-{sha256}-{secrets.token_hex(8)}"
    staging.mkdir()
    try:
        (staging / "raw.bin").write_bytes(raw)
        (staging / "manifest.json").write_text(manifest_json, encoding="utf-8")
        try:
            staging.rename(target)
        except FileExistsError:
            shutil.rmtree(staging, ignore_errors=True)
            return StoreResult(target, True)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return StoreResult(target, False)


def read_last_update_run(root: Path) -> datetime | None:
    """Read the metadata-only NVD update gate, refusing malformed or linked files."""
    directory = root / "nvd_cve"
    path = directory / "last_update_run.json"
    if not path.exists() and not path.is_symlink():
        return None
    if (
        directory.is_symlink()
        or path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > 4096
    ):
        raise FetchRefusedError("The NVD update state is unreadable.")
    try:
        raw = json.loads(path.read_text("utf-8"))
        value = raw["started_at"]
        if not isinstance(value, str):
            raise ValueError
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError
        return parsed.astimezone(UTC)
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise FetchRefusedError("The NVD update state is unreadable.") from exc


def record_update_run_start(root: Path, started_at: datetime) -> None:
    safe_root = check_snapshot_root(root)
    safe_root.mkdir(parents=True, exist_ok=True)
    directory = safe_root / "nvd_cve"
    if directory.is_symlink():
        raise FetchRefusedError("The NVD update state is unreadable.")
    directory.mkdir(exist_ok=True)
    path = directory / "last_update_run.json"
    if path.is_symlink():
        raise FetchRefusedError("The NVD update state is unreadable.")
    payload = (
        json.dumps(
            {"started_at": started_at.astimezone(UTC).isoformat().replace("+00:00", "Z")},
            sort_keys=True,
            indent=2,
        )
        + "\n"
    )
    fd, temporary_name = tempfile.mkstemp(prefix=".last-update-", dir=directory)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
