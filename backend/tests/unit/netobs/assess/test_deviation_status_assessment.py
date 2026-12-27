"""Deviation, status, and composed-assessment rules (18D-2). Synthetic data only."""

from datetime import date

from app.netobs.assess.assessment import assess_import
from app.netobs.assess.deviation import compare_to_baseline, deviation_findings
from app.netobs.assess.records import Finding, SnapshotDates
from app.netobs.assess.status import derive_statuses, software_identified
from app.netobs.records import ImportedObservations, ServiceObservation

from .factories import HASH_B, imported, svc

A, B, C = "192.0.2.10", "192.0.2.20", "192.0.2.30"


_SSH_CPE = "cpe:/a:openbsd:openssh:8.9p1"
_NGINX_CPE = "cpe:/a:igor_sysoev:nginx:1.18.0"
_PG_CPE = "cpe:/a:postgresql:postgresql:14.2"


def _baseline() -> ImportedObservations:
    return imported(
        [A, B],
        [
            svc(A, "tcp", 22, name="ssh", product="OpenSSH", version="8.9p1", cpes=(_SSH_CPE,)),
            svc(A, "tcp", 443, name="https", product="nginx", version="1.18.0", cpes=(_NGINX_CPE,)),
            svc(
                B,
                "tcp",
                5432,
                name="postgresql",
                product="PostgreSQL",
                version="14.2",
                cpes=(_PG_CPE,),
            ),
        ],
    )


# ---------------- deviation ----------------


def test_identical_imports_do_not_deviate() -> None:
    comparison = compare_to_baseline(_baseline(), _baseline())
    assert all(not item.deviates for item in comparison.by_address.values())
    assert comparison.missing_addresses == ()
    assert deviation_findings(comparison.by_address[A]) == ()


def test_new_host_new_port_and_changed_version_are_reported() -> None:
    current = imported(
        [A, B, C],
        [
            svc(A, "tcp", 22, name="ssh", product="OpenSSH", version="9.0"),  # changed
            svc(A, "tcp", 443, name="https", product="nginx", version="1.18.0"),
            svc(A, "tcp", 8080, name="http-proxy"),  # new port
            svc(B, "tcp", 5432, name="postgresql", product="PostgreSQL", version="14.2"),
            svc(C, "tcp", 80, name="http"),  # new host
        ],
        sha=HASH_B,
    )
    comparison = compare_to_baseline(_baseline(), current)
    a, b, c = (comparison.by_address[x] for x in (A, B, C))
    assert a.new_open_ports == (("tcp", 8080),) and a.changed_versions == (("tcp", 22),)
    assert not b.deviates
    assert c.deviates and not c.in_baseline
    (finding,) = deviation_findings(a)
    assert finding.category == "baseline_deviation" and finding.rule == "baseline-deviation-v3"
    assert finding.evidence == ("new-port:tcp/8080", "version-changed:tcp/22")
    assert deviation_findings(c)[0].evidence == ("new-host",)


def test_a_service_that_was_unidentified_in_one_scan_is_not_a_changed_version() -> None:
    baseline = imported(
        [A],
        [
            svc(A, "tcp", 80, name="tcpwrapped"),  # nothing identified
            svc(A, "tcp", 111, name="tcpwrapped"),
            svc(A, "tcp", 443, name="https", product="nginx"),  # product only
            svc(A, "tcp", 22, name="ssh", product="OpenSSH", version="8.9p1"),
        ],
    )
    current = imported(
        [A],
        [
            svc(A, "tcp", 80, name="http", product="Some httpd", version="2.0"),
            svc(A, "tcp", 111, name="rpcbind", version="2"),
            svc(A, "tcp", 443, name="https", product="nginx", version="1.18.0"),
            svc(A, "tcp", 22, name="ssh"),  # now unidentified
        ],
        sha=HASH_B,
    )
    assert not compare_to_baseline(baseline, current).by_address[A].deviates


def test_a_changed_product_or_version_that_both_scans_recorded_is_still_reported() -> None:
    baseline = imported(
        [A],
        [
            svc(A, "tcp", 80, name="http", product="nginx", version="1.18.0"),
            svc(A, "tcp", 8080, name="http-proxy", product="Squid", version="5.0"),
            svc(A, "tcp", 22, name="ssh", product="OpenSSH"),
        ],
    )
    current = imported(
        [A],
        [
            svc(A, "tcp", 80, name="http", product="nginx", version="1.20.0"),  # version differs
            svc(
                A, "tcp", 8080, name="http-proxy", product="Varnish", version="5.0"
            ),  # product differs
            svc(A, "tcp", 22, name="ssh", product="OpenSSH", version="9.0"),  # version newly seen
        ],
        sha=HASH_B,
    )
    assert compare_to_baseline(baseline, current).by_address[A].changed_versions == (
        ("tcp", 80),
        ("tcp", 8080),
    )


