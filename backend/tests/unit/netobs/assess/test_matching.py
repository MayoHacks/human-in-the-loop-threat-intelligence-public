"""The version-aware match (18D-3b). Synthetic records only: CVE-0000- ids, documentation
addresses, invented vendors."""

from datetime import UTC, date, datetime
from typing import Literal

from app.netobs.assess.matching import (
    CpeIndex,
    build_index,
    kev_name_index,
    match_asset,
    wanted_names,
)
from app.netobs.records import Asset, ServiceObservation
from app.publicdata.records import (
    EpssScore,
    KevEntry,
    NvdAffectedEntry,
    NvdAffectedVersion,
    NvdConfigNode,
    NvdConfiguration,
    NvdCpeMatch,
    NvdCveRecord,
)

_SHA = "a" * 64
_NOW = datetime(2026, 1, 1, tzinfo=UTC)
_Method = Literal["table", "probed"] | None


def _cpe(version: str, *, vendor: str = "examplevendor", product: str = "exampled") -> str:
    return f"cpe:2.3:a:{vendor}:{product}:{version}:*:*:*:*:*:*:*"


def _cve(
    cve_id: str,
    configurations: tuple[NvdConfiguration, ...] = (),
    *,
    affected: tuple[NvdAffectedEntry, ...] = (),
    status: str | None = "Analyzed",
    unreadable: bool = False,
) -> NvdCveRecord:
    return NvdCveRecord(
        snapshot_sha256=_SHA,
        license_id="x",
        cve_id=cve_id,
        published=_NOW,
        last_modified=_NOW,
        vuln_status=status,
        configurations=configurations,
        affected=affected,
        configurations_unreadable=unreadable,
    )


def _config(
    *matches: NvdCpeMatch, operator: str | None = None, negate: bool = False
) -> NvdConfiguration:
    return NvdConfiguration(
        operator=operator,
        nodes=(NvdConfigNode(operator="OR", negate=negate, matches=matches),),
    )


def _m(criteria: str, *, vulnerable: bool = True, **bounds: str) -> NvdCpeMatch:
    return NvdCpeMatch(criteria=criteria, vulnerable=vulnerable, **bounds)


def _kev(cve_id: str, vendor: str = "ExampleVendor", product: str = "ExampleD") -> KevEntry:
    return KevEntry(
        snapshot_sha256=_SHA,
        license_id="x",
        cve_id=cve_id,
        vendor_project=vendor,
        product=product,
        vulnerability_name="n",
        date_added=date(2025, 1, 2),
        short_description="d",
        required_action="a",
    )


def _epss(cve_id: str, score: float) -> EpssScore:
    return EpssScore(
        snapshot_sha256=_SHA,
        license_id="x",
        cve_id=cve_id,
        epss=score,
        percentile=0.5,
        score_date=date(2025, 2, 3),
        model_version="v0",
    )


def _asset() -> Asset:
    return Asset(
        asset_id="asset-a",
        manifest_sha256=_SHA,
        address="192.0.2.10",
        address_family="ipv4",
        hostnames=("secret-host.lab.example",),
    )


def _service(
    version: str = "1.5",
    *,
    method: _Method = "probed",
    confidence: int | None = 10,
    state: str = "open",
    cpes: tuple[str, ...] | None = None,
) -> ServiceObservation:
    return ServiceObservation(
        observation_id="obs-1",
        manifest_sha256=_SHA,
        asset_id="asset-a",
        protocol="tcp",
        port=8080,
        state=state,
        identification_method=method,
        identification_confidence=confidence,
        cpes=cpes if cpes is not None else (_cpe(version),),
    )


def _run(
    records: list[NvdCveRecord],
    service: ServiceObservation,
    kev: list[KevEntry] | None = None,
    epss: list[EpssScore] | None = None,
) -> tuple[list[tuple[str, str, str]], CpeIndex]:
    index = build_index(records, wanted_names([service]))
    kev_entries = kev or []
    result = match_asset(
        _asset(),
        [service],
        index,
        {k.cve_id: k for k in kev_entries},
        {e.cve_id: e for e in (epss or [])},
        kev_name_index(kev_entries),
    )
    return [(f.category, f.confidence, f.rule) for f in result.findings], index


