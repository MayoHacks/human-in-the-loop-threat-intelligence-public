"""``baseline-deviation-v3``: recognizing the same host across two scans by a usable MAC (ADR-0030,
the MAC amendment of 2026-11-26). Documentation addresses and invented private MACs only: the MACs
here are locally administered or in the ranges RFC 9542 assigns for documentation."""

from datetime import UTC, datetime

from app.netobs.assess.assessment import assess_import
from app.netobs.assess.deviation import (
    DEVIATION_RULE_VERSION,
    compare_to_baseline,
    deviation_findings,
)
from app.netobs.records import Asset, ImportedObservations, ImportManifest, ServiceObservation

M1 = "00:00:5E:00:53:01"  # documentation unicast: a usable identity
M2 = "00:00:5E:00:53:02"
M3 = "00:00:5E:00:53:03"
LOCAL = "02:00:00:00:00:10"  # locally administered: never an identity
MULTICAST = "01:00:5E:90:10:01"  # documentation multicast: never an identity
ZERO = "00:00:00:00:00:00"
X, Y, Z = "192.0.2.10", "192.0.2.20", "192.0.2.30"


def _import(
    sha: str, hosts: list[tuple[str, str | None, tuple[int, ...]]]
) -> ImportedObservations:
    """hosts: (address, mac or None, open tcp ports)."""
    assets = tuple(
        Asset(
            asset_id=f"asset:{sha[:4]}:{address}",
            manifest_sha256=sha,
            address=address,
            address_family="ipv4",
            mac_address=mac,
        )
        for address, mac, _ in hosts
    )
    services = tuple(
        ServiceObservation(
            observation_id=f"obs:{sha[:4]}:{address}:{port}",
            manifest_sha256=sha,
            asset_id=f"asset:{sha[:4]}:{address}",
            protocol="tcp",
            port=port,
            state="open",
        )
        for address, _, ports in hosts
        for port in ports
    )
    manifest = ImportManifest(
        source_format="nmap_xml",
        source_sha256=sha,
        source_size_bytes=1,
        source_file_name="synthetic.xml",
        tool_name="nmap",
        imported_at=datetime(2026, 11, 26, tzinfo=UTC),
        attestation="synthetic",
        mac_addresses_kept=True,
        host_count=len(assets),
        service_count=len(services),
        link_count=0,
    )
    return ImportedObservations(manifest=manifest, assets=assets, services=services, links=())


A, B = "a" * 64, "b" * 64


def test_the_rule_version_is_v3() -> None:
    assert DEVIATION_RULE_VERSION == "baseline-deviation-v3"


def test_the_same_usable_mac_at_a_new_address_is_the_same_host_not_a_new_one() -> None:
    baseline = _import(A, [(X, M1, (22,))])
    current = _import(B, [(Y, M1, (22,))])

    comparison = compare_to_baseline(baseline, current)

    deviation = comparison.by_address[Y]
    assert deviation.in_baseline is True and deviation.previous_address == X
    assert deviation.deviates is False and deviation_findings(deviation) == ()
    assert comparison.missing_addresses == ()
    assert comparison.hosts_recognized_by_hardware_address == 1


def test_ports_and_versions_are_still_compared_on_the_recognized_host() -> None:
    baseline = _import(A, [(X, M1, (22,))])
    current = _import(B, [(Y, M1, (22, 8080))])

    deviation = compare_to_baseline(baseline, current).by_address[Y]

    assert deviation.in_baseline is True and deviation.new_open_ports == (("tcp", 8080),)
    (finding,) = deviation_findings(deviation)
    assert finding.evidence == ("new-port:tcp/8080",)  # no "new-host", and never a MAC


def test_the_same_address_with_a_different_usable_mac_is_a_different_host() -> None:
    baseline = _import(A, [(X, M1, (22,))])
    current = _import(B, [(X, M2, (22,))])

    comparison = compare_to_baseline(baseline, current)

    assert comparison.by_address[X].in_baseline is False
    (finding,) = deviation_findings(comparison.by_address[X])
    assert finding.evidence == ("new-host",)
    assert comparison.missing_addresses == (X,)  # the old host: information only
    assert comparison.hosts_recognized_by_hardware_address == 0


def test_a_locally_administered_mac_is_never_an_identity() -> None:
    baseline = _import(A, [(X, LOCAL, (22,))])
    current = _import(B, [(Y, LOCAL, (22,))])

    comparison = compare_to_baseline(baseline, current)

    assert comparison.by_address[Y].in_baseline is False  # the address decides, as in v2
    assert comparison.missing_addresses == (X,)


def test_a_multicast_or_placeholder_mac_is_never_an_identity() -> None:
    for mac in (MULTICAST, ZERO):
        baseline = _import(A, [(X, mac, (22,))])
        current = _import(B, [(Y, mac, (22,))])
        assert compare_to_baseline(baseline, current).by_address[Y].in_baseline is False