def test_closed_ports_are_not_services_and_a_missing_host_is_information_only() -> None:
    current = imported(
        [A],
        [
            svc(A, "tcp", 22, name="ssh", product="OpenSSH", version="8.9p1"),
            svc(A, "tcp", 443, name="https", product="nginx", version="1.18.0"),
            svc(A, "tcp", 9999, state="closed"),
        ],
        sha=HASH_B,
    )
    comparison = compare_to_baseline(_baseline(), current)
    assert not comparison.by_address[A].deviates
    assert comparison.missing_addresses == (B,)  # information, never a status


def test_evidence_never_contains_an_address_or_a_host_name() -> None:
    current = imported([C], [svc(C, "tcp", 80)], sha=HASH_B)
    (finding,) = deviation_findings(compare_to_baseline(_baseline(), current).by_address[C])
    assert all("192.0.2" not in item for item in finding.evidence)


# ---------------- status ----------------


def _services(*, identified: bool) -> list[ServiceObservation]:
    return [
        s
        for _, s in (
            [svc(A, "tcp", 22, name="ssh", product="OpenSSH", cpes=(_SSH_CPE,))]
            if identified
            else [svc(A, "tcp", 22, name="ssh")]
        )
    ]


def _dev() -> Finding:
    return Finding(category="baseline_deviation", rule="baseline-deviation-v1", confidence="high")


def _kev(category: str = "kev_version_match") -> Finding:
    return Finding(category=category, rule="x", confidence="high")  # type: ignore[arg-type]


def test_software_identification_needs_an_open_service_with_something_to_check() -> None:
    assert software_identified(_services(identified=True))
    assert not software_identified(_services(identified=False))
    assert not software_identified([])


def test_a_product_or_version_without_a_cpe_is_not_enough_to_check() -> None:
    # nmap named the products, but nothing can be matched against the vulnerability data
    services = [
        s
        for _, s in [
            svc(A, "tcp", 111, name="rpcbind", version="2"),
            svc(A, "tcp", 5555, name="zmtp", product="ZeroMQ ZMTP", version="2.0"),
        ]
    ]
    assert not software_identified(services)
    result = derive_statuses(
        services,
        [],
        baseline_present=True,
        in_baseline=True,
        vulnerability_data_present=True,
    )
    assert result.statuses == ("normal",)  # in the baseline, but never "no known issues"
    assert "good" not in result.statuses


def test_one_service_without_a_cpe_keeps_a_device_from_being_good() -> None:
    services = [
        s
        for _, s in [
            svc(A, "tcp", 22, name="ssh", product="OpenSSH", cpes=(_SSH_CPE,)),
            svc(A, "tcp", 111, name="rpcbind", version="2"),
        ]
    ]
    assert not software_identified(services)


def test_no_baseline_means_no_suspicious_good_or_normal() -> None:
    result = derive_statuses(
        _services(identified=True),
        [],
        baseline_present=False,
        in_baseline=False,
        vulnerability_data_present=True,
    )
    assert result.statuses == ("unknown",)
    assert any("no accepted baseline" in note for note in result.notes)


def test_good_needs_baseline_identified_software_no_match_and_loaded_data() -> None:
    kwargs = {"baseline_present": True, "in_baseline": True}
    good = derive_statuses(
        _services(identified=True), [], vulnerability_data_present=True, **kwargs
    )
    assert good.statuses == ("good",)
    no_data = derive_statuses(
        _services(identified=True), [], vulnerability_data_present=False, **kwargs
    )
    assert no_data.statuses == ("unknown",)  # never a clean result without the data
    assert any("no vulnerability data" in note for note in no_data.notes)


def test_normal_is_in_baseline_unchanged_but_not_identifiable() -> None:
    result = derive_statuses(
        _services(identified=False),
        [],
        baseline_present=True,
        in_baseline=True,
        vulnerability_data_present=True,
    )
    assert result.statuses == ("normal",)


def test_suspicious_comes_from_a_deviation_and_a_new_host_is_suspicious() -> None:
    result = derive_statuses(
        _services(identified=True),
        [_dev()],
        baseline_present=True,
        in_baseline=False,
        vulnerability_data_present=True,
    )
    assert result.statuses == ("suspicious",)