def test_exact_version_on_kev_with_a_probed_service_is_high() -> None:
    record = _cve("CVE-0000-00001", (_config(_m(_cpe("1.5"))),))
    rows, _ = _run([record], _service("1.5"), [_kev("CVE-0000-00001")])
    assert ("kev_version_match", "high", "kev-version-match-v1") in rows


def test_a_different_version_is_not_a_version_match_but_stays_a_name_match() -> None:
    record = _cve("CVE-0000-00001", (_config(_m(_cpe("1.4"))),))
    rows, _ = _run([record], _service("1.5"), [_kev("CVE-0000-00001")])
    assert [r[0] for r in rows] == ["kev_name_match"]
    assert rows[0][1] == "low"


def test_a_two_sided_range_is_high_and_a_one_sided_range_is_medium() -> None:
    two = _config(_m(_cpe("*"), version_start_including="1.0", version_end_excluding="2.0"))
    one = _config(_m(_cpe("*"), version_end_excluding="2.0"))
    rows_two, _ = _run([_cve("CVE-0000-00002", (two,))], _service("1.5"), [_kev("CVE-0000-00002")])
    rows_one, _ = _run([_cve("CVE-0000-00003", (one,))], _service("1.5"), [_kev("CVE-0000-00003")])
    assert rows_two[0][:2] == ("kev_version_match", "high")
    assert rows_one[0][:2] == ("kev_version_match", "medium")


def test_an_all_versions_entry_is_low_and_never_a_version_match() -> None:
    record = _cve("CVE-0000-00004", (_config(_m(_cpe("*"))),))
    rows, _ = _run([record], _service("1.5"), [_kev("CVE-0000-00004")])
    assert all(r[0] != "kev_version_match" for r in rows)
    assert rows[0][:2] == ("kev_name_match", "low")


def test_an_and_configuration_or_a_platform_entry_caps_confidence_at_medium() -> None:
    app = _m(_cpe("1.5"))
    platform = _m("cpe:2.3:o:examplevendor:exampleos:*:*:*:*:*:*:*:*", vulnerable=False)
    record = _cve("CVE-0000-00005", (_config(app, platform, operator="AND"),))
    rows, _ = _run([record], _service("1.5"), [_kev("CVE-0000-00005")])
    assert rows[0][:2] == ("kev_version_match", "medium")


def test_a_non_probed_or_low_confidence_service_is_capped_at_medium() -> None:
    record = _cve("CVE-0000-00006", (_config(_m(_cpe("1.5"))),))
    cases: list[tuple[_Method, int | None]] = [("table", 10), ("probed", 7), (None, None)]
    for method, confidence in cases:
        service = _service("1.5", method=method, confidence=confidence)
        rows, _ = _run([record], service, [_kev("CVE-0000-00006")])
        assert rows[0][:2] == ("kev_version_match", "medium")


def test_a_version_that_cannot_be_ordered_is_never_a_match() -> None:
    record = _cve("CVE-0000-00007", (_config(_m(_cpe("*"), version_end_excluding="2.0")),))
    rows, _ = _run([record], _service("1.5-ubuntu1"), [_kev("CVE-0000-00007")])
    assert [r[0] for r in rows] == ["kev_name_match"]


def test_negated_nodes_non_vulnerable_entries_and_rejected_records_never_match() -> None:
    records = [
        _cve("CVE-0000-00008", (_config(_m(_cpe("1.5")), negate=True),)),
        _cve("CVE-0000-00009", (_config(_m(_cpe("1.5"), vulnerable=False)),)),
        _cve("CVE-0000-00010", (_config(_m(_cpe("1.5"))),), status="Rejected"),
    ]
    kev = [_kev("CVE-0000-00008"), _kev("CVE-0000-00009"), _kev("CVE-0000-00010")]
    rows, index = _run(records, _service("1.5"), kev)
    assert all(r[0] != "kev_version_match" for r in rows)
    assert index.records_skipped_rejected == 1


def test_the_affected_list_is_the_fallback_and_is_always_low() -> None:
    entry = NvdAffectedEntry(
        vendor="ExampleVendor",
        product="ExampleD",
        versions=(
            NvdAffectedVersion(
                version="1.0", less_than="2.0", version_type="semver", status="affected"
            ),
        ),
    )
    rows, _ = _run(
        [_cve("CVE-0000-00011", affected=(entry,))], _service("1.5"), [_kev("CVE-0000-00011")]
    )
    assert rows[0][:2] == ("kev_name_match", "low")


