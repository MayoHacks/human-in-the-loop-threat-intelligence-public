"""Imports one Nmap XML file into local records (ADR-0030 D4, D5).

Gates, in order: the mode must be ``passive``; the attestation must be given; the input must be a
regular, non-symlink file within the size cap. The result is written as hashed files in a
git-ignored local directory (``NETWORK_OBSERVATIONS_DIR``, default ``backend/.local-network-data``)
under the SHA-256 of the source file, so importing the same file again reproduces the same hash and
the same record identifiers, and an existing import is left untouched. Nothing is sent anywhere.
"""

import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from app.clock import Clock
from app.netobs.csv_assets import parse_asset_csv
from app.netobs.errors import (
    AttestationRequiredError,
    InvalidObservationFileError,
    MacSettingConflictError,
    UnsafeInputError,
    UnsafeOutputDirectoryError,
)
from app.netobs.mode import require_data_mode
from app.netobs.nmap_xml import ParseLimits, parse_nmap_xml
from app.netobs.records import (
    ATTESTATION_TEXT,
    Asset,
    ImportedObservations,
    ImportManifest,
    Link,
    ServiceObservation,
)

ENV_OUTPUT_DIR = "NETWORK_OBSERVATIONS_DIR"
_DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[2] / ".local-network-data"
"""``backend/.local-network-data``, computed from this file, never from the working directory. It is
git-ignored; nothing in it is ever committed."""


@dataclass(frozen=True)
class ImportResult:
    manifest: ImportManifest
    output_dir: Path
    already_imported: bool
    mac_values_dropped: int = 0
    """CSV ``mac`` cells that were not MAC addresses and were left out (0 for Nmap XML)."""


_REPO_ROOT = Path(__file__).resolve().parents[3]


def _check_output_root(root: Path) -> Path:
    """Refuses a symlink or a file, and any directory inside this repository other than the
    git-ignored default: records in another in-repository path would not be ignored and could be
    committed by accident. A path outside the repository is the owner's own choice."""
    resolved = root.resolve()
    if root.is_symlink() or (resolved.exists() and not resolved.is_dir()):
        raise UnsafeOutputDirectoryError(
            "The observations directory must be a real directory, not a symlink or a file."
        )
    inside_repo = resolved == _REPO_ROOT or _REPO_ROOT in resolved.parents
    inside_default = resolved == _DEFAULT_OUTPUT_DIR or _DEFAULT_OUTPUT_DIR in resolved.parents
    if inside_repo and not inside_default:
        raise UnsafeOutputDirectoryError(
            "An observations directory inside the repository must be the git-ignored default; "
            "choose a path outside the repository."
        )
    return resolved


def get_observations_root(*, create: bool = True) -> Path:
    """Returns the validated observations directory, optionally without creating it."""
    raw = os.environ.get(ENV_OUTPUT_DIR)
    resolved = _check_output_root(Path(raw) if raw else _DEFAULT_OUTPUT_DIR)
    if create:
        resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _read_source(path: Path, max_bytes: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise InvalidObservationFileError("The input must be a regular file.")
    if path.stat().st_size > max_bytes:
        raise UnsafeInputError("The file is larger than the allowed size.")
    with path.open("rb") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise UnsafeInputError("The file is larger than the allowed size.")
    return data


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, indent=2)


