"""Build and serialize a snapshot manifest (ADR-0029 D5). Pure functions; nothing is written here:
fetching and storing a snapshot is the fetcher's job (16C)."""

import hashlib
from datetime import date, datetime

from app.publicdata.records import LICENSE_IDS, SnapshotManifest, SourceId


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_manifest(
    *,
    source: SourceId,
    source_url: str,
    file_name: str,
    retrieved_at: datetime,
    data: bytes,
    record_count: int,
    source_version: str | None = None,
    source_date: date | None = None,
    dropped_reasons: tuple[str, ...] = (),
) -> SnapshotManifest:
    """The manifest for the raw bytes ``data`` (hashed as given, never modified)."""
    return SnapshotManifest(
        source=source,
        source_url=source_url,
        file_name=file_name,
        retrieved_at=retrieved_at,
        sha256=sha256_hex(data),
        size_bytes=len(data),
        record_count=record_count,
        license_id=LICENSE_IDS[source],
        source_version=source_version,
        source_date=source_date,
        dropped_record_count=len(dropped_reasons),
        dropped_reasons=dropped_reasons,
    )


def manifest_to_json(manifest: SnapshotManifest) -> str:
    """Canonical JSON: sorted keys and a trailing newline, so the same manifest always serializes
    to the same text."""
    import json

    return json.dumps(manifest.model_dump(mode="json"), sort_keys=True, indent=2) + "\n"


def manifest_from_json(text: str) -> SnapshotManifest:
    return SnapshotManifest.model_validate_json(text)