def test_an_unreadable_configuration_with_no_affected_list_is_not_used() -> None:
    rows, index = _run([_cve("CVE-0000-00012", unreadable=True)], _service("1.5"))
    assert rows == [] and index.records_without_usable_data == 1


def test_epss_high_needs_a_non_kev_match_of_at_least_medium_confidence() -> None:
    record = _cve("CVE-0000-00013", (_config(_m(_cpe("1.5"))),))
    rows, _ = _run([record], _service("1.5"), epss=[_epss("CVE-0000-00013", 0.4)])
    assert rows == [("epss_high", "high", "epss-high-v1")]
    low, _ = _run([record], _service("1.5"), epss=[_epss("CVE-0000-00013", 0.05)])
    assert low == []
    on_kev, _ = _run(
        [record], _service("1.5"), [_kev("CVE-0000-00013")], [_epss("CVE-0000-00013", 0.4)]
    )
    assert [r[0] for r in on_kev] == ["kev_version_match"]


def test_a_name_only_kev_match_needs_no_nvd_record_and_is_low() -> None:
    rows, _ = _run([], _service("1.5"), [_kev("CVE-0000-00014")])
    assert rows == [("kev_name_match", "low", "kev-name-match-v1")]


def test_closed_services_and_services_without_a_version_are_not_checked() -> None:
    record = _cve("CVE-0000-00015", (_config(_m(_cpe("1.5"))),))
    rows, _ = _run([record], _service("1.5", state="closed"), [_kev("CVE-0000-00015")])
    assert rows == []
    no_version = _service(cpes=("cpe:/a:examplevendor:exampled",))
    index = build_index([record], wanted_names([no_version]))
    result = match_asset(_asset(), [no_version], index, {}, {})
    assert result.findings == () and result.services_without_cpe == 1


def test_output_is_deterministic_and_evidence_never_carries_host_details() -> None:
    records = [
        _cve("CVE-0000-00016", (_config(_m(_cpe("1.5"))),)),
        _cve("CVE-0000-00017", (_config(_m(_cpe("1.5"))),)),
    ]
    kev = {k.cve_id: k for k in (_kev("CVE-0000-00016"), _kev("CVE-0000-00017"))}
    service = _service("1.5")
    wanted = wanted_names([service])
    first = match_asset(_asset(), [service], build_index(records, wanted), kev, {})
    second = match_asset(_asset(), [service], build_index(records[::-1], wanted), kev, {})
    assert first.findings == second.findings
    text = " ".join(e for f in first.findings for e in f.evidence)
    assert "192.0.2.10" not in text and "secret-host" not in text


def test_unsupported_updates_and_versions_never_widen_or_match() -> None:
    beta = _cve(
        "CVE-0000-00018", (_config(_m("cpe:2.3:a:examplevendor:exampled:1.0:beta:*:*:*:*:*:*")),)
    )
    rows, _ = _run([beta], _service("1.0"), [_kev("CVE-0000-00018")])
    assert all(r[0] != "kev_version_match" for r in rows)
    rc = _cve("CVE-0000-00019", (_config(_m(_cpe("1.0-rc1"))),))
    rows, _ = _run([rc], _service("1.0-rc1"), [_kev("CVE-0000-00019")])
    assert all(r[0] != "kev_version_match" for r in rows)


def test_a_negated_configuration_is_skipped() -> None:
    negated = NvdConfiguration(
        negate=True, nodes=(NvdConfigNode(operator="OR", matches=(_m(_cpe("1.5")),)),)
    )
    rows, _ = _run([_cve("CVE-0000-00020", (negated,))], _service("1.5"), [_kev("CVE-0000-00020")])
    assert all(r[0] != "kev_version_match" for r in rows)


def test_a_generator_of_services_still_gets_the_name_only_pass() -> None:
    service = _service("1.5")
    index = build_index([], wanted_names([service]))
    kev = [_kev("CVE-0000-00021")]
    result = match_asset(_asset(), (s for s in [service]), index, {}, {}, kev_name_index(kev))
    assert [f.category for f in result.findings] == ["kev_name_match"]
