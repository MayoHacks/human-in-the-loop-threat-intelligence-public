"""Build and read the passive, local Phase 19A vulnerability index (ADR-0032 D11).

The index is derived only from validated public-data snapshots. NVD match entries are appended to
bounded JSON-lines shards as one snapshot page is processed at a time. Readers validate a shard
before using it and fall back to the ordinary snapshot loader when any requested part is stale or
invalid. No file in this module contains executable serialization.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import sqlite3
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, ValidationError

from app.netobs.assess.cpe import parse_cpe
from app.netobs.assess.matching import (
    CpeIndex,
    IndexedMatch,
    NameKey,
    build_index,
    kev_name_index,
    normalize_name,
)
from app.publicdata.loader import (
    PublicDatasetLoadError,
    get_default_snapshot_root,
    list_snapshots,
    load_snapshot,
)
from app.publicdata.nvd import ParsedNvd
from app.publicdata.records import EpssScore, KevEntry, NvdCveRecord, SnapshotManifest

INDEX_DIRECTORY = "index"
FORMAT_VERSION = 1
NVD_SHARD_COUNT = 256
EPSS_SHARD_COUNT = 32
MAX_SHARD_BYTES = 64 * 1024 * 1024
MAX_AUXILIARY_BYTES = 64 * 1024 * 1024
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_ROW_BYTES = 1024 * 1024
HASH_CHUNK_BYTES = 64 * 1024
_SHA256 = r"^[0-9a-f]{64}$"
_CVE_ID = r"^CVE-[0-9]{4}-[0-9]{4,19}$"
type AuxFileName = Literal["kev-entries.jsonl", "kev-names.jsonl"]


class PrebuiltIndexError(Exception):
    """A fixed-text failure while building the local derived index."""

    def __init__(self) -> None:
        super().__init__("The vulnerability index could not be built from the selected snapshots.")


class IndexUnreadableAfterBuildError(PrebuiltIndexError):
    """The index was built, but this account cannot read it back: a folder-permission problem."""

    def __init__(self) -> None:
        Exception.__init__(
            self,
            "The index was built, but this account cannot read it back (a folder-permission "
            "problem). See docs/local-network-data.md, section 'If the vulnerability index "
            "cannot be read'.",
        )


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class _MatchRow(_StrictModel):
    cve_id: StrictStr = Field(pattern=_CVE_ID)
    source: Literal["configuration", "affected"]
    kind: Literal["exact", "range", "all"]
    part: StrictStr | None
    exact_version: StrictStr | None
    start_including: StrictStr | None
    start_excluding: StrictStr | None
    end_including: StrictStr | None
    end_excluding: StrictStr | None
    platform_unverified: StrictBool

    @classmethod
    def from_match(cls, match: IndexedMatch) -> _MatchRow:
        return cls(
            cve_id=match.cve_id,
            source=match.source,
            kind=match.kind,
            part=match.part,
            exact_version=match.exact_version,
            start_including=match.start_including,
            start_excluding=match.start_excluding,
            end_including=match.end_including,
            end_excluding=match.end_excluding,
            platform_unverified=match.platform_unverified,
        )

    def to_match(self) -> IndexedMatch:
        return IndexedMatch(
            cve_id=self.cve_id,
            source=self.source,
            kind=self.kind,
            part=self.part,
            exact_version=self.exact_version,
            start_including=self.start_including,
            start_excluding=self.start_excluding,
            end_including=self.end_including,
            end_excluding=self.end_excluding,
            platform_unverified=self.platform_unverified,
        )


class _NvdRow(_StrictModel):
    # No upper bound on names: the upstream record models set none, and a real NVD "product" can be
    # hundreds of characters (a vendor listing many device models as one). The per-row size cap
    # (MAX_ROW_BYTES) still bounds a row.
    vendor: StrictStr = Field(min_length=1)
    product: StrictStr = Field(min_length=1)
    match: _MatchRow


class _KevEntry(KevEntry):
    """Strict cached form of the KEV fields already validated by the snapshot loader."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class _EpssScore(EpssScore):
    """Strict cached form of the EPSS fields already validated by the snapshot loader."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class _KevNameRow(_StrictModel):
    vendor: StrictStr = Field(min_length=1)
    product: StrictStr = Field(min_length=1)
    cve_ids: tuple[StrictStr, ...]


class _ShardMeta(_StrictModel):
    shard: StrictInt = Field(ge=0, lt=NVD_SHARD_COUNT)
    sha256: StrictStr = Field(pattern=_SHA256)
    size_bytes: StrictInt = Field(ge=0, le=MAX_SHARD_BYTES)
    row_count: StrictInt = Field(ge=0)


class _AuxFileMeta(_StrictModel):
    name: AuxFileName
    sha256: StrictStr = Field(pattern=_SHA256)
    size_bytes: StrictInt = Field(ge=0, le=MAX_AUXILIARY_BYTES)
    row_count: StrictInt = Field(ge=0)


class _NvdPart(_StrictModel):
    key: StrictStr = Field(pattern=_SHA256)
    snapshot_hashes: tuple[StrictStr, ...]
    matching_sha256: StrictStr = Field(pattern=_SHA256)
    cpe_sha256: StrictStr = Field(pattern=_SHA256)
    records_seen: StrictInt = Field(ge=0)
    records_skipped_rejected: StrictInt = Field(ge=0)
    records_without_usable_data: StrictInt = Field(ge=0)
    shards: tuple[_ShardMeta, ...]

    def valid_shard_table(self) -> bool:
        return len(self.shards) == NVD_SHARD_COUNT and tuple(
            item.shard for item in self.shards
        ) == tuple(range(NVD_SHARD_COUNT))


class _KevPart(_StrictModel):
    snapshot_sha256: StrictStr = Field(pattern=_SHA256)
    entries: _AuxFileMeta
    names: _AuxFileMeta


class _EpssPart(_StrictModel):
    snapshot_sha256: StrictStr = Field(pattern=_SHA256)
    score_count: StrictInt = Field(ge=0)
    shards: tuple[_ShardMeta, ...]

    def valid_shard_table(self) -> bool:
        return len(self.shards) == EPSS_SHARD_COUNT and tuple(
            item.shard for item in self.shards
        ) == tuple(range(EPSS_SHARD_COUNT))


class _IndexManifest(_StrictModel):
    format_version: Literal[1]
    nvd: _NvdPart | None
    kev: _KevPart | None
    epss: _EpssPart | None


@dataclass(frozen=True, slots=True)
class PrebuiltData:
    """Validated current parts available for one assessment; ``None`` means use today's path."""

    nvd_index: CpeIndex | None = None
    kev: tuple[KevEntry, ...] | None = None
    kev_names: Mapping[NameKey, Sequence[str]] | None = None
    epss: tuple[EpssScore, ...] | None = None


