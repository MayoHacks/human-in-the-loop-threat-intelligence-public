"""Synthetic tests for deterministic local device-type classification."""

import ast
import sys
from pathlib import Path
from typing import Literal

import pytest

from app.netobs.assess import classify
from app.netobs.assess.classify import DEVICE_TYPE_VERSION, classify_device
from app.netobs.records import Asset, ServiceObservation

_MANIFEST = "b" * 64
_ROOT = Path(__file__).resolve().parents[4]


def _asset(
    *,
    asset_id: str = "asset-a",
    address: str = "192.0.2.10",
    hostnames: tuple[str, ...] = (),
    mac_address: str | None = None,
) -> Asset:
    return Asset(
        asset_id=asset_id,
        manifest_sha256=_MANIFEST,
        address=address,
        address_family="ipv6" if ":" in address else "ipv4",
        hostnames=hostnames,
        mac_address=mac_address,
    )


def _service(
    observation_id: str,
    *,
    port: int,
    service_name: str | None = None,
    state: str = "open",
    product: str | None = None,
    version: str | None = None,
    cpes: tuple[str, ...] = (),
    protocol: Literal["tcp", "udp", "sctp", "ip"] = "tcp",
    asset_id: str = "asset-a",
    extra_info: str | None = None,
) -> ServiceObservation:
    return ServiceObservation(
        observation_id=observation_id,
        manifest_sha256=_MANIFEST,
        asset_id=asset_id,
        protocol=protocol,
        port=port,
        state=state,
        service_name=service_name,
        product=product,
        version=version,
        extra_info=extra_info,
        identification_method="table",
        cpes=cpes,
    )


def test_classifies_each_defined_device_type_from_its_recorded_signals() -> None:
    cases: list[tuple[str, Asset, list[ServiceObservation]]] = [
        (
            "camera",
            _asset(hostnames=("cam-01.lab.example",)),
            [_service("camera-rtsp", port=554, service_name="rtsp", product="Synthetic camera")],
        ),
        (
            "printer",
            _asset(hostnames=("printer-west.example",)),
            [_service("printer-ipp", port=631, service_name="ipp")],
        ),
        (
            "router_gateway",
            _asset(hostnames=("gateway-rack.example",)),
            [
                _service(
                    "router-service",
                    port=443,
                    product="RouterOS appliance",
                    cpes=("cpe:2.3:o:example:routeros:1.0:*:*:*:*:*:*:*",),
                )
            ],
        ),
        (
            "network_device",
            _asset(hostnames=("sw-core.example",)),
            [_service("network-snmp", port=161, service_name="snmp", protocol="udp")],
        ),
        (
            "other_iot",
            _asset(hostnames=("sensor-room.example",)),
            [
                _service("iot-mqtt", port=1883, service_name="mqtt", product="Embedded controller"),
                _service("iot-coap", port=5683, service_name="coap"),
            ],
        ),
        (
            "workstation",
            _asset(hostnames=("laptop-01.example",)),
            [_service("workstation-rdp", port=3389, service_name="ms-wbt-server")],
        ),
        (
            "server",
            _asset(hostnames=("db-01.example",)),
            [_service("server-db", port=5432, service_name="postgresql")],
        ),
    ]

    for expected_type, asset, services in cases:
        result = classify_device(asset, services)

        assert result.device_type == expected_type
        assert result.confidence in {"medium", "high"}
        assert result.evidence == tuple(sorted(result.evidence))
        assert result.rule_version == DEVICE_TYPE_VERSION


def test_ties_use_the_declared_fixed_priority_order() -> None:
    asset = _asset(hostnames=("cam.example",))
    services = [_service("printer-port", port=631, service_name="unknown")]

    result = classify_device(asset, services)

    assert result.device_type == "camera"
    assert result.evidence == ("hostname-token:cam",)


@pytest.mark.parametrize(("service_name", "port"), [("ssh", 22), ("http", 80), ("https", 443)])
def test_weak_single_server_signal_has_low_confidence(service_name: str, port: int) -> None:
    result = classify_device(_asset(), [_service("weak", port=port, service_name=service_name)])

    assert result.device_type == "server"
    assert result.confidence == "low"
    assert len(result.evidence) == 1


def test_one_non_weak_signal_is_medium_and_two_distinct_signals_are_high() -> None:
    asset = _asset()
    one_signal = classify_device(asset, [_service("one", port=5432, service_name="postgresql")])
    two_signals = classify_device(
        _asset(hostnames=("db-01.example",)),
        [_service("one", port=5432, service_name="postgresql")],
    )

    assert one_signal.confidence == "medium"
    assert two_signals.confidence == "high"


@pytest.mark.parametrize(
    ("service_name", "port", "expected_type"),
    [
        ("http", 80, "server"),
        ("ms-wbt-server", 3389, "workstation"),
        ("ipp", 631, "printer"),
        ("rtsp", 554, "camera"),
    ],
)
def test_snmp_signal_is_suppressed_by_the_prohibited_competing_signals(
    service_name: str,
    port: int,
    expected_type: str,
) -> None:
    result = classify_device(
        _asset(),
        [
            _service("snmp", port=161, service_name="snmp", protocol="udp"),
            _service("other", port=port, service_name=service_name),
        ],
    )

    assert result.device_type == expected_type
    assert not any(evidence.startswith("service:snmp/") for evidence in result.evidence)


