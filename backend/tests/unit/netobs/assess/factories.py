"""Synthetic builders for the 18D tests: documentation ranges and ``.example`` names only."""

from datetime import UTC, datetime

from app.netobs.records import Asset, ImportedObservations, ImportManifest, ServiceObservation

HASH_A = "a" * 64
HASH_B = "b" * 64


def svc(
    address: str,
    protocol: str,
    port: int,
    *,
    state: str = "open",
    name: str | None = None,
    product: str | None = None,
    version: str | None = None,
    cpes: tuple[str, ...] = (),
    sha: str = HASH_A,
) -> tuple[str, ServiceObservation]:
    asset_id = f"asset:{address}"
    return address, ServiceObservation(
        observation_id=f"obs:{address}:{protocol}:{port}",
        manifest_sha256=sha,
        asset_id=asset_id,
        protocol=protocol,  # type: ignore[arg-type]
        port=port,
        state=state,
        service_name=name,
        product=product,
        version=version,
        cpes=cpes,
    )


def imported(
    addresses: list[str],
    services: list[tuple[str, ServiceObservation]] | None = None,
    *,
    sha: str = HASH_A,
) -> ImportedObservations:
    assets = tuple(
        Asset(
            asset_id=f"asset:{address}",
            manifest_sha256=sha,
            address=address,
            address_family="ipv4",
            hostnames=(),
        )
        for address in addresses
    )
    manifest = ImportManifest(
        source_format="nmap_xml",
        source_sha256=sha,
        source_size_bytes=1,
        source_file_name="synthetic.xml",
        tool_name="nmap",
        imported_at=datetime(2026, 11, 22, tzinfo=UTC),
        attestation="synthetic",
        mac_addresses_kept=False,
        host_count=len(assets),
        service_count=len(services or []),
        link_count=0,
    )
    return ImportedObservations(
        manifest=manifest,
        assets=assets,
        services=tuple(service for _, service in (services or [])),
        links=(),
    )