@dataclass(frozen=True, slots=True)
class BuildSummary:
    nvd_records_seen: int
    nvd_records_skipped_rejected: int
    nvd_records_without_usable_data: int
    kev_entries: int
    epss_scores: int
    index_bytes: int
    elapsed_seconds: float
    nvd_reused: bool
    kev_reused: bool
    epss_reused: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "nvd_records_seen": self.nvd_records_seen,
            "nvd_records_skipped_rejected": self.nvd_records_skipped_rejected,
            "nvd_records_without_usable_data": self.nvd_records_without_usable_data,
            "kev_entries": self.kev_entries,
            "epss_scores": self.epss_scores,
            "index_bytes": self.index_bytes,
            "elapsed_seconds": round(self.elapsed_seconds, 6),
            "nvd_reused": self.nvd_reused,
            "kev_reused": self.kev_reused,
            "epss_reused": self.epss_reused,
        }


def default_snapshot_root() -> Path:
    """The existing loader's local public-data root, exposed for the build command."""
    return get_default_snapshot_root()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _source_digests() -> tuple[str, str]:
    directory = Path(__file__).resolve().parent
    return (
        _sha256((directory / "matching.py").read_bytes()),
        _sha256((directory / "cpe.py").read_bytes()),
    )


def _nvd_key(snapshot_hashes: Sequence[str], matching_sha256: str, cpe_sha256: str) -> str:
    canonical = json.dumps(
        {
            "format_version": FORMAT_VERSION,
            "snapshot_hashes": list(snapshot_hashes),
            "matching_sha256": matching_sha256,
            "cpe_sha256": cpe_sha256,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return _sha256(canonical)


def nvd_shard_for_name(vendor: str, product: str) -> int:
    """Stable shard assignment based on the normalized pair, never process-randomized hash()."""
    normalized = f"{normalize_name(vendor)}\0{normalize_name(product)}".encode()
    return hashlib.sha256(normalized).digest()[0]


def epss_shard_for_cve(cve_id: str) -> int:
    return hashlib.sha256(cve_id.encode()).digest()[0] % EPSS_SHARD_COUNT


def _manifest_path(index_dir: Path) -> Path:
    return index_dir / "manifest.json"


def _read_manifest(index_dir: Path) -> _IndexManifest | None:
    try:
        if index_dir.is_symlink() or not index_dir.is_dir():
            return None
        path = _manifest_path(index_dir)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_MANIFEST_BYTES:
            return None
        with path.open("rb") as handle:
            raw = handle.read(MAX_MANIFEST_BYTES + 1)
        if len(raw) > MAX_MANIFEST_BYTES:
            return None
        return _IndexManifest.model_validate_json(raw, strict=True)
    except (OSError, ValueError, TypeError, ValidationError):
        return None


def _file_meta(path: Path, *, name: AuxFileName, row_count: int, limit: int) -> _AuxFileMeta:
    size = path.stat().st_size
    if size > limit:
        raise PrebuiltIndexError()
    digest = _hash_path(path, expected_size=size, limit=limit)
    if digest is None:
        raise PrebuiltIndexError()
    return _AuxFileMeta(name=name, sha256=digest, size_bytes=size, row_count=row_count)


def _hash_path(path: Path, *, expected_size: int, limit: int) -> str | None:
    if path.is_symlink() or not path.is_file():
        return None
    try:
        if path.stat().st_size != expected_size or expected_size > limit:
            return None
        if expected_size == 0:
            return _sha256(b"")
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            total = 0
            while chunk := handle.read(HASH_CHUNK_BYTES):
                total += len(chunk)
                if total > limit:
                    return None
                digest.update(chunk)
        return digest.hexdigest() if total == expected_size else None
    except OSError:
        return None


def _verify_file(path: Path, meta: _AuxFileMeta, expected_name: str) -> bool:
    return meta.name == expected_name and meta.sha256 == _hash_path(
        path, expected_size=meta.size_bytes, limit=MAX_AUXILIARY_BYTES
    )


def _shard_name(prefix: str, shard: int) -> str:
    return f"{prefix}-{shard:03d}.jsonl"


def _shard_path(index_dir: Path, prefix: str, shard: int) -> Path:
    return index_dir / _shard_name(prefix, shard)


def _meta_for_shard(path: Path, shard: int, row_count: int) -> _ShardMeta:
    size = path.stat().st_size
    if size > MAX_SHARD_BYTES:
        raise PrebuiltIndexError()
    digest = _hash_path(path, expected_size=size, limit=MAX_SHARD_BYTES)
    if digest is None:
        raise PrebuiltIndexError()
    return _ShardMeta(shard=shard, sha256=digest, size_bytes=size, row_count=row_count)


def _shard_meta(part: _NvdPart | _EpssPart, shard: int) -> _ShardMeta | None:
    if not part.valid_shard_table():
        return None
    meta = part.shards[shard]
    return meta if meta.shard == shard else None


def _precheck_shards(index_dir: Path, prefix: str, shards: Sequence[_ShardMeta]) -> bool:
    if len(shards) != NVD_SHARD_COUNT:
        return False
    for expected, meta in enumerate(shards):
        path = _shard_path(index_dir, prefix, expected)
        try:
            if (
                meta.shard != expected
                or path.is_symlink()
                or not path.is_file()
                or path.stat().st_size != meta.size_bytes
                or meta.size_bytes > MAX_SHARD_BYTES
            ):
                return False
        except OSError:
            return False
    return True


def _all_shards_intact(index_dir: Path, prefix: str, shards: Sequence[_ShardMeta]) -> bool:
    if not _precheck_shards(index_dir, prefix, shards):
        return False
    return all(
        _hash_path(
            _shard_path(index_dir, prefix, meta.shard),
            expected_size=meta.size_bytes,
            limit=MAX_SHARD_BYTES,
        )
        == meta.sha256
        for meta in shards
    )


def _row_json(row: BaseModel) -> bytes:
    return (
        json.dumps(
            row.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        + b"\n"
    )


def _read_jsonl(
    path: Path,
    *,
    expected_hash: str,
    expected_size: int,
    expected_rows: int,
    limit: int,
    parser: Callable[[bytes], BaseModel],
) -> list[BaseModel] | None:
    if path.is_symlink() or not path.is_file():
        return None
    try:
        if path.stat().st_size != expected_size or expected_size > limit:
            return None
        if expected_rows == 0 and expected_size == 0:
            return [] if expected_hash == _sha256(b"") else None
        digest = hashlib.sha256()
        rows: list[BaseModel] = []
        total = 0
        with path.open("rb") as handle:
            while line := handle.readline(MAX_ROW_BYTES + 1):
                total += len(line)
                if len(line) > MAX_ROW_BYTES or total > limit:
                    return None
                digest.update(line)
                if not line.endswith(b"\n"):
                    return None
                rows.append(parser(line))
                if len(rows) > expected_rows:
                    return None
        if total != expected_size or len(rows) != expected_rows:
            return None
        if digest.hexdigest() != expected_hash:
            return None
        return rows
    except (OSError, ValueError, TypeError, ValidationError, RecursionError):
        return None


def _iter_validated_jsonl(
    path: Path,
    *,
    expected_hash: str,
    expected_size: int,
    expected_rows: int,
    limit: int,
    parser: Callable[[bytes], BaseModel],
) -> Iterable[BaseModel] | None:
    """Validate a shard with a bounded hash pass, then stream rows on a second pass."""
    if path.is_symlink() or not path.is_file():
        return None
    try:
        if path.stat().st_size != expected_size or expected_size > limit:
            return None
        if expected_rows == 0 and expected_size == 0:
            return iter(()) if expected_hash == _sha256(b"") else None
        digest = hashlib.sha256()
        total = row_count = 0
        with path.open("rb") as handle:
            while chunk := handle.read(HASH_CHUNK_BYTES):
                total += len(chunk)
                if total > limit:
                    return None
                digest.update(chunk)
        if total != expected_size or digest.hexdigest() != expected_hash:
            return None

        def rows() -> Iterable[BaseModel]:
            nonlocal row_count
            if path.is_symlink() or not path.is_file():
                raise ValueError("invalid shard path")
            with path.open("rb") as handle:
                while line := handle.readline(MAX_ROW_BYTES + 1):
                    if len(line) > MAX_ROW_BYTES or not line.endswith(b"\n"):
                        raise ValueError("invalid shard row")
                    row_count += 1
                    if row_count > expected_rows:
                        raise ValueError("too many shard rows")
                    yield parser(line)
                if row_count != expected_rows:
                    raise ValueError("wrong shard row count")

        return rows()
    except (OSError, ValueError, TypeError, ValidationError, RecursionError):
        return None


def _manifest_data(index_dir: Path) -> _IndexManifest | None:
    return _read_manifest(index_dir)


def index_is_unreadable(root: Path) -> bool:
    """True when an index folder exists but this account is denied access to it (a permission
    problem), so an assessment silently used the slower full path. An absent index, or one that is
    merely not current, is not "unreadable". It tries to read a byte rather than only look at the
    file's metadata: a file can show its size and still deny its contents."""
    try:
        with (_safe_index_dir(root) / "manifest.json").open("rb") as handle:
            handle.read(1)
    except PermissionError:
        return True
    except (OSError, PrebuiltIndexError):
        return False
    return False


def _safe_index_dir(root: Path) -> Path:
    if root.is_symlink():
        raise PrebuiltIndexError()
    return root / INDEX_DIRECTORY


def _write_manifest(index_dir: Path, manifest: _IndexManifest) -> None:
    path = index_dir / "manifest.json"
    path.write_text(
        json.dumps(manifest.model_dump(mode="json"), sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )


def _hashes(manifests: Sequence[SnapshotManifest]) -> tuple[str, ...]:
    return tuple(item.sha256 for item in manifests)


def _is_current_nvd(part: _NvdPart | None, hashes: tuple[str, ...]) -> bool:
    if part is None or part.snapshot_hashes != hashes or not part.valid_shard_table():
        return False
    matching_hash, cpe_hash = _source_digests()
    return (
        part.matching_sha256 == matching_hash
        and part.cpe_sha256 == cpe_hash
        and part.key == _nvd_key(hashes, matching_hash, cpe_hash)
    )


def _shard_prefix(kind: str, key: str) -> str:
    return f"{kind}-{key}"


def _read_nvd(
    index_dir: Path,
    part: _NvdPart,
    wanted: frozenset[NameKey],
) -> CpeIndex | None:
    if not part.valid_shard_table():
        return None
    result = CpeIndex(
        wanted=wanted,
        records_seen=part.records_seen,
        records_skipped_rejected=part.records_skipped_rejected,
        records_without_usable_data=part.records_without_usable_data,
    )
    prefix = _shard_prefix("nvd", part.key)
    by_shard: dict[int, set[NameKey]] = defaultdict(set)
    for name in wanted:
        by_shard[nvd_shard_for_name(*name)].add(name)
    for shard, names in by_shard.items():
        meta = _shard_meta(part, shard)
        if meta is None:
            return None
        rows = _iter_validated_jsonl(
            _shard_path(index_dir, prefix, shard),
            expected_hash=meta.sha256,
            expected_size=meta.size_bytes,
            expected_rows=meta.row_count,
            limit=MAX_SHARD_BYTES,
            parser=lambda line: _NvdRow.model_validate_json(line, strict=True),
        )
        if rows is None:
            return None
        try:
            for item in rows:
                if not isinstance(item, _NvdRow):
                    return None
                key = (item.vendor, item.product)
                if key in names:
                    result.entries[key].append(item.match.to_match())
        except (OSError, ValueError, TypeError, ValidationError, RecursionError):
            return None
    return result


def _read_kev(
    index_dir: Path, part: _KevPart
) -> tuple[tuple[KevEntry, ...], Mapping[NameKey, Sequence[str]]] | None:
    entries_path = index_dir / part.entries.name
    names_path = index_dir / part.names.name
    if not _verify_file(entries_path, part.entries, "kev-entries.jsonl"):
        return None
    if not _verify_file(names_path, part.names, "kev-names.jsonl"):
        return None
    entries = _read_jsonl(
        entries_path,
        expected_hash=part.entries.sha256,
        expected_size=part.entries.size_bytes,
        expected_rows=part.entries.row_count,
        limit=MAX_AUXILIARY_BYTES,
        parser=lambda line: _KevEntry.model_validate_json(line, strict=True),
    )
    names = _read_jsonl(
        names_path,
        expected_hash=part.names.sha256,
        expected_size=part.names.size_bytes,
        expected_rows=part.names.row_count,
        limit=MAX_AUXILIARY_BYTES,
        parser=lambda line: _KevNameRow.model_validate_json(line, strict=True),
    )
    if entries is None or names is None:
        return None
    by_name: dict[NameKey, tuple[str, ...]] = {}
    for row in names:
        assert isinstance(row, _KevNameRow)
        key = (row.vendor, row.product)
        if key in by_name:
            return None
        by_name[key] = row.cve_ids
    return tuple(item for item in entries if isinstance(item, KevEntry)), by_name


def _read_epss(index_dir: Path, part: _EpssPart) -> tuple[EpssScore, ...] | None:
    if not part.valid_shard_table():
        return None
    prefix = _shard_prefix("epss", part.snapshot_sha256)
    output: list[EpssScore] = []
    for shard, meta in enumerate(part.shards):
        if meta.shard != shard:
            return None
        rows = _read_jsonl(
            _shard_path(index_dir, prefix, shard),
            expected_hash=meta.sha256,
            expected_size=meta.size_bytes,
            expected_rows=meta.row_count,
            limit=MAX_SHARD_BYTES,
            parser=lambda line: _EpssScore.model_validate_json(line, strict=True),
        )
        if rows is None:
            return None
        output.extend(item for item in rows if isinstance(item, EpssScore))
    return tuple(output)


def load_prebuilt_data(
    root: Path,
    *,
    nvd_manifests: Sequence[SnapshotManifest],
    kev_manifests: Sequence[SnapshotManifest],
    epss_manifests: Sequence[SnapshotManifest],
    wanted: frozenset[NameKey],
) -> PrebuiltData:
    """Load only current, integrity-checked parts; an invalid part returns ``None`` for fallback."""
    index_dir = _safe_index_dir(root)
    manifest = _manifest_data(index_dir)
    if manifest is None:
        return PrebuiltData()

    nvd: CpeIndex | None = None
    nvd_hashes = _hashes(nvd_manifests)
    if nvd_hashes and _is_current_nvd(manifest.nvd, nvd_hashes):
        assert manifest.nvd is not None
        nvd = _read_nvd(index_dir, manifest.nvd, wanted)

    kev: tuple[KevEntry, ...] | None = None
    kev_names: Mapping[NameKey, Sequence[str]] | None = None
    if kev_manifests and manifest.kev is not None:
        kev_part = manifest.kev
        if kev_part.snapshot_sha256 == kev_manifests[0].sha256:
            loaded = _read_kev(index_dir, kev_part)
            if loaded is not None:
                kev, kev_names = loaded

    epss: tuple[EpssScore, ...] | None = None
    if epss_manifests and manifest.epss is not None:
        epss_part = manifest.epss
        if epss_part.snapshot_sha256 == epss_manifests[0].sha256:
            epss = _read_epss(index_dir, epss_part)
    return PrebuiltData(nvd_index=nvd, kev=kev, kev_names=kev_names, epss=epss)


def _part_file_names(manifest: _IndexManifest | None, part: str) -> set[str]:
    if manifest is None:
        return set()
    if part == "nvd" and manifest.nvd is not None:
        prefix = _shard_prefix("nvd", manifest.nvd.key)
        return {_shard_name(prefix, item.shard) for item in manifest.nvd.shards}
    if part == "kev" and manifest.kev is not None:
        return {manifest.kev.entries.name, manifest.kev.names.name}
    if part == "epss" and manifest.epss is not None:
        prefix = _shard_prefix("epss", manifest.epss.snapshot_sha256)
        return {_shard_name(prefix, item.shard) for item in manifest.epss.shards}
    return set()


def _copy_reusable_part(source: Path, target: Path, names: set[str]) -> None:
    for name in names:
        src = source / name
        if src.is_symlink() or not src.is_file():
            raise PrebuiltIndexError()
        shutil.copyfile(src, target / name)


def _write_jsonl_row(handle, row: BaseModel, *, current_size: int) -> int:  # type: ignore[no-untyped-def]
    data = _row_json(row)
    if len(data) > MAX_ROW_BYTES or current_size + len(data) > MAX_SHARD_BYTES:
        raise PrebuiltIndexError()
    handle.write(data)
    return current_size + len(data)


def _record_name_keys(record: NvdCveRecord) -> frozenset[NameKey]:
    """Find a superset of one record's names; ``build_index`` applies all matching rules."""
    names: set[NameKey] = set()
    for configuration in record.configurations:
        for node in configuration.nodes:
            for entry in node.matches:
                cpe = parse_cpe(entry.criteria)
                if cpe is not None and cpe.version != "-":
                    names.add((normalize_name(cpe.vendor), normalize_name(cpe.product)))
    for affected_entry in record.affected:
        names.add((normalize_name(affected_entry.vendor), normalize_name(affected_entry.product)))
    return frozenset(names)


def _build_record_index(record: NvdCveRecord) -> CpeIndex:
    return build_index((record,), _record_name_keys(record))


def _load_records(
    root: Path, manifests: Sequence[SnapshotManifest]
) -> Iterable[tuple[SnapshotManifest, ParsedNvd]]:
    for item in manifests:
        loaded = load_snapshot(root, "nvd_cve", item)
        assert isinstance(loaded.parsed, ParsedNvd)
        parsed = loaded.parsed
        yield item, parsed
        del loaded, parsed


def _build_nvd(
    root: Path,
    stage: Path,
    manifests: Sequence[SnapshotManifest],
    matching_sha256: str,
    cpe_sha256: str,
) -> _NvdPart:
    hashes = _hashes(manifests)
    key = _nvd_key(hashes, matching_sha256, cpe_sha256)
    prefix = _shard_prefix("nvd", key)
    row_counts = [0] * NVD_SHARD_COUNT
    sizes = [0] * NVD_SHARD_COUNT
    seen_path = stage / "seen.sqlite3"
    database = sqlite3.connect(seen_path)
    try:
        database.execute("PRAGMA journal_mode=OFF")
        database.execute("PRAGMA synchronous=OFF")
        database.execute("PRAGMA cache_size=-1024")
        database.execute("PRAGMA temp_store=FILE")
        database.execute("CREATE TABLE seen (cve_id TEXT PRIMARY KEY)")
        with ExitStack() as stack:
            handles: dict[int, BinaryIO] = {}
            records_seen = rejected = without_data = 0
            for _manifest, parsed in _load_records(root, manifests):
                for record in parsed.records:
                    cursor = database.execute(
                        "INSERT OR IGNORE INTO seen (cve_id) VALUES (?)", (record.cve_id,)
                    )
                    if cursor.rowcount == 0:
                        continue
                    index = _build_record_index(record)
                    records_seen += index.records_seen
                    rejected += index.records_skipped_rejected
                    without_data += index.records_without_usable_data
                    for (vendor, product), matches in index.entries.items():
                        shard = nvd_shard_for_name(vendor, product)
                        handle = handles.get(shard)
                        if handle is None:
                            handle = stack.enter_context(
                                _shard_path(stage, prefix, shard).open("wb")
                            )
                            handles[shard] = handle
                        for match in matches:
                            row = _NvdRow(
                                vendor=vendor, product=product, match=_MatchRow.from_match(match)
                            )
                            sizes[shard] = _write_jsonl_row(handle, row, current_size=sizes[shard])
                            row_counts[shard] += 1
                if parsed.records:
                    del record
                del parsed
        for shard in range(NVD_SHARD_COUNT):
            _shard_path(stage, prefix, shard).touch(exist_ok=True)
    finally:
        database.close()
        seen_path.unlink(missing_ok=True)
    shards = tuple(
        _meta_for_shard(_shard_path(stage, prefix, shard), shard, row_counts[shard])
        for shard in range(NVD_SHARD_COUNT)
    )
    return _NvdPart(
        key=key,
        snapshot_hashes=hashes,
        matching_sha256=matching_sha256,
        cpe_sha256=cpe_sha256,
        records_seen=records_seen,
        records_skipped_rejected=rejected,
        records_without_usable_data=without_data,
        shards=shards,
    )


def _build_kev(root: Path, stage: Path, manifests: Sequence[SnapshotManifest]) -> _KevPart | None:
    if not manifests:
        return None
    loaded = load_snapshot(root, "cisa_kev", manifests[0])
    entries = loaded.parsed.entries  # type: ignore[union-attr]
    names = kev_name_index(entries)
    entries_path = stage / "kev-entries.jsonl"
    names_path = stage / "kev-names.jsonl"
    entry_count = name_count = 0
    entry_size = name_size = 0
    with entries_path.open("wb") as handle:
        for entry in entries:
            entry_size = _write_jsonl_row(
                handle, _KevEntry.model_validate(entry.model_dump()), current_size=entry_size
            )
            entry_count += 1
    with names_path.open("wb") as handle:
        for (vendor, product), ids in sorted(names.items()):
            name_size = _write_jsonl_row(
                handle,
                _KevNameRow(vendor=vendor, product=product, cve_ids=ids),
                current_size=name_size,
            )
            name_count += 1
    return _KevPart(
        snapshot_sha256=manifests[0].sha256,
        entries=_file_meta(
            entries_path, name="kev-entries.jsonl", row_count=entry_count, limit=MAX_AUXILIARY_BYTES
        ),
        names=_file_meta(
            names_path, name="kev-names.jsonl", row_count=name_count, limit=MAX_AUXILIARY_BYTES
        ),
    )


def _build_epss(root: Path, stage: Path, manifests: Sequence[SnapshotManifest]) -> _EpssPart | None:
    if not manifests:
        return None
    loaded = load_snapshot(root, "epss", manifests[0])
    scores = loaded.parsed.scores  # type: ignore[union-attr]
    prefix = _shard_prefix("epss", manifests[0].sha256)
    row_counts = [0] * EPSS_SHARD_COUNT
    sizes = [0] * EPSS_SHARD_COUNT
    with ExitStack() as stack:
        handles: dict[int, BinaryIO] = {}
        for score in scores:
            shard = epss_shard_for_cve(score.cve_id)
            handle = handles.get(shard)
            if handle is None:
                handle = stack.enter_context(_shard_path(stage, prefix, shard).open("wb"))
                handles[shard] = handle
            sizes[shard] = _write_jsonl_row(
                handle, _EpssScore.model_validate(score.model_dump()), current_size=sizes[shard]
            )
            row_counts[shard] += 1
    for shard in range(EPSS_SHARD_COUNT):
        _shard_path(stage, prefix, shard).touch(exist_ok=True)
    shards = tuple(
        _meta_for_shard(_shard_path(stage, prefix, shard), shard, row_counts[shard])
        for shard in range(EPSS_SHARD_COUNT)
    )
    return _EpssPart(
        snapshot_sha256=manifests[0].sha256,
        score_count=len(scores),
        shards=shards,
    )


def _directory_size(path: Path) -> int:
    total = 0
    for item in path.iterdir():
        if item.is_file() and not item.is_symlink():
            total += item.stat().st_size
    return total


def build_vulnerability_index(root: Path | None = None) -> BuildSummary:
    """Build/reuse index parts atomically from the newest locally saved public snapshots."""
    started = time.perf_counter()
    snapshot_root = root if root is not None else default_snapshot_root()
    if snapshot_root.is_symlink():
        raise PrebuiltIndexError()
    snapshot_root.mkdir(parents=True, exist_ok=True)
    index_dir = _safe_index_dir(snapshot_root)
    old = _read_manifest(index_dir)
    kev_manifests = list_snapshots(snapshot_root, "cisa_kev")
    epss_manifests = list_snapshots(snapshot_root, "epss")
    nvd_manifests = list_snapshots(snapshot_root, "nvd_cve")
    matching_hash, cpe_hash = _source_digests()
    nvd_hashes = _hashes(nvd_manifests)
    nvd_current = bool(
        _is_current_nvd(old.nvd if old else None, nvd_hashes)
        and old is not None
        and old.nvd is not None
        and _all_shards_intact(
            index_dir,
            _shard_prefix("nvd", old.nvd.key),
            old.nvd.shards,
        )
    )
    kev_current = bool(
        old
        and old.kev
        and kev_manifests
        and old.kev.snapshot_sha256 == kev_manifests[0].sha256
        and _read_kev(index_dir, old.kev) is not None
    )
    epss_current = bool(
        old
        and old.epss
        and epss_manifests
        and old.epss.snapshot_sha256 == epss_manifests[0].sha256
        and _read_epss(index_dir, old.epss) is not None
    )
    index_dir.parent.mkdir(parents=True, exist_ok=True)
    # Not tempfile.mkdtemp: on Windows it gives the folder a private permission list that, for an
    # administrator-group account in a normal window, left the finished index unreadable by its own
    # owner, so every assessment silently fell back to the slow path. A plain mkdir inherits the
    # parent folder's permissions, like every other local data folder.
    stage = index_dir.parent / f".index-stage-{secrets.token_hex(8)}"
    stage.mkdir()
    backup = index_dir.with_name(index_dir.name + ".previous")
    try:
        reusable: set[str] = set()
        if nvd_current:
            reusable.update(_part_file_names(old, "nvd"))
        if kev_current:
            reusable.update(_part_file_names(old, "kev"))
        if epss_current:
            reusable.update(_part_file_names(old, "epss"))
        _copy_reusable_part(index_dir, stage, reusable)
        nvd_part = old.nvd if nvd_current and old is not None else None
        kev_part = old.kev if kev_current and old is not None else None
        epss_part = old.epss if epss_current and old is not None else None

        if nvd_manifests and nvd_part is None:
            nvd_part = _build_nvd(snapshot_root, stage, nvd_manifests, matching_hash, cpe_hash)
        if not nvd_manifests:
            nvd_part = None
        if kev_manifests and kev_part is None:
            kev_part = _build_kev(snapshot_root, stage, kev_manifests)
        if not kev_manifests:
            kev_part = None
        if epss_manifests and epss_part is None:
            epss_part = _build_epss(snapshot_root, stage, epss_manifests)
        if not epss_manifests:
            epss_part = None

        new_manifest = _IndexManifest(format_version=1, nvd=nvd_part, kev=kev_part, epss=epss_part)
        _write_manifest(stage, new_manifest)
        if backup.exists():
            if backup.is_symlink() or not backup.is_dir():
                raise PrebuiltIndexError()
            shutil.rmtree(backup)
        if index_dir.exists():
            if index_dir.is_symlink() or not index_dir.is_dir():
                raise PrebuiltIndexError()
            index_dir.rename(backup)
        try:
            stage.rename(index_dir)
        except OSError:
            if backup.exists() and not index_dir.exists():
                backup.rename(index_dir)
            raise
        if backup.exists():
            shutil.rmtree(backup)
    except (
        OSError,
        ValueError,
        TypeError,
        ValidationError,
        PrebuiltIndexError,
        PublicDatasetLoadError,
        sqlite3.Error,
    ) as exc:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
        if backup.exists() and not index_dir.exists():
            backup.rename(index_dir)
        raise PrebuiltIndexError() from exc
    if _manifest_data(index_dir) is None:
        raise IndexUnreadableAfterBuildError()
    total_bytes = _directory_size(index_dir)
    return BuildSummary(
        nvd_records_seen=nvd_part.records_seen if nvd_part else 0,
        nvd_records_skipped_rejected=nvd_part.records_skipped_rejected if nvd_part else 0,
        nvd_records_without_usable_data=nvd_part.records_without_usable_data if nvd_part else 0,
        kev_entries=kev_part.entries.row_count if kev_part else 0,
        epss_scores=epss_part.score_count if epss_part else 0,
        index_bytes=total_bytes,
        elapsed_seconds=time.perf_counter() - started,
        nvd_reused=nvd_current,
        kev_reused=kev_current,
        epss_reused=epss_current,
    )