def test_strong_server_signal_suppresses_workstation_signals() -> None:
    result = classify_device(
        _asset(),
        [
            _service("workstation", port=445, service_name="microsoft-ds"),
            _service("server", port=5432, service_name="postgresql"),
        ],
    )

    assert result.device_type == "server"
    assert not any(evidence.startswith("service:microsoft-ds/") for evidence in result.evidence)


def test_a_web_port_alone_does_not_hide_a_windows_host() -> None:
    result = classify_device(
        _asset(),
        [
            _service("rpc", port=135, service_name="msrpc"),
            _service("netbios", port=139, service_name="netbios-ssn"),
            _service("smb", port=445, service_name="microsoft-ds"),
            _service("web", port=5357, service_name="http"),
        ],
    )

    assert result.device_type == "workstation"
    assert result.confidence == "high"


def test_web_ports_on_both_http_and_https_are_one_weak_signal_not_two() -> None:
    result = classify_device(
        _asset(),
        [
            _service("http", port=80, service_name="http"),
            _service("https", port=443, service_name="https"),
        ],
    )

    assert result.device_type == "server"
    assert result.confidence == "low"


def test_a_printer_with_a_web_page_is_a_printer() -> None:
    result = classify_device(
        _asset(),
        [
            _service("http", port=80, service_name="http"),
            _service("https", port=443, service_name="https"),
            _service("raw", port=9100, service_name="jetdirect"),
        ],
    )

    assert result.device_type == "printer"


def test_a_default_gateway_host_name_with_a_web_page_is_a_router() -> None:
    result = classify_device(
        _asset(hostnames=("dsldevice.example",)),
        [
            _service("http", port=80, service_name="http"),
            _service("https", port=443, service_name="https"),
        ],
    )

    assert result.device_type == "router_gateway"
    assert result.evidence == ("hostname-token:dsldevice",)


def test_no_signals_returns_unknown_with_fixed_evidence() -> None:
    result = classify_device(_asset(), [])

    assert result.device_type == "unknown"
    assert result.confidence == "low"
    assert result.evidence == ("no-signal",)
    assert result.rule_version == DEVICE_TYPE_VERSION


def test_closed_services_and_hostname_labels_after_the_first_are_ignored() -> None:
    closed = _service("closed", port=443, service_name="https", state="closed")
    hostname = _asset(hostnames=("node.edge-router.example",))

    result = classify_device(hostname, [closed])

    assert result.device_type == "unknown"
    assert result.evidence == ("no-signal",)


def test_hostname_tokens_are_split_only_from_the_first_label() -> None:
    asset = _asset(hostnames=("printer-west.example", "node.gateway.example"))

    result = classify_device(asset, [])

    assert result.device_type == "printer"
    assert "hostname-token:printer" in result.evidence
    assert "hostname-token:gateway" not in result.evidence
    assert "printer-west.example" not in result.evidence


def test_evidence_is_fixed_sorted_and_contains_no_address_hostname_or_banner() -> None:
    asset = _asset(hostnames=("gateway-rack.lab.example",))
    service = _service(
        "router",
        port=443,
        product="RouterOS appliance",
        version="private-version-string",
        cpes=("cpe:2.3:o:example:routeros:1.0:*:*:*:*:*:*:*",),
        extra_info="synthetic raw banner",
    )

    result = classify_device(asset, [service])

    assert result.evidence == (
        "cpe-contains:routeros",
        "hostname-token:gateway",
        "product-contains:routeros",
    )
    serialized = " ".join(result.evidence)
    assert asset.address not in serialized
    assert asset.hostnames[0] not in serialized
    assert service.product is not None
    assert service.version is not None
    assert service.extra_info is not None
    assert service.product not in serialized
    assert service.version not in serialized
    assert service.extra_info not in serialized


def test_mac_address_does_not_change_classification() -> None:
    asset_without_mac = _asset(hostnames=("camera-01.example",))
    asset_with_mac = asset_without_mac.model_copy(update={"mac_address": "02:00:00:00:00:11"})
    services = [_service("rtsp", port=554, service_name="rtsp")]

    assert classify_device(asset_with_mac, services) == classify_device(asset_without_mac, services)


def test_classification_is_deterministic_and_ignores_observations_for_other_assets() -> None:
    asset = _asset(hostnames=("server-01.example",))
    services = [
        _service("smtp", port=25, service_name="smtp"),
        _service("ssh", port=22, service_name="ssh"),
        _service("foreign", port=554, service_name="rtsp", asset_id="asset-b"),
    ]

    first = classify_device(asset, services)

    assert classify_device(asset, services) == first
    assert classify_device(asset, reversed(services)) == first
    assert first.device_type == "server"


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None and node.level == 0:
            modules.add(node.module)
    return modules