def test_bad_needs_a_version_aware_match_and_a_name_only_match_never_sets_it() -> None:
    services = _services(identified=True)

    def run(finding: Finding):  # type: ignore[no-untyped-def]
        return derive_statuses(
            services,
            [finding],
            baseline_present=True,
            in_baseline=True,
            vulnerability_data_present=True,
        )

    name_only = run(_kev("kev_name_match"))
    assert "bad" not in name_only.statuses
    bad = run(_kev())
    assert bad.statuses[0] == "bad" and "good" not in bad.statuses


def test_an_asset_keeps_every_status_it_earned_in_precedence_order() -> None:
    result = derive_statuses(
        _services(identified=True),
        [_kev(), _dev()],
        baseline_present=True,
        in_baseline=True,
        vulnerability_data_present=True,
    )
    assert result.statuses == ("bad", "suspicious") and result.display_status == "bad"


def test_without_vulnerability_data_bad_is_not_checked_and_says_so() -> None:
    result = derive_statuses(
        _services(identified=True),
        [],
        baseline_present=True,
        in_baseline=True,
        vulnerability_data_present=False,
    )
    assert "bad" not in result.statuses
    assert any("Bad could not be checked" in note for note in result.notes)


# ---------------- composed assessment ----------------


def test_assessment_without_baseline_or_snapshots_states_what_is_missing() -> None:
    result = assess_import(_baseline(), None)
    assert result.inputs_missing == ("baseline", "kev_snapshot", "nvd_snapshot", "epss_snapshot")
    assert all(item.statuses == ("unknown",) for item in result.assessments)
    assert result.baseline_import_sha256 is None


def test_assessment_with_baseline_and_snapshots_words_good_with_the_dates() -> None:
    dates = SnapshotDates(kev=date(2026, 11, 20), nvd=date(2026, 11, 21), epss=date(2026, 11, 21))
    result = assess_import(_baseline(), _baseline(), snapshots=dates)
    assert result.inputs_missing == ()
    first = result.assessments[0]
    assert first.statuses == ("good",)
    assert any("no known issues as of KEV 2026-11-20 and NVD 2026-11-21" in n for n in first.notes)
    assert all("safe" not in n.lower() for n in first.notes)


def test_assessment_is_deterministic_and_orders_assets_by_address() -> None:
    current = imported([B, A, C], [svc(C, "tcp", 80)], sha=HASH_B)
    one = assess_import(current, _baseline())
    two = assess_import(current, _baseline())
    assert one == two
    assert [a.address for a in one.assessments] == [A, B, C]
    assert one.assessments[-1].statuses == ("suspicious",)  # C is a new host
    assert one.rule_versions["status"] == "status-v2"


def test_extra_findings_and_device_types_are_attached_by_asset_id() -> None:
    extra = {f"asset:{A}": [_kev()]}
    dates = SnapshotDates(kev=date(2026, 11, 20), nvd=date(2026, 11, 21))
    result = assess_import(_baseline(), _baseline(), snapshots=dates, extra_findings=extra)
    by_address = {a.address: a for a in result.assessments}
    assert by_address[A].statuses[0] == "bad"
    assert by_address[B].statuses == ("good",)


def test_a_possible_match_of_any_kind_keeps_an_asset_from_being_good() -> None:
    for category in ("kev_name_match", "epss_high", "kev_version_match"):
        result = derive_statuses(
            _services(identified=True),
            [_kev(category)],
            baseline_present=True,
            in_baseline=True,
            vulnerability_data_present=True,
        )
        assert "good" not in result.statuses, category
    name_only = derive_statuses(
        _services(identified=True),
        [_kev("kev_name_match")],
        baseline_present=True,
        in_baseline=True,
        vulnerability_data_present=True,
    )
    assert name_only.statuses == ("unknown",)  # and it never claims Bad
    assert any("possible match" in note for note in name_only.notes)


def test_the_no_known_issues_note_never_appears_beside_a_possible_match() -> None:
    dates = SnapshotDates(kev=date(2026, 11, 20), nvd=date(2026, 11, 21))
    extra = {f"asset:{A}": [_kev("epss_high")]}
    result = assess_import(_baseline(), _baseline(), snapshots=dates, extra_findings=extra)
    first = next(item for item in result.assessments if item.address == A)
    assert "good" not in first.statuses
    assert all("no known issues" not in note for note in first.notes)
