"""Pure parser for a CSV asset list (ADR-0030 D2, D5).

The parser accepts bytes and returns only local observation records. It performs no file access,
network access, or process execution; callers enforce the import gates before invoking it.
"""

import csv
import io
import ipaddress
import re
from dataclasses import dataclass, field
from uuid import UUID, uuid5

from app.netobs.errors import InvalidObservationFileError, UnsafeInputError
from app.netobs.mac import normalize_mac
from app.netobs.nmap_xml import MAX_TEXT_CHARS, ParseLimits
from app.netobs.records import Asset, ServiceObservation

_ID_NAMESPACE = UUID("6f2a1d0e-9b6c-4f43-8d5e-2a7a1c0b18e4")
_PORT_PATTERN = re.compile(r"^[0-9]+$")
_PROTOCOLS = frozenset({"tcp", "udp", "sctp", "ip"})
_COLUMNS = frozenset(
    {
        "address",
        "hostname",
        "mac",
        "protocol",
        "port",
        "state",
        "service_name",
        "product",
        "version",
        "cpe",
    }
)
_SERVICE_COLUMNS = ("state", "service_name", "product", "version", "cpe")


@dataclass(frozen=True)
class ParsedAssets:
    """The hosts and optional service observations parsed from one asset-list file."""

    assets: tuple[Asset, ...]
    services: tuple[ServiceObservation, ...]
    mac_values_dropped: int = 0
    """``mac`` cells that were not MAC addresses and were left out (row and file are kept)."""


@dataclass
class _AssetParts:
    family: str
    hostnames: set[str] = field(default_factory=set)
    mac_address: str | None = None


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned[:MAX_TEXT_CHARS] or None


def _identifier(source_sha256: str, kind: str, *parts: str) -> str:
    return str(uuid5(_ID_NAMESPACE, ":".join([source_sha256, kind, *parts])))


def _invalid(row_number: int, column: str) -> InvalidObservationFileError:
    return InvalidObservationFileError(f"Row {row_number}: invalid column '{column}'.")


def _validate_header(header: list[str]) -> tuple[str, ...]:
    if not header:
        raise InvalidObservationFileError("The CSV file is missing its header row.")
    columns = tuple(name.strip() for name in header)
    if "address" not in columns:
        raise InvalidObservationFileError("Row 1: missing column 'address'.")
    seen: set[str] = set()
    for column in columns:
        if not column:
            raise InvalidObservationFileError("Row 1: invalid column '<blank>'.")
        if column not in _COLUMNS:
            raise InvalidObservationFileError("Row 1: unknown column '<unknown>'.")
        if column in seen:
            raise InvalidObservationFileError(f"Row 1: duplicate column '{column}'.")
        seen.add(column)
    return columns


