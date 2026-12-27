"""The composed 18D assessment (18D-4). Synthetic data only."""

from datetime import date

from app.netobs.assess.compose import assess_with_rules
from app.netobs.assess.matching import build_index, kev_name_index, wanted_names
from app.netobs.assess.records import SnapshotDates
from app.netobs.records import ImportedObservations

from .factories import HASH_B, imported, svc
from .test_matching import _config, _cpe, _cve, _epss, _kev, _m

A, B = "192.0.2.10", "192.0.2.20"
DATES = SnapshotDates(kev=date(2026, 11, 1), nvd=date(2026, 11, 2), epss=date(2026, 11, 3))


def _current(version: str = "1.5") -> ImportedObservations:
    return imported(
        [A, B],
        [
            svc(
                A,
                "tcp",
                8080,
                name="http",
                product="ExampleD",
                version=version,
                cpes=(_cpe(version),),
            ),
            svc(A, "tcp", 23, name="telnet"),
            svc(B, "tcp", 9999, name="unknown"),
        ],
        sha=HASH_B,
    )


def test_device_type_and_legacy_findings_are_attached_without_public_data() -> None:
    result = assess_with_rules(_current(), None)
    by_address = {item.address: item for item in result.assessments}
    legacy = [f for f in by_address[A].findings if f.category == "legacy_service"]
    assert len(legacy) == 1 and legacy[0].rule == "legacy-services-v1"
    assert "service:telnet" in legacy[0].evidence
    assert by_address[A].device_type is not None
    missing = {"baseline", "kev_snapshot", "nvd_snapshot", "epss_snapshot"}
    assert missing <= set(result.inputs_missing)
    assert result.coverage == {}
    assert all("bad" not in item.statuses for item in result.assessments)


def test_a_version_aware_kev_match_sets_bad_and_records_coverage() -> None:
    record = _cve("CVE-0000-00030", (_config(_m(_cpe("1.5"))),))
    result = assess_with_rules(
        _current(),
        None,
        snapshots=DATES,
        nvd_records=iter([record]),
        kev=[_kev("CVE-0000-00030")],
    )
    first = next(item for item in result.assessments if item.address == A)
    assert first.display_status == "bad"
    assert any(f.category == "kev_version_match" for f in first.findings)
    assert result.coverage["services_checked"] == 1
    assert result.coverage["nvd_records_read"] == 1
    assert result.rule_versions["kev-version-match"] == "kev-version-match-v1"
    assert "kev_snapshot" not in result.inputs_missing


def test_a_name_only_match_never_sets_bad() -> None:
    result = assess_with_rules(
        _current(),
        None,
        snapshots=DATES,
        nvd_records=iter([]),
        kev=[_kev("CVE-0000-00031")],
    )
    first = next(item for item in result.assessments if item.address == A)
    assert "bad" not in first.statuses
    others = [f.category for f in first.findings if f.category != "legacy_service"]
    assert others == ["kev_name_match"]


def test_the_matcher_does_not_run_when_kev_or_nvd_is_missing() -> None:
    record = _cve("CVE-0000-00032", (_config(_m(_cpe("1.5"))),))
    only_nvd = assess_with_rules(
        _current(), None, snapshots=SnapshotDates(nvd=DATES.nvd), nvd_records=iter([record])
    )
    only_kev = assess_with_rules(
        _current(), None, snapshots=SnapshotDates(kev=DATES.kev), kev=[_kev("CVE-0000-00032")]
    )
    for result in (only_nvd, only_kev):
        assert result.coverage == {}
        assert all(f.category == "legacy_service" for i in result.assessments for f in i.findings)


def test_the_result_is_deterministic() -> None:
    record = _cve("CVE-0000-00033", (_config(_m(_cpe("1.5"))),))
    runs = [
        assess_with_rules(
            _current(),
            None,
            snapshots=DATES,
            nvd_records=iter([record]),
            kev=[_kev("CVE-0000-00033")],
        )
        for _ in range(2)
    ]
    assert runs[0] == runs[1]


def test_optional_prebuilt_inputs_preserve_the_composed_assessment() -> None:
    record = _cve("CVE-0000-00034", (_config(_m(_cpe("1.5"))),))
    kev = [_kev("CVE-0000-00034")]
    epss = [_epss("CVE-0000-00035", 0.5)]
    current = _current()
    ordinary = assess_with_rules(
        current,
        None,
        snapshots=DATES,
        nvd_records=iter([record]),
        kev=kev,
        epss=epss,
    )
    prebuilt = assess_with_rules(
        current,
        None,
        snapshots=DATES,
        kev=kev,
        epss=epss,
        nvd_index=build_index((record,), wanted_names(current.services)),
        prebuilt_kev_names=kev_name_index(kev),
    )

    assert prebuilt == ordinary
