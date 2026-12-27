"""Deterministic device-type classification from recorded local observations (ADR-0030, 18D-1).

``device-type-v3`` adds one weak signal, the maker Nmap reported (``maker_hints``), with fixed
rules: a maker alone is low confidence; with one consistent signal it is medium, and a maker never
lifts a type to high; any other signal beats it; the one exception is that a bare web or SSH port
("server" on weak signals only) loses to it. The evidence names the type hinted, never the maker."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from app.netobs.assess.maker_hints import maker_hint
from app.netobs.records import Asset, ServiceObservation

DEVICE_TYPE_VERSION = "device-type-v3"

ClassifiableDeviceType = Literal[
    "camera",
    "printer",
    "router_gateway",
    "network_device",
    "other_iot",
    "workstation",
    "server",
]
DeviceType = ClassifiableDeviceType | Literal["unknown"]
Confidence = Literal["high", "medium", "low"]


@dataclass(frozen=True, slots=True)
class DeviceTypeResult:
    """A versioned device-type assessment with bounded, non-identifying evidence."""

    device_type: DeviceType
    confidence: Confidence
    evidence: tuple[str, ...]
    rule_version: str


_TYPE_ORDER: tuple[ClassifiableDeviceType, ...] = (
    "camera",
    "printer",
    "router_gateway",
    "network_device",
    "other_iot",
    "workstation",
    "server",
)

_CAMERA_SERVICES = frozenset({"rtsp"})
_PRINTER_SERVICES = frozenset({"ipp", "jetdirect", "printer"})
_IOT_SERVICES = frozenset({"mqtt", "coap"})
_WORKSTATION_SERVICES = frozenset({"microsoft-ds", "ms-wbt-server", "netbios-ssn", "msrpc"})
_SERVER_SERVICES = frozenset(
    {
        "http",
        "https",
        "postgresql",
        "mysql",
        "ms-sql-s",
        "smtp",
        "imap",
        "pop3",
        "domain",
        "ldap",
        "nfs",
        "mongodb",
        "redis",
        "rsync",
        "ssh",
    }
)
_WEAK_SERVER_SERVICES = frozenset({"ssh", "http", "https"})
_PRINTER_PORTS = frozenset({631, 9100, 515})
_HOSTNAME_TOKENS: dict[ClassifiableDeviceType, frozenset[str]] = {
    "camera": frozenset({"cam", "camera", "ipcam"}),
    "printer": frozenset({"printer", "prn"}),
    "router_gateway": frozenset(
        {"gw", "gateway", "router", "rtr", "fw", "firewall", "dsldevice", "modem"}
    ),
    "network_device": frozenset({"sw", "switch", "ap", "wlc"}),
    "other_iot": frozenset({"thermostat", "sensor"}),
    "workstation": frozenset({"ws", "pc", "desktop", "laptop"}),
    "server": frozenset({"srv", "server", "web", "db", "app", "mail"}),
}


def _hostname_tokens(asset: Asset) -> set[str]:
    tokens: set[str] = set()
    for hostname in asset.hostnames:
        first_label = hostname.split(".", maxsplit=1)[0].casefold()
        tokens.update(token for token in re.split(r"[-_]", first_label) if token)
    return tokens


def _router_term(value: str) -> str | None:
    normalized = value.casefold()
    if "routeros" in normalized:
        return "routeros"
    if "router" in normalized:
        return "router"
    return None


def classify_device(
    asset: Asset,
    services: Iterable[ServiceObservation],
) -> DeviceTypeResult:
    """Classify an asset using fixed signals from its open service observations and host tokens."""
    evidence_by_type: dict[ClassifiableDeviceType, set[str]] = {
        device_type: set() for device_type in _TYPE_ORDER
    }
    weak_server_evidence: set[str] = set()
    snmp_evidence: set[str] = set()
    open_services = tuple(
        service
        for service in services
        if service.asset_id == asset.asset_id and service.state == "open"
    )

    def add(device_type: ClassifiableDeviceType, evidence: str) -> None:
        evidence_by_type[device_type].add(evidence)

    for service in open_services:
        name = (service.service_name or "").strip().casefold()
        service_evidence = f"service:{name}/{service.port}"
        if name in _CAMERA_SERVICES:
            add("camera", service_evidence)
        if name in _PRINTER_SERVICES:
            add("printer", service_evidence)
        if name in _IOT_SERVICES:
            add("other_iot", service_evidence)
        if name in _WORKSTATION_SERVICES:
            add("workstation", service_evidence)
        if name in _SERVER_SERVICES:
            add("server", service_evidence)
            if name in _WEAK_SERVER_SERVICES:
                weak_server_evidence.add(service_evidence)
        if name == "snmp":
            snmp_evidence.add(service_evidence)

        if service.port == 554:
            add("camera", f"port:{service.port}")
        if service.port in _PRINTER_PORTS:
            add("printer", f"port:{service.port}")

        product = (service.product or "").casefold()
        if "camera" in product:
            add("camera", "product-contains:camera")
        if "embedded" in product:
            add("other_iot", "product-contains:embedded")
        if "iot" in product:
            add("other_iot", "product-contains:iot")
        router_product_term = _router_term(product)
        if router_product_term is not None:
            add("router_gateway", f"product-contains:{router_product_term}")
        for cpe in service.cpes:
            router_cpe_term = _router_term(cpe)
            if router_cpe_term is not None:
                add("router_gateway", f"cpe-contains:{router_cpe_term}")

    for token in _hostname_tokens(asset):
        for device_type, matching_tokens in _HOSTNAME_TOKENS.items():
            if token in matching_tokens:
                add(device_type, f"hostname-token:{token}")

    # A web or SSH port says little: it is on printers, routers, cameras and Windows hosts too. Only
    # a strong server signal (a database, a mail or directory service, a server-like host name)
    # hides the workstation signals, and the weak ones together count as a single signal.
    strong_server_evidence = evidence_by_type["server"] - weak_server_evidence
    if strong_server_evidence:
        evidence_by_type["workstation"].clear()
    if not any(
        evidence_by_type[device_type]
        for device_type in ("server", "workstation", "printer", "camera")
    ):
        evidence_by_type["network_device"].update(snmp_evidence)

    def signal_count(device_type: ClassifiableDeviceType) -> int:
        count = len(evidence_by_type[device_type])
        if device_type == "server" and weak_server_evidence:
            count -= len(weak_server_evidence) - 1
        return count

    winning_type: ClassifiableDeviceType | None = None
    winning_count = 0
    for device_type in _TYPE_ORDER:
        count = signal_count(device_type)
        if count > winning_count:
            winning_type = device_type
            winning_count = count

    hint = maker_hint(asset.mac_vendor)
    weak_server_only = winning_type == "server" and not strong_server_evidence
    if hint is not None and (winning_type is None or weak_server_only):
        # Nothing but a maker, or a maker against a bare web or SSH port. SNMP, which that port
        # held back from network gear above, is service evidence once the port loses, and a
        # service-based type beats a maker that disagrees, so adding a web port never changes
        # what SNMP alone would have shown.
        evidence = {f"maker-hint:{hint}"} | snmp_evidence | weak_server_evidence
        return DeviceTypeResult(
            device_type="network_device" if snmp_evidence else hint,
            confidence="medium" if snmp_evidence else "low",
            evidence=tuple(sorted(evidence)),
            rule_version=DEVICE_TYPE_VERSION,
        )

    if winning_type is None:
        return DeviceTypeResult(
            device_type="unknown",
            confidence="low",
            evidence=("no-signal",),
            rule_version=DEVICE_TYPE_VERSION,
        )

    if winning_count >= 2:
        confidence: Confidence = "high"
    elif weak_server_only:
        confidence = "low"
    else:
        confidence = "medium"
    # The maker is shown beside the type whether it agrees or not. It adds no signal to the count
    # above, so it can never lift a type to high.
    evidence = evidence_by_type[winning_type] | ({f"maker-hint:{hint}"} if hint else set())
    return DeviceTypeResult(
        device_type=winning_type,
        confidence=confidence,
        evidence=tuple(sorted(evidence)),
        rule_version=DEVICE_TYPE_VERSION,
    )
