"""Synthetic tests for the local legacy-service rule."""

from dataclasses import FrozenInstanceError
from typing import Literal

import pytest

from app.netobs.assess.legacy_services import (
    LEGACY_SERVICES_VERSION,
    LegacyService,
    LegacyServiceFinding,
    find_legacy_services,
)
from app.netobs.records import Asset, ServiceObservation

_MANIFEST = "a" * 64
_Protocol = Literal["tcp", "udp", "sctp", "ip"]
_IdentificationMethod = Literal["table", "probed"] | None


def _asset(asset_id: str = "asset-a") -> Asset:
    return Asset(
        asset_id=asset_id,
        manifest_sha256=_MANIFEST,
        address="192.0.2.10",
        address_family="ipv4",
        hostnames=("asset-alpha.lab.example",),
        mac_address="02:00:00:00:00:10",
    )


def _service(
    observation_id: str,
    *,
    port: int,
    protocol: _Protocol = "tcp",
    state: str = "open",
    service_name: str | None = None,
    identification_method: _IdentificationMethod = None,
    asset_id: str = "asset-a",
) -> ServiceObservation:
    return ServiceObservation(
        observation_id=observation_id,
        manifest_sha256=_MANIFEST,
        asset_id=asset_id,
        protocol=protocol,
        port=port,
        state=state,
        service_name=service_name,
        product=None,
        version=None,
        identification_method=identification_method,
    )


@pytest.mark.parametrize(
    ("recorded_name", "service", "protocol", "port"),
    [
        (" TELNET ", "telnet", "tcp", 23),
        ("Ftp", "ftp", "tcp", 21),
        ("tftp", "tftp", "udp", 69),
        ("exec", "rexec", "tcp", 512),
        ("login", "rlogin", "tcp", 513),
        ("shell", "rsh", "tcp", 514),
    ],
)
def test_recognizes_each_legacy_service_by_recorded_name(
    recorded_name: str,
    service: LegacyService,
    protocol: _Protocol,
    port: int,
) -> None:
    findings = find_legacy_services(
        _asset(),
        [
            _service(
                "obs-name",
                port=port,
                protocol=protocol,
                service_name=recorded_name,
                identification_method="probed",
            )
        ],
    )

    assert findings == (
        LegacyServiceFinding(
            asset_id="asset-a",
            observation_id="obs-name",
            service=service,
            protocol=protocol,
            port=port,
            matched_by="service_name",
            recorded_service_name=recorded_name,
            confidence="high",
            rule_version=LEGACY_SERVICES_VERSION,
        ),
    )


@pytest.mark.parametrize(
    ("service", "protocol", "port"),
    [
        ("telnet", "tcp", 23),
        ("ftp", "tcp", 21),
        ("rexec", "tcp", 512),
        ("rlogin", "tcp", 513),
        ("rsh", "tcp", 514),
        ("tftp", "udp", 69),
    ],
)
def test_recognizes_each_legacy_service_by_eligible_port(
    service: str,
    protocol: _Protocol,
    port: int,
) -> None:
    findings = find_legacy_services(_asset(), [_service("obs-port", port=port, protocol=protocol)])

    assert len(findings) == 1
    assert findings[0].service == service
    assert findings[0].matched_by == "port"
    assert findings[0].confidence == "low"
    assert findings[0].recorded_service_name is None


@pytest.mark.parametrize("recorded_name", [None, "", " Unknown "])
def test_port_matching_allows_absent_blank_and_unknown_names(recorded_name: str | None) -> None:
    findings = find_legacy_services(
        _asset(), [_service("obs-port", port=23, service_name=recorded_name)]
    )

    assert len(findings) == 1
    assert findings[0].service == "telnet"
    assert findings[0].matched_by == "port"


@pytest.mark.parametrize("state", ["closed", "filtered", "open|filtered"])
def test_non_open_observations_do_not_match(state: str) -> None:
    findings = find_legacy_services(
        _asset(),
        [
            _service("obs-name", port=23, service_name="telnet", state=state),
            _service("obs-port", port=21, state=state),
        ],
    )

    assert findings == ()


@pytest.mark.parametrize(
    ("service_name", "protocol", "port"),
    [
        ("ssh", "tcp", 23),
        ("tcpwrapped", "tcp", 21),
        ("http", "tcp", 23),
        ("snmp", "udp", 69),
    ],
)
def test_other_recorded_names_never_fall_back_to_a_port_match(
    service_name: str,
    protocol: _Protocol,
    port: int,
) -> None:
    findings = find_legacy_services(
        _asset(),
        [_service("obs", port=port, protocol=protocol, service_name=service_name)],
    )

    assert findings == ()


@pytest.mark.parametrize(("protocol", "port"), [("udp", 23), ("tcp", 69), ("sctp", 23), ("ip", 21)])
def test_port_rules_require_the_recorded_protocol(protocol: _Protocol, port: int) -> None:
    assert find_legacy_services(_asset(), [_service("obs", protocol=protocol, port=port)]) == ()


def test_name_confidence_and_port_confidence_follow_the_rule() -> None:
    findings = find_legacy_services(
        _asset(),
        [
            _service("obs-probed", port=23, service_name="telnet", identification_method="probed"),
            _service("obs-table", port=21, service_name="ftp", identification_method="table"),
            _service("obs-port", port=512, service_name="unknown"),
        ],
    )

    assert [(item.observation_id, item.confidence) for item in findings] == [
        ("obs-table", "medium"),
        ("obs-probed", "high"),
        ("obs-port", "low"),
    ]


def test_results_are_stably_sorted_and_allow_two_findings_for_one_asset() -> None:
    services = [
        _service("obs-rsh", port=514, service_name="shell"),
        _service("obs-telnet", port=23, service_name="telnet"),
        _service("obs-ftp", port=21, service_name="ftp"),
    ]

    findings = find_legacy_services(_asset(), services)

    assert [finding.observation_id for finding in findings] == [
        "obs-ftp",
        "obs-telnet",
        "obs-rsh",
    ]
    assert find_legacy_services(_asset(), reversed(services)) == findings
    assert all(finding.asset_id == "asset-a" for finding in findings)


def test_empty_and_other_asset_inputs_produce_no_findings() -> None:
    assert find_legacy_services(_asset(), []) == ()
    assert (
        find_legacy_services(
            _asset(), [_service("other", port=23, service_name="telnet", asset_id="asset-b")]
        )
        == ()
    )


def test_finding_dataclass_is_frozen() -> None:
    finding = find_legacy_services(_asset(), [_service("obs", port=23, service_name="telnet")])[0]

    with pytest.raises(FrozenInstanceError):
        finding.service = "ftp"  # type: ignore[misc]
