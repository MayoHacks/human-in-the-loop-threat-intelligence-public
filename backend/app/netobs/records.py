"""Record types for imported local network observations (ADR-0030 D5).

Deliberately separate from every existing record: they are never ``is_synthetic`` and never public
dataset records. Each carries ``data_origin = "local_network_observation"`` and the SHA-256 of the
file it came from. There is no database table behind them; they are written as files to a
git-ignored local directory (see ``importer.py``).
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.validators import UtcDatetime

DataOrigin = Literal["local_network_observation"]
DATA_ORIGIN: DataOrigin = "local_network_observation"

ATTESTATION_TEXT = "I attest that this data describes a network I own or am authorized to assess."


class ImportManifest(BaseModel):
    """One import: what file, what tool, when, and the recorded attestation."""

    model_config = ConfigDict(frozen=True)

    data_origin: DataOrigin = DATA_ORIGIN
    source_format: Literal["nmap_xml", "csv_asset_list"]
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_size_bytes: int = Field(ge=0)
    source_file_name: str
    tool_name: str
    tool_version: str | None = None
    scan_started_at: UtcDatetime | None = None
    imported_at: UtcDatetime
    attestation: str
    mac_addresses_kept: bool
    host_count: int = Field(ge=0)
    service_count: int = Field(ge=0)
    link_count: int = Field(ge=0)


class Asset(BaseModel):
    """A host that was up in the observation. ``address`` is its primary IP address."""

    model_config = ConfigDict(frozen=True)

    data_origin: DataOrigin = DATA_ORIGIN
    asset_id: str
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    address: str
    address_family: Literal["ipv4", "ipv6"]
    hostnames: tuple[str, ...] = ()
    mac_address: str | None = None
    mac_vendor: str | None = None
    """The maker's name Nmap reported for ``mac_address``: present only with a kept MAC, never
    looked up by this application, and shown only as "reported by Nmap"."""


class ServiceObservation(BaseModel):
    """One port on one asset, with whatever service identification the tool recorded."""

    model_config = ConfigDict(frozen=True)

    data_origin: DataOrigin = DATA_ORIGIN
    observation_id: str
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    asset_id: str
    protocol: Literal["tcp", "udp", "sctp", "ip"]
    port: int = Field(ge=0, le=65535)
    state: str
    service_name: str | None = None
    product: str | None = None
    version: str | None = None
    extra_info: str | None = None
    identification_method: Literal["table", "probed"] | None = None
    identification_confidence: int | None = Field(default=None, ge=0, le=10)
    cpes: tuple[str, ...] = ()


class Link(BaseModel):
    """A hop-to-hop edge between two addresses, from a recorded traceroute."""

    model_config = ConfigDict(frozen=True)

    data_origin: DataOrigin = DATA_ORIGIN
    link_id: str
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    from_address: str
    to_address: str
    kind: Literal["traceroute_hop"] = "traceroute_hop"


class ImportedObservations(BaseModel):
    """Everything one import produced."""

    model_config = ConfigDict(frozen=True)

    manifest: ImportManifest
    assets: tuple[Asset, ...]
    services: tuple[ServiceObservation, ...]
    links: tuple[Link, ...]
