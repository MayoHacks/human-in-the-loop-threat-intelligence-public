"""Read-only access to validated local Phase 16 public-data snapshots."""

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.publicdata._common import ParseLimits
from app.publicdata.epss import ParsedEpss, parse_epss
from app.publicdata.errors import PublicDataError
from app.publicdata.kev import ParsedKev, parse_kev
from app.publicdata.manifest import manifest_from_json
from app.publicdata.nvd import ParsedNvd, parse_nvd_page
from app.publicdata.records import SnapshotManifest, SourceId

ENV_SNAPSHOT_DIR = "PUBLIC_DATA_SNAPSHOT_DIR"
DEFAULT_SNAPSHOT_ROOT = Path(__file__).resolve().parents[2] / ".local-public-data"
_HASH = re.compile(r"^[0-9a-f]{64}$")
_MAX_MANIFEST_BYTES = 1024 * 1024
_SOURCES: tuple[SourceId, ...] = ("cisa_kev", "epss", "nvd_cve")

type ParsedSnapshot = ParsedKev | ParsedEpss | ParsedNvd


class PublicDatasetLoadError(PublicDataError):
    """A fixed-text error while reading a local snapshot."""

    code = "invalid_snapshot"

    def __init__(self) -> None:
        super().__init__("The selected public data snapshot is missing or unreadable.")


@dataclass(frozen=True)
class LoadedSnapshot:
    manifest: SnapshotManifest
    parsed: ParsedSnapshot


def get_default_snapshot_root() -> Path:
    """Return the environment-selected root or the git-ignored path beside the backend code."""
    configured = os.environ.get(ENV_SNAPSHOT_DIR)
    return Path(configured) if configured else DEFAULT_SNAPSHOT_ROOT


def _root(root: Path) -> Path:
    if root.is_symlink():
        raise PublicDatasetLoadError()
    resolved = root.resolve()
    if resolved.exists() and not resolved.is_dir():
        raise PublicDatasetLoadError()
    return resolved


def _source_directory(root: Path, source: SourceId) -> Path:
    if source not in _SOURCES:
        raise PublicDatasetLoadError()
    directory = root / source
    if directory.is_symlink():
        raise PublicDatasetLoadError()
    if directory.exists() and not directory.is_dir():
        raise PublicDatasetLoadError()
    return directory


def _manifest_path(directory: Path) -> Path:
    path = directory / "manifest.json"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_MANIFEST_BYTES:
        raise PublicDatasetLoadError()
    return path


def _manifest(directory: Path, expected_source: SourceId, expected_hash: str) -> SnapshotManifest:
    try:
        path = _manifest_path(directory)
        with path.open("rb") as handle:
            raw_manifest = handle.read(_MAX_MANIFEST_BYTES + 1)
        if len(raw_manifest) > _MAX_MANIFEST_BYTES:
            raise PublicDatasetLoadError()
        manifest = manifest_from_json(raw_manifest.decode("utf-8"))
    except PublicDatasetLoadError:
        raise
    except (OSError, UnicodeError, ValueError, ValidationError, TypeError) as exc:
        raise PublicDatasetLoadError() from exc
    if manifest.source != expected_source or manifest.sha256 != expected_hash:
        raise PublicDatasetLoadError()
    return manifest


def list_snapshots(root: Path, source: SourceId) -> tuple[SnapshotManifest, ...]:
    """List manifests newest first without creating or modifying the root."""
    safe_root = _root(root)
    if not safe_root.exists():
        return ()
    source_dir = _source_directory(safe_root, source)
    if not source_dir.exists():
        return ()
    manifests: list[SnapshotManifest] = []
    try:
        for directory in sorted(source_dir.iterdir(), key=lambda item: item.name):
            if _HASH.fullmatch(directory.name) is None:
                continue
            if directory.is_symlink() or not directory.is_dir():
                raise PublicDatasetLoadError()
            manifests.append(_manifest(directory, source, directory.name))
    except PublicDatasetLoadError:
        raise
    except (OSError, ValueError, TypeError) as exc:
        raise PublicDatasetLoadError() from exc
    return tuple(sorted(manifests, key=lambda item: (item.retrieved_at, item.sha256), reverse=True))


def load_snapshot(
    root: Path,
    source: SourceId,
    manifest: SnapshotManifest,
    *,
    limits: ParseLimits | None = None,
) -> LoadedSnapshot:
    """Load one manifest-selected snapshot after checking its raw-file hash and parser metadata."""
    active_limits = limits or ParseLimits()
    safe_root = _root(root)
    if manifest.source != source or _HASH.fullmatch(manifest.sha256) is None:
        raise PublicDatasetLoadError()
    directory = _source_directory(safe_root, source) / manifest.sha256
    if directory.is_symlink() or not directory.is_dir():
        raise PublicDatasetLoadError()
    disk_manifest = _manifest(directory, source, manifest.sha256)
    if disk_manifest != manifest:
        raise PublicDatasetLoadError()
    manifest = disk_manifest
    raw_path = directory / "raw.bin"
    if raw_path.is_symlink() or not raw_path.is_file():
        raise PublicDatasetLoadError()
    try:
        if raw_path.stat().st_size > active_limits.max_bytes:
            raise PublicDatasetLoadError()
        with raw_path.open("rb") as handle:
            raw = handle.read(active_limits.max_bytes + 1)
    except PublicDatasetLoadError:
        raise
    except OSError as exc:
        raise PublicDatasetLoadError() from exc
    if len(raw) > active_limits.max_bytes or len(raw) != manifest.size_bytes:
        raise PublicDatasetLoadError()
    actual_hash = hashlib.sha256(raw).hexdigest()
    if actual_hash != manifest.sha256:
        raise PublicDatasetLoadError()
    try:
        if source == "cisa_kev":
            parsed_kev = parse_kev(raw, snapshot_sha256=actual_hash, limits=active_limits)
            parsed: ParsedSnapshot = parsed_kev
            record_count, dropped_count = len(parsed_kev.entries), 0
        elif source == "epss":
            parsed_epss = parse_epss(raw, snapshot_sha256=actual_hash, limits=active_limits)
            parsed = parsed_epss
            record_count, dropped_count = len(parsed_epss.scores), 0
        else:
            parsed_nvd = parse_nvd_page(raw, snapshot_sha256=actual_hash, limits=active_limits)
            parsed = parsed_nvd
            record_count, dropped_count = len(parsed_nvd.records), len(parsed_nvd.dropped_reasons)
    except (PublicDataError, ValidationError, ValueError, TypeError) as exc:
        raise PublicDatasetLoadError() from exc
    if (record_count, dropped_count) != (manifest.record_count, manifest.dropped_record_count):
        raise PublicDatasetLoadError()
    return LoadedSnapshot(manifest=manifest, parsed=parsed)


def load_latest(
    root: Path, source: SourceId, *, limits: ParseLimits | None = None
) -> LoadedSnapshot:
    """Load the newest snapshot for ``source``; never creates a root or makes a request."""
    manifests = list_snapshots(root, source)
    if not manifests:
        raise PublicDatasetLoadError()
    return load_snapshot(root, source, manifests[0], limits=limits)
