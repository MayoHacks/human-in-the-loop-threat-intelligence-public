"""A hardened reader for Nmap XML (``-oX``) output (ADR-0030 D2, D5).

Pure: it takes bytes and returns records. It reads no file, opens no connection, and runs no
program. The standard library parser is used (no new dependency), so every safeguard is applied
*before* parsing: a size cap, UTF-8 only, no entity or DTD declaration of any kind, and no DOCTYPE
with an internal subset (a bare ``<!DOCTYPE nmaprun>``, or none, is accepted because the format
does not need more). External entities are never resolved by this parser, and stylesheet processing
instructions are ignored. After parsing there is an element-count cap.

Element and attribute names follow ``nmap.dtd`` (``nmaprun``, ``host``, ``status``, ``address``,
``hostnames/hostname``, ``ports/port``, ``state``, ``service``, ``cpe``, ``trace/hop``).
"""

import ipaddress
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid5

from app.netobs.errors import InvalidObservationFileError, UnsafeInputError
from app.netobs.mac import normalize_mac
from app.netobs.records import Asset, Link, ServiceObservation
from app.netobs.text_filter import visible_text_or_none

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_ELEMENTS = 200_000
MAX_TEXT_CHARS = 512

_ID_NAMESPACE = UUID("6f2a1d0e-9b6c-4f43-8d5e-2a7a1c0b18e4")
"""Fixed namespace so the same file always produces the same record identifiers."""

_PROTOCOLS = frozenset({"tcp", "udp", "sctp", "ip"})


@dataclass(frozen=True)
class ParseLimits:
    max_file_bytes: int = MAX_FILE_BYTES
    max_elements: int = MAX_ELEMENTS


@dataclass(frozen=True)
class ParsedNmap:
    tool_version: str | None
    scan_started_at: datetime | None
    assets: tuple[Asset, ...]
    services: tuple[ServiceObservation, ...]
    links: tuple[Link, ...]


def _check_text_is_safe(text: str) -> None:
    upper = text.upper()
    for token in ("<!ENTITY", "<!ELEMENT", "<!ATTLIST", "<!NOTATION"):
        if token in upper:
            raise UnsafeInputError("The file declares a DTD entity or markup declaration.")
    start = upper.find("<!DOCTYPE")
    if start != -1:
        end = upper.find(">", start)
        bracket = upper.find("[", start)
        if end == -1 or (bracket != -1 and bracket < end):
            raise UnsafeInputError("The file has a DOCTYPE with an internal subset.")


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    return cleaned[:MAX_TEXT_CHARS]


def _parse_ip(raw: str | None) -> tuple[str, str] | None:
    if raw is None:
        return None
    try:
        parsed = ipaddress.ip_address(raw.strip())
    except ValueError:
        return None
    return str(parsed), "ipv6" if parsed.version == 6 else "ipv4"


def _int_or_none(raw: str | None) -> int | None:
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _identifier(sha: str, kind: str, *parts: str) -> str:
    return str(uuid5(_ID_NAMESPACE, ":".join([sha, kind, *parts])))


