"""Shared, standard-library helpers for the three parsers."""

import gzip
import io
import json
import zlib
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from app.publicdata.errors import (
    InvalidSnapshotError,
    SnapshotTooLargeError,
    TooManyRecordsError,
)


@dataclass(frozen=True)
class ParseLimits:
    """Bounds on one snapshot. The defaults are generous for each source's real size and exist to
    stop a corrupt or hostile file from exhausting memory."""

    max_bytes: int = 64 * 1024 * 1024
    max_records: int = 1_000_000


def check_size(data: bytes, limits: ParseLimits) -> None:
    if len(data) > limits.max_bytes:
        raise SnapshotTooLargeError()


def check_count(count: int, limits: ParseLimits) -> None:
    if count > limits.max_records:
        raise TooManyRecordsError()


def maybe_gunzip(data: bytes, limits: ParseLimits) -> bytes:
    """Return the decompressed bytes if ``data`` is gzip, else ``data``. The decompressed size is
    capped, so a small file that expands enormously is refused."""
    if data[:2] != b"\x1f\x8b":
        return data
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as handle:
            out = handle.read(limits.max_bytes + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise InvalidSnapshotError("gzip", "corrupt_gzip") from exc
    if len(out) > limits.max_bytes:
        raise SnapshotTooLargeError()
    return out


def load_json(data: bytes, source: str, limits: ParseLimits) -> Any:
    check_size(data, limits)
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise InvalidSnapshotError(source, "not_json") from exc


def req_str(obj: dict[str, Any], key: str, source: str, *, allow_empty: bool = False) -> str:
    value = obj.get(key)
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise InvalidSnapshotError(source, f"bad_{key}")
    return value


def opt_str(obj: dict[str, Any], key: str, source: str) -> str | None:
    value = obj.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidSnapshotError(source, f"bad_{key}")
    return value or None


def parse_iso_date(value: str, source: str, reason: str) -> date:
    """A calendar date, or the date part of an ISO date-time."""
    try:
        return date.fromisoformat(value[:10])
    except ValueError as exc:
        raise InvalidSnapshotError(source, reason) from exc


def parse_utc(value: str, source: str, reason: str) -> datetime:
    """An ISO date-time. A value with no offset is read as UTC (NVD publishes UTC without one)."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise InvalidSnapshotError(source, reason) from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)