def _write_import(
    path: Path,
    *,
    data: bytes,
    source_sha256: str,
    source_format: Literal["nmap_xml", "csv_asset_list"],
    tool_name: str,
    tool_version: str | None,
    scan_started_at: datetime | None,
    assets: tuple[Asset, ...],
    services: tuple[ServiceObservation, ...],
    links: tuple[Link, ...],
    clock: Clock,
    output_root: Path | None,
    keep_mac: bool,
    mac_values_dropped: int = 0,
) -> ImportResult:
    root = _check_output_root(output_root) if output_root is not None else get_observations_root()
    root.mkdir(parents=True, exist_ok=True)
    target = root / source_sha256
    if target.is_dir():
        existing = ImportManifest.model_validate_json((target / "manifest.json").read_text("utf-8"))
        if existing.mac_addresses_kept != keep_mac:
            # Importing is idempotent by the file's hash, so a repeat with the other MAC setting
            # would otherwise report "already present" and silently leave the MACs as they were
            # (or, for --drop-mac, silently keep them). Say so and change nothing.
            raise MacSettingConflictError
        return ImportResult(manifest=existing, output_dir=target, already_imported=True)

    manifest = ImportManifest(
        source_format=source_format,
        source_sha256=source_sha256,
        source_size_bytes=len(data),
        source_file_name=path.name,
        tool_name=tool_name,
        tool_version=tool_version,
        scan_started_at=scan_started_at,
        imported_at=clock.now(),
        attestation=ATTESTATION_TEXT,
        mac_addresses_kept=keep_mac,
        host_count=len(assets),
        service_count=len(services),
        link_count=len(links),
    )
    observations = ImportedObservations(
        manifest=manifest,
        assets=assets,
        services=services,
        links=links,
    )

    staging = root / f".staging-{source_sha256}"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()
    try:
        (staging / "manifest.json").write_text(
            _json(manifest.model_dump(mode="json")) + "\n", encoding="utf-8"
        )
        records = observations.model_dump(mode="json")
        records.pop("manifest")
        (staging / "records.json").write_text(_json(records) + "\n", encoding="utf-8")
        staging.rename(target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return ImportResult(
        manifest=manifest,
        output_dir=target,
        already_imported=False,
        mac_values_dropped=mac_values_dropped,
    )


def import_nmap_file(
    path: Path,
    *,
    attested: bool,
    clock: Clock,
    output_root: Path | None = None,
    keep_mac: bool = True,
    limits: ParseLimits | None = None,
) -> ImportResult:
    """Imports ``path``; raises a ``NetobsError`` subclass on any refusal. MAC addresses are kept
    locally by default (ADR-0030, 2026-11-26); ``keep_mac=False`` drops them."""
    require_data_mode()
    if not attested:
        raise AttestationRequiredError
    active = limits or ParseLimits()
    data = _read_source(path, active.max_file_bytes)
    sha = hashlib.sha256(data).hexdigest()
    parsed = parse_nmap_xml(data, source_sha256=sha, keep_mac=keep_mac, limits=active)

    return _write_import(
        path,
        data=data,
        source_sha256=sha,
        source_format="nmap_xml",
        tool_name="nmap",
        tool_version=parsed.tool_version,
        scan_started_at=parsed.scan_started_at,
        assets=parsed.assets,
        services=parsed.services,
        links=parsed.links,
        clock=clock,
        output_root=output_root,
        keep_mac=keep_mac,
    )


def import_asset_list_file(
    path: Path,
    *,
    attested: bool,
    clock: Clock,
    output_root: Path | None = None,
    keep_mac: bool = True,
    limits: ParseLimits | None = None,
) -> ImportResult:
    """Imports one CSV asset list after the same mode and ownership gates as Nmap XML."""
    require_data_mode()
    if not attested:
        raise AttestationRequiredError
    active = limits or ParseLimits()
    data = _read_source(path, active.max_file_bytes)
    sha = hashlib.sha256(data).hexdigest()
    parsed = parse_asset_csv(data, source_sha256=sha, keep_mac=keep_mac, limits=active)

    return _write_import(
        path,
        data=data,
        source_sha256=sha,
        source_format="csv_asset_list",
        tool_name="csv",
        tool_version=None,
        scan_started_at=None,
        assets=parsed.assets,
        services=parsed.services,
        links=(),
        clock=clock,
        output_root=output_root,
        keep_mac=keep_mac,
        mac_values_dropped=parsed.mac_values_dropped,
    )