def parse_nmap_xml(
    data: bytes,
    *,
    source_sha256: str,
    keep_mac: bool = True,
    limits: ParseLimits | None = None,
) -> ParsedNmap:
    """Parses one Nmap XML file's bytes. Raises ``UnsafeInputError`` for a rejected structure and
    ``InvalidObservationFileError`` for a file that is not usable Nmap XML."""
    active = limits or ParseLimits()
    if len(data) > active.max_file_bytes:
        raise UnsafeInputError("The file is larger than the allowed size.")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UnsafeInputError("The file is not valid UTF-8.") from exc
    _check_text_is_safe(text)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise InvalidObservationFileError("The file is not well-formed XML.") from exc

    if sum(1 for _ in root.iter()) > active.max_elements:
        raise UnsafeInputError("The file has more elements than allowed.")
    if root.tag != "nmaprun" or root.get("scanner") != "nmap":
        raise InvalidObservationFileError("The file is not Nmap XML output.")

    started = _int_or_none(root.get("start"))
    scan_started_at = datetime.fromtimestamp(started, UTC) if started is not None else None

    assets: dict[str, Asset] = {}
    services: list[ServiceObservation] = []
    links: dict[tuple[str, str], Link] = {}

    for host in root.findall("host"):
        status = host.find("status")
        if status is None or status.get("state") != "up":
            continue
        primary: tuple[str, str] | None = None
        mac: str | None = None
        mac_vendor: str | None = None
        for address in host.findall("address"):
            kind = address.get("addrtype", "ipv4")
            if kind in ("ipv4", "ipv6") and primary is None:
                primary = _parse_ip(address.get("addr"))
            elif kind == "mac" and keep_mac:
                normalized = normalize_mac(address.get("addr"))
                if normalized is not None:
                    mac = normalized
                    mac_vendor = visible_text_or_none(
                        address.get("vendor"), max_chars=MAX_TEXT_CHARS
                    )
        if primary is None:
            continue
        address_text, family = primary
        if address_text in assets:
            continue
        hostnames = tuple(
            sorted(
                {
                    name
                    for hn in host.findall("hostnames/hostname")
                    if (name := _clean(hn.get("name")))
                }
            )
        )
        asset_id = _identifier(source_sha256, "asset", address_text)
        assets[address_text] = Asset(
            asset_id=asset_id,
            manifest_sha256=source_sha256,
            address=address_text,
            address_family="ipv6" if family == "ipv6" else "ipv4",
            hostnames=hostnames,
            mac_address=mac,
            mac_vendor=mac_vendor,
        )

        for port in host.findall("ports/port"):
            protocol = port.get("protocol")
            number = _int_or_none(port.get("portid"))
            state_el = port.find("state")
            if protocol not in _PROTOCOLS or number is None or not 0 <= number <= 65535:
                continue
            if state_el is None or not state_el.get("state"):
                continue
            service = port.find("service")
            name = product = version = extra = None
            method: str | None = None
            confidence: int | None = None
            cpes: list[str] = []
            if service is not None:
                name = _clean(service.get("name"))
                product = _clean(service.get("product"))
                version = _clean(service.get("version"))
                extra = _clean(service.get("extrainfo"))
                raw_method = service.get("method")
                method = raw_method if raw_method in ("table", "probed") else None
                raw_conf = _int_or_none(service.get("conf"))
                confidence = raw_conf if raw_conf is not None and 0 <= raw_conf <= 10 else None
                for cpe in service.findall("cpe"):
                    value = _clean(cpe.text)
                    if value and value.lower().startswith("cpe:"):
                        cpes.append(value)
            services.append(
                ServiceObservation(
                    observation_id=_identifier(
                        source_sha256, "service", address_text, str(protocol), str(number)
                    ),
                    manifest_sha256=source_sha256,
                    asset_id=asset_id,
                    protocol=protocol,  # type: ignore[arg-type]  # narrowed by _PROTOCOLS above
                    port=number,
                    state=str(state_el.get("state"))[:64],
                    service_name=name,
                    product=product,
                    version=version,
                    extra_info=extra,
                    identification_method=method,  # type: ignore[arg-type]
                    identification_confidence=confidence,
                    cpes=tuple(sorted(set(cpes))),
                )
            )

        hops: list[tuple[int, str]] = []
        for hop in host.findall("trace/hop"):
            ttl = _int_or_none(hop.get("ttl"))
            hop_ip = _parse_ip(hop.get("ipaddr"))
            if ttl is not None and hop_ip is not None:
                hops.append((ttl, hop_ip[0]))
        # A link is recorded only between hops with consecutive TTLs. A missing hop (a gap in the
        # TTLs, or a hop that did not answer) is never bridged: that would invent an adjacency the
        # traceroute did not observe. The target is linked only when it appears as a hop itself.
        previous: tuple[int, str] | None = None
        for ttl, hop_address in sorted(hops):
            if previous is not None and ttl == previous[0] + 1 and previous[1] != hop_address:
                _add_link(links, source_sha256, previous[1], hop_address)
            previous = (ttl, hop_address)

    version = _clean(root.get("version"))
    return ParsedNmap(
        tool_version=version,
        scan_started_at=scan_started_at,
        assets=tuple(sorted(assets.values(), key=lambda a: a.asset_id)),
        services=tuple(sorted(services, key=lambda s: s.observation_id)),
        links=tuple(sorted(links.values(), key=lambda link: link.link_id)),
    )


def _add_link(
    links: dict[tuple[str, str], Link], sha: str, from_address: str, to_address: str
) -> None:
    key = (from_address, to_address)
    if key not in links:
        links[key] = Link(
            link_id=_identifier(sha, "link", from_address, to_address),
            manifest_sha256=sha,
            from_address=from_address,
            to_address=to_address,
        )