def parse_asset_csv(
    data: bytes,
    *,
    source_sha256: str,
    keep_mac: bool = True,
    limits: ParseLimits | None = None,
) -> ParsedAssets:
    """Parse one UTF-8 CSV asset list into deterministic local observation records.

    The entire file is rejected on the first malformed row. Error text contains only a row number
    and a known column label; input values are never included.
    """
    active = limits or ParseLimits()
    if len(data) > active.max_file_bytes:
        raise UnsafeInputError("The file is larger than the allowed size.")
    if not data:
        raise InvalidObservationFileError("The CSV file is empty.")
    if b"\x00" in data:
        raise UnsafeInputError("The file contains a NUL byte.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UnsafeInputError("The file is not valid UTF-8.") from exc

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = next(reader)
    except StopIteration as exc:
        raise InvalidObservationFileError("The CSV file is missing its header row.") from exc
    except csv.Error as exc:
        raise InvalidObservationFileError("Row 1: malformed CSV structure.") from exc
    columns = _validate_header(header)

    assets_by_address: dict[str, _AssetParts] = {}
    services_by_key: dict[tuple[str, str, int], ServiceObservation] = {}
    mac_values_dropped = 0
    row_number = 1
    row_count = 0
    while True:
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            raise InvalidObservationFileError(
                f"Row {max(row_number + 1, reader.line_num)}: malformed CSV structure."
            ) from exc
        row_number += 1
        if not row:
            continue
        row_count += 1
        if row_count > active.max_elements:
            raise UnsafeInputError("The file has more rows than allowed.")
        if len(row) > len(columns):
            raise _invalid(row_number, "<extra>")
        if len(row) < len(columns):
            raise _invalid(row_number, columns[len(row)])
        values = dict(zip(columns, row, strict=True))

        raw_address = values["address"].strip()
        if not raw_address:
            raise _invalid(row_number, "address")
        try:
            parsed_address = ipaddress.ip_address(raw_address)
        except ValueError as exc:
            raise _invalid(row_number, "address") from exc
        address = str(parsed_address)
        family = "ipv6" if parsed_address.version == 6 else "ipv4"

        hostname = _clean(values.get("hostname"))
        mac_address: str | None = None
        raw_mac = values.get("mac", "").strip()
        if keep_mac and raw_mac:
            # A cell that is not a MAC is left out and counted: it must not reject a file that was
            # accepted before MACs were kept by default. Windows prints the hyphen form; it is kept
            # in the colon form.
            mac_address = normalize_mac(raw_mac)
            if mac_address is None:
                mac_values_dropped += 1

        raw_protocol = values.get("protocol", "").strip()
        protocol = raw_protocol or None
        if protocol is not None and protocol not in _PROTOCOLS:
            raise _invalid(row_number, "protocol")

        raw_port = values.get("port", "").strip()
        port: int | None = None
        if raw_port:
            if _PORT_PATTERN.fullmatch(raw_port) is None:
                raise _invalid(row_number, "port")
            port = int(raw_port)
            if port > 65535:
                raise _invalid(row_number, "port")

        if protocol is None and port is None:
            for column in _SERVICE_COLUMNS:
                if values.get(column, "").strip():
                    raise _invalid(row_number, column)
        elif protocol is None:
            raise _invalid(row_number, "protocol")
        elif port is None:
            raise _invalid(row_number, "port")

        parts = assets_by_address.setdefault(address, _AssetParts(family=family))
        if hostname is not None:
            parts.hostnames.add(hostname)
        if parts.mac_address is None and mac_address is not None:
            parts.mac_address = mac_address

        if protocol is None or port is None:
            continue

        raw_cpe = _clean(values.get("cpe"))
        if raw_cpe is not None and not raw_cpe.lower().startswith("cpe:"):
            raise _invalid(row_number, "cpe")
        key = (address, protocol, port)
        if key in services_by_key:
            continue

        services_by_key[key] = ServiceObservation(
            observation_id=_identifier(source_sha256, "service", address, protocol, str(port)),
            manifest_sha256=source_sha256,
            asset_id=_identifier(source_sha256, "asset", address),
            protocol=protocol,  # type: ignore[arg-type]  # narrowed by _PROTOCOLS above
            port=port,
            state=(_clean(values.get("state")) or "open")[:64],
            service_name=_clean(values.get("service_name")),
            product=_clean(values.get("product")),
            version=_clean(values.get("version")),
            cpes=(raw_cpe,) if raw_cpe is not None else (),
        )

    assets = tuple(
        sorted(
            (
                Asset(
                    asset_id=_identifier(source_sha256, "asset", address),
                    manifest_sha256=source_sha256,
                    address=address,
                    address_family=parts.family,  # type: ignore[arg-type]
                    hostnames=tuple(sorted(parts.hostnames)),
                    mac_address=parts.mac_address,
                )
                for address, parts in assets_by_address.items()
            ),
            key=lambda asset: asset.asset_id,
        )
    )
    services = tuple(sorted(services_by_key.values(), key=lambda service: service.observation_id))
    return ParsedAssets(
        assets=assets, services=services, mac_values_dropped=mac_values_dropped
    )