def test_two_unusable_macs_on_the_same_address_do_not_make_a_different_host() -> None:
    baseline = _import(A, [(X, LOCAL, (22,))])
    current = _import(B, [(X, "02:00:00:00:00:11", (22,))])

    # Neither MAC is a usable identity, so the address decides: the same host, as in v2.
    assert compare_to_baseline(baseline, current).by_address[X].in_baseline is True


def test_a_mac_on_two_hosts_in_one_scan_is_ambiguous_and_falls_back_to_the_address() -> None:
    baseline = _import(A, [(X, M1, (22,))])
    current = _import(B, [(Y, M1, (22,)), (Z, M1, (22,))])

    comparison = compare_to_baseline(baseline, current)

    assert comparison.by_address[Y].in_baseline is False
    assert comparison.by_address[Z].in_baseline is False
    assert comparison.hosts_recognized_by_hardware_address == 0
    assert comparison.missing_addresses == (X,)


def test_a_mac_match_whose_old_address_is_held_by_another_host_is_ambiguous() -> None:
    # Two devices swapped addresses: neither is "the same host at a new address".
    baseline = _import(A, [(X, M1, (22,)), (Y, M2, (22,))])
    current = _import(B, [(X, M2, (22,)), (Y, M1, (22,))])

    comparison = compare_to_baseline(baseline, current)

    assert comparison.by_address[X].in_baseline is False  # address X now has a different MAC
    assert comparison.by_address[Y].in_baseline is False
    assert comparison.hosts_recognized_by_hardware_address == 0
    assert comparison.missing_addresses == (X, Y)


def test_a_mac_match_onto_an_address_that_was_an_unknown_host_is_ambiguous() -> None:
    baseline = _import(A, [(X, M1, (22,)), (Y, None, (80,))])  # Y had no MAC recorded
    current = _import(B, [(Y, M1, (22,))])

    comparison = compare_to_baseline(baseline, current)

    # The address decides: the host at Y was in the baseline, and X is only absent now.
    deviation = comparison.by_address[Y]
    assert deviation.in_baseline is True and deviation.previous_address is None
    assert comparison.missing_addresses == (X,)


def test_a_mac_that_moves_onto_a_known_devices_old_address_is_still_the_same_host() -> None:
    # The baseline had M1 at X and a different known device (M2) at Y. Now only Y answers, with M1:
    # the M1 device moved onto an address whose previous holder (a different, known device) is gone.
    baseline = _import(A, [(X, M1, (22,)), (Y, M2, (80,))])
    current = _import(B, [(Y, M1, (22, 8080))])

    comparison = compare_to_baseline(baseline, current)

    moved = comparison.by_address[Y]
    assert moved.in_baseline is True and moved.previous_address == X
    # Services are compared against the M1 device's own baseline entry (X), not the old holder of Y.
    assert moved.new_open_ports == (("tcp", 8080),)
    assert comparison.missing_addresses == (Y,)  # the M2 device: in the baseline, absent now
    assert comparison.hosts_recognized_by_hardware_address == 1


def test_a_baseline_without_macs_behaves_exactly_as_the_address_only_rule() -> None:
    baseline = _import(A, [(X, None, (22,))])
    current = _import(B, [(X, M1, (22,)), (Y, M2, (22,))])

    comparison = compare_to_baseline(baseline, current)

    assert comparison.by_address[X].in_baseline is True
    assert comparison.by_address[Y].in_baseline is False
    assert comparison.hosts_recognized_by_hardware_address == 0


def test_the_comparison_is_deterministic() -> None:
    baseline = _import(A, [(X, M1, (22,)), (Y, M2, (80,))])
    current = _import(B, [(Z, M1, (22,)), (Y, M2, (80, 81))])
    assert compare_to_baseline(baseline, current) == compare_to_baseline(baseline, current)


def test_the_assessment_says_why_new_host_did_not_fire_and_never_prints_the_mac() -> None:
    baseline = _import(A, [(X, M1, (22,)), (Y, M3, (22,))])
    current = _import(B, [(Z, M1, (22,)), (Y, M3, (22,))])

    result = assess_import(current, baseline)

    moved = next(item for item in result.assessments if item.address == Z)
    assert "recognized by its hardware address; address changed from 192.0.2.10" in moved.notes
    assert "baseline_deviation" not in {f.category for f in moved.findings}
    assert "suspicious" not in moved.statuses
    assert result.coverage["hosts_recognized_by_hardware_address"] == 1
    assert result.rule_versions["baseline-deviation"] == "baseline-deviation-v3"
    dumped = result.model_dump_json().lower()
    for mac in (M1, M2, M3):
        assert mac.lower() not in dumped and mac.lower().replace(":", "-") not in dumped


def test_a_reassigned_address_is_reported_as_a_new_host_in_the_assessment() -> None:
    baseline = _import(A, [(X, M1, (22,))])
    current = _import(B, [(X, M2, (22,))])

    result = assess_import(current, baseline)

    (item,) = result.assessments
    assert "suspicious" in item.statuses
    assert [f.evidence for f in item.findings if f.category == "baseline_deviation"] == [
        ("new-host",)
    ]
    assert "hosts_recognized_by_hardware_address" not in result.coverage
