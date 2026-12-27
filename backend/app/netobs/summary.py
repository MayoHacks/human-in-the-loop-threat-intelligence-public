"""Read-only summaries of existing local network-observation imports (ADR-0030 D5)."""

import ipaddress
import json
import re
from collections import Counter
from pathlib import Path
from typing import TypedDict

from pydantic import ValidationError

from app.netobs.errors import NetobsError
from app.netobs.importer import get_observations_root
from app.netobs.mode import require_data_mode
from app.netobs.records import Asset, ImportManifest, Link, ServiceObservation

_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_MAX_MANIFEST_BYTES = 1024 * 1024


class ObservationSummaryError(NetobsError):
    """A fixed-text error while reading an existing local import."""

    code = "invalid_observation_import"

    def __init__(self, message: str = "The selected import is missing or unreadable.") -> None:
        super().__init__(message)


class ImportListEntry(TypedDict):
    source_sha256: str
    host_count: int
    service_count: int
    link_count: int
    imported_at: str


class ServiceNameCount(TypedDict):
    service_name: str
    count: int


class SubnetHostCount(TypedDict):
    subnet: str
    host_count: int


class ObservationSummary(TypedDict):
    source_sha256: str
    totals: dict[str, int]
    service_observations_by_state: dict[str, int]
    top_service_names: list[ServiceNameCount]
    hosts_by_subnet: list[SubnetHostCount]


def _manifest_path(directory: Path) -> Path:
    path = directory / "manifest.json"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_MANIFEST_BYTES:
        raise ObservationSummaryError
    return path


def _load_manifest(directory: Path, source_sha256: str) -> ImportManifest:
    manifest = ImportManifest.model_validate_json(_manifest_path(directory).read_text("utf-8"))
    if manifest.source_sha256 != source_sha256:
        raise ObservationSummaryError
    return manifest


def list_imports() -> list[ImportListEntry]:
    """Return counts and import times for existing imports, without creating or changing files."""
    require_data_mode()
    root = get_observations_root(create=False)
    if not root.exists():
        return []
    if root.is_symlink() or not root.is_dir():
        raise ObservationSummaryError

    entries: list[ImportListEntry] = []
    try:
        directories = sorted(root.iterdir(), key=lambda path: path.name)
        for directory in directories:
            if _SHA256_PATTERN.fullmatch(directory.name) is None:
                continue
            if directory.is_symlink() or not directory.is_dir():
                raise ObservationSummaryError
            manifest = _load_manifest(directory, directory.name)
            entries.append(
                {
                    "source_sha256": manifest.source_sha256,
                    "host_count": manifest.host_count,
                    "service_count": manifest.service_count,
                    "link_count": manifest.link_count,
                    "imported_at": manifest.imported_at.isoformat().replace("+00:00", "Z"),
                }
            )
    except ObservationSummaryError:
        raise
    except (OSError, UnicodeError, ValidationError, ValueError) as exc:
        raise ObservationSummaryError from exc
    return entries


def _load_records(
    directory: Path,
    manifest: ImportManifest,
) -> tuple[tuple[Asset, ...], tuple[ServiceObservation, ...], tuple[Link, ...]]:
    path = directory / "records.json"
    if path.is_symlink() or not path.is_file():
        raise ObservationSummaryError
    records = json.loads(path.read_text("utf-8"))
    if not isinstance(records, dict):
        raise ObservationSummaryError
    raw_assets = records.get("assets")
    raw_services = records.get("services")
    raw_links = records.get("links")
    if (
        not isinstance(raw_assets, list)
        or not isinstance(raw_services, list)
        or not isinstance(raw_links, list)
    ):
        raise ObservationSummaryError

    assets = tuple(Asset.model_validate(item) for item in raw_assets)
    services = tuple(ServiceObservation.model_validate(item) for item in raw_services)
    links = tuple(Link.model_validate(item) for item in raw_links)
    if (len(assets), len(services), len(links)) != (
        manifest.host_count,
        manifest.service_count,
        manifest.link_count,
    ):
        raise ObservationSummaryError
    if (
        any(item.manifest_sha256 != manifest.source_sha256 for item in assets)
        or any(item.manifest_sha256 != manifest.source_sha256 for item in services)
        or any(item.manifest_sha256 != manifest.source_sha256 for item in links)
    ):
        raise ObservationSummaryError
    asset_ids = {asset.asset_id for asset in assets}
    if any(service.asset_id not in asset_ids for service in services):
        raise ObservationSummaryError
    return assets, services, links


def summarize_import(source_sha256: str) -> ObservationSummary:
    """Summarize one import without printing hostnames, individual addresses, MACs, or paths."""
    require_data_mode()
    if _SHA256_PATTERN.fullmatch(source_sha256) is None:
        raise ObservationSummaryError("The source hash is invalid.")

    root = get_observations_root(create=False)
    directory = root / source_sha256
    if directory.is_symlink() or not directory.is_dir():
        raise ObservationSummaryError
    try:
        manifest = _load_manifest(directory, source_sha256)
        assets, services, links = _load_records(directory, manifest)

        states = dict(sorted(Counter(service.state for service in services).items()))
        service_names = Counter(
            service.service_name for service in services if service.service_name is not None
        )
        top_service_names: list[ServiceNameCount] = [
            {"service_name": name, "count": count}
            for name, count in sorted(service_names.items(), key=lambda item: (-item[1], item[0]))[
                :10
            ]
        ]

        subnet_counts: Counter[str] = Counter()
        for asset in assets:
            address = ipaddress.ip_address(asset.address)
            prefix = 24 if address.version == 4 else 64
            subnet = ipaddress.ip_network(f"{address}/{prefix}", strict=False)
            subnet_counts[str(subnet)] += 1
        hosts_by_subnet: list[SubnetHostCount] = [
            {"subnet": subnet, "host_count": count}
            for subnet, count in sorted(subnet_counts.items())
        ]
    except ObservationSummaryError:
        raise
    except (
        OSError,
        UnicodeError,
        json.JSONDecodeError,
        ValidationError,
        ValueError,
        TypeError,
    ) as exc:
        raise ObservationSummaryError from exc

    return {
        "source_sha256": manifest.source_sha256,
        "totals": {
            "hosts": len(assets),
            "service_observations": len(services),
            "links": len(links),
        },
        "service_observations_by_state": states,
        "top_service_names": top_service_names,
        "hosts_by_subnet": hosts_by_subnet,
    }