def test_rule_modules_import_only_standard_library_and_netobs_records() -> None:
    allowed_nonstandard = {"app.netobs.records", "app.netobs.assess.maker_hints"}
    modules = {
        module
        for filename in ("classify.py", "legacy_services.py", "maker_hints.py")
        for module in _imported_modules(_ROOT / "app" / "netobs" / "assess" / filename)
    }

    assert all(
        module in allowed_nonstandard or module.split(".", maxsplit=1)[0] in sys.stdlib_module_names
        for module in modules
    )


_HINTS = {
    "Example Optics": "camera",
    "Example Press": "printer",
    "Example Gateways": "router_gateway",
    "Example Switching": "network_device",
}
"""Invented makers, standing in for the curated list so the rule is tested on its own."""


@pytest.fixture
def invented_makers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(classify, "maker_hint", lambda vendor: _HINTS.get(vendor or ""))


def _made_by(vendor: str, hostnames: tuple[str, ...] = ()) -> Asset:
    return _asset(hostnames=hostnames).model_copy(
        update={"mac_address": "02:00:00:00:00:11", "mac_vendor": vendor}
    )


@pytest.mark.parametrize(("vendor", "expected"), sorted(_HINTS.items()))
def test_a_maker_alone_is_a_low_confidence_hint(
    invented_makers: None, vendor: str, expected: str
) -> None:
    result = classify_device(_made_by(vendor), [])

    assert (result.device_type, result.confidence) == (expected, "low")
    assert result.evidence == (f"maker-hint:{expected}",)


def test_a_maker_with_one_consistent_signal_is_medium_never_high(invented_makers: None) -> None:
    result = classify_device(
        _made_by("Example Optics"), [_service("stream", port=554, service_name="unknown")]
    )

    assert (result.device_type, result.confidence) == ("camera", "medium")
    assert result.evidence == ("maker-hint:camera", "port:554")


def test_a_maker_never_lowers_what_the_services_already_show(invented_makers: None) -> None:
    result = classify_device(
        _made_by("Example Optics"), [_service("stream", port=554, service_name="rtsp")]
    )

    assert (result.device_type, result.confidence) == ("camera", "high")
    assert "maker-hint:camera" in result.evidence


@pytest.mark.parametrize(
    ("service_name", "port", "expected"),
    [
        ("ipp", 631, "printer"),
        ("ms-wbt-server", 3389, "workstation"),
        ("postgresql", 5432, "server"),
    ],
)
def test_a_service_based_type_beats_a_conflicting_maker(
    invented_makers: None, service_name: str, port: int, expected: str
) -> None:
    result = classify_device(
        _made_by("Example Optics"), [_service("other", port=port, service_name=service_name)]
    )

    assert result.device_type == expected
    assert "maker-hint:camera" in result.evidence  # both are shown


def test_a_host_name_also_beats_a_conflicting_maker(invented_makers: None) -> None:
    result = classify_device(_made_by("Example Optics", ("printer-west.example",)), [])

    assert result.device_type == "printer"


def test_a_maker_beats_a_bare_web_or_ssh_port(invented_makers: None) -> None:
    services = [
        _service("web", port=443, service_name="https"),
        _service("shell", port=22, service_name="ssh"),
    ]
    without = classify_device(_made_by("Example Computers"), services)

    result = classify_device(_made_by("Example Gateways"), services)

    assert (without.device_type, without.confidence) == ("server", "low")
    assert (result.device_type, result.confidence) == ("router_gateway", "low")
    assert result.evidence == ("maker-hint:router_gateway", "service:https/443", "service:ssh/22")


def test_snmp_supports_a_network_maker_once_the_web_port_loses(invented_makers: None) -> None:
    services = [
        _service("web", port=80, service_name="http"),
        _service("snmp", port=161, service_name="snmp", protocol="udp"),
    ]

    result = classify_device(_made_by("Example Switching"), services)

    assert (result.device_type, result.confidence) == ("network_device", "medium")
    assert "service:snmp/161" in result.evidence


@pytest.mark.parametrize("vendor", sorted(_HINTS))
def test_snmp_is_never_lost_to_a_disagreeing_maker_when_a_web_port_is_added(
    invented_makers: None, vendor: str
) -> None:
    snmp = _service("snmp", port=161, service_name="snmp", protocol="udp")
    web = _service("web", port=80, service_name="http")

    alone = classify_device(_made_by(vendor), [snmp])
    with_web = classify_device(_made_by(vendor), [snmp, web])

    assert (with_web.device_type, with_web.confidence) == (alone.device_type, alone.confidence)
    assert (with_web.device_type, with_web.confidence) == ("network_device", "medium")
    assert "service:snmp/161" in with_web.evidence
    assert f"maker-hint:{_HINTS[vendor]}" in with_web.evidence


def test_an_unlisted_maker_changes_nothing() -> None:
    services = [_service("web", port=80, service_name="http")]

    assert classify_device(_made_by("Example Computers"), services) == classify_device(
        _asset(), services
    )
