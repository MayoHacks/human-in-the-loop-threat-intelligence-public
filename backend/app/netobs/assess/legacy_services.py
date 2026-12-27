"""Deterministic findings for exposed legacy and cleartext services (ADR-0030, 18D-1)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from app.netobs.records import Asset, ServiceObservation

LEGACY_SERVICES_VERSION = "legacy-services-v1"

LegacyService = Literal["telnet", "ftp", "rsh", "rlogin", "rexec", "tftp"]
MatchedBy = Literal["service_name", "port"]
Confidence = Literal["high", "medium", "low"]


@dataclass(frozen=True, slots=True)
class LegacyServiceFinding:
    """One locally derived finding for a recorded, open legacy-service observation."""

    asset_id: str
    observation_id: str
    service: LegacyService
    protocol: str
    port: int
    matched_by: MatchedBy
    recorded_service_name: str | None
    confidence: Confidence
    rule_version: str


_SERVICE_NAMES: dict[str, LegacyService] = {
    "telnet": "telnet",
    "ftp": "ftp",
    "tftp": "tftp",
    "shell": "rsh",
    "login": "rlogin",
    "exec": "rexec",
}

_PORTS: dict[tuple[str, int], LegacyService] = {
    ("tcp", 23): "telnet",
    ("tcp", 21): "ftp",
    ("tcp", 512): "rexec",
    ("tcp", 513): "rlogin",
    ("tcp", 514): "rsh",
    ("udp", 69): "tftp",
}


def find_legacy_services(
    asset: Asset,
    services: Iterable[ServiceObservation],
) -> tuple[LegacyServiceFinding, ...]:
    """Find legacy services using only the asset's recorded open observations.

    Recorded service names take precedence over ports. Port matching is allowed only when a name
    was not recorded, is blank, or is ``unknown``; a different recorded name is never overridden.
    """
    findings: list[LegacyServiceFinding] = []
    for observation in services:
        if observation.asset_id != asset.asset_id or observation.state != "open":
            continue

        recorded_name = observation.service_name
        normalized_name = (recorded_name or "").strip().casefold()
        named_service = _SERVICE_NAMES.get(normalized_name)
        if named_service is not None:
            findings.append(
                LegacyServiceFinding(
                    asset_id=asset.asset_id,
                    observation_id=observation.observation_id,
                    service=named_service,
                    protocol=observation.protocol,
                    port=observation.port,
                    matched_by="service_name",
                    recorded_service_name=recorded_name,
                    confidence=(
                        "high" if observation.identification_method == "probed" else "medium"
                    ),
                    rule_version=LEGACY_SERVICES_VERSION,
                )
            )
            continue

        if normalized_name not in {"", "unknown"}:
            continue
        port_service = _PORTS.get((observation.protocol, observation.port))
        if port_service is None:
            continue
        findings.append(
            LegacyServiceFinding(
                asset_id=asset.asset_id,
                observation_id=observation.observation_id,
                service=port_service,
                protocol=observation.protocol,
                port=observation.port,
                matched_by="port",
                recorded_service_name=recorded_name,
                confidence="low",
                rule_version=LEGACY_SERVICES_VERSION,
            )
        )

    findings.sort(
        key=lambda finding: (
            finding.port,
            finding.protocol,
            finding.observation_id,
            finding.service,
            finding.matched_by,
            finding.recorded_service_name or "",
            finding.confidence,
        )
    )
    return tuple(findings)
