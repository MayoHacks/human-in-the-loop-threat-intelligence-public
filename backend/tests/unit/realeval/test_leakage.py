"""The controls against the label reaching a feature (rule L1; ADR-0031 D3)."""

import json
from typing import Any

import pytest

from app.realeval.leakage import (
    DENIED_FIELDS,
    LeakageError,
    LeakStats,
    assert_features_clean,
    find_leaks,
    flatten_paths,
    scan_page,
    unexplained_leaks,
)
from app.realeval.records import FEATURE_FIELDS

KEV = frozenset({"CVE-0000-00001", "CVE-0000-00002", "CVE-0000-00003"})


def _cve(number: int, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": f"CVE-0000-{number:05d}",
        "published": "2023-05-02T10:00:00.000",
        "descriptions": [{"lang": "en", "value": "invented"}],
        "references": [{"url": "https://example.invalid/a", "tags": ["Vendor Advisory"]}],
    }
    body.update(extra)
    return body


def _page(*cves: dict[str, Any]) -> bytes:
    return json.dumps({"vulnerabilities": [{"cve": item} for item in cves]}).encode()


def _scan(*pages: bytes) -> LeakStats:
    stats = LeakStats()
    for page in pages:
        scan_page(page, KEV, stats)
    return stats


def test_the_denied_list_holds_the_four_cisa_fields() -> None:
    assert {
        "cisaExploitAdd",
        "cisaActionDue",
        "cisaRequiredAction",
        "cisaVulnerabilityName",
        "references[].tags[]=US Government Resource",
    } == DENIED_FIELDS


def test_no_feature_the_evaluation_defines_is_denied_or_names_a_kev_value() -> None:
    assert_features_clean(FEATURE_FIELDS)


@pytest.mark.parametrize(
    "name",
    [
        "cisaExploitAdd",
        "kev_date_added",
        "is_known_exploited",
        "date_added",
        "KEVMember",
        "cisa_due",
    ],
)
def test_a_feature_that_reads_the_label_is_refused(name: str) -> None:
    with pytest.raises(LeakageError, match="reads the label"):
        assert_features_clean(["cvss_v31_base_score", name])


def test_flatten_paths_lists_field_paths_without_values() -> None:
    paths = flatten_paths(_cve(1, cisaExploitAdd="2023-06-01"))
    assert {
        "id",
        "cisaExploitAdd",
        "descriptions",
        "descriptions[]",
        "descriptions[].lang",
    } <= paths
    assert "references[].tags" in paths
    assert not any("invented" in path for path in paths)  # no field value leaks into a path


def test_reference_tags_are_kept_as_values_because_a_tag_can_itself_be_a_marker() -> None:
    paths = flatten_paths({"references": [{"tags": ["Vendor Advisory", "Exploit"]}]})
    assert "references[].tags[]=Vendor Advisory" in paths and "references[].tags[]=Exploit" in paths


def test_a_leak_present_on_every_kev_cve_only_is_found_and_a_denied_one_is_explained() -> None:
    kev = [_cve(n, cisaExploitAdd="2023-06-01", newKevMarker=True) for n in (1, 2, 3)]
    other = [_cve(n) for n in range(10, 30)]
    stats = _scan(_page(*kev), _page(*other))
    leaks = {finding.path: finding for finding in find_leaks(stats)}
    assert leaks["cisaExploitAdd"].denied and leaks["cisaExploitAdd"].kev_fraction == 1.0
    assert leaks["cisaExploitAdd"].other_fraction == 0.0
    assert not leaks["newKevMarker"].denied  # a leaking field nobody had listed
    assert [finding.path for finding in unexplained_leaks(stats)] == ["newKevMarker"]


def test_a_planted_leaking_field_fails_the_scan_even_when_the_denied_list_is_untouched() -> None:
    kev = [_cve(n, somethingNew="x") for n in (1, 2, 3)]
    other = [_cve(n) for n in range(10, 30)]
    assert [f.path for f in unexplained_leaks(_scan(_page(*kev, *other)))] == ["somethingNew"]


def test_a_field_on_both_kinds_of_cve_is_not_a_leak() -> None:
    kev = [_cve(n, cvssX=1) for n in (1, 2, 3)]
    other = [_cve(n, cvssX=1) for n in range(10, 20)]
    assert unexplained_leaks(_scan(_page(*kev, *other))) == []


def test_a_reference_tag_found_only_on_kev_cves_is_a_leak() -> None:
    marked = {"references": [{"url": "https://e.invalid/x", "tags": ["Known Marker"]}]}
    kev = [_cve(n, **marked) for n in (1, 2, 3)]
    other = [_cve(n) for n in range(10, 30)]
    paths = [f.path for f in unexplained_leaks(_scan(_page(*kev, *other)))]
    assert "references[].tags[]=Known Marker" in paths


def test_the_thresholds_decide_what_counts() -> None:
    kev = [_cve(1, rare=1), _cve(2), _cve(3)]  # present on a third of the KEV CVEs only
    stats = _scan(_page(*kev, *[_cve(n) for n in range(10, 20)]))
    assert "rare" not in {f.path for f in find_leaks(stats)}
    assert "rare" in {f.path for f in find_leaks(stats, kev_min=0.3)}
    some_other = _scan(
        _page(*[_cve(n, w=1) for n in (1, 2, 3)], _cve(10, w=1), *[_cve(n) for n in range(11, 20)])
    )
    assert "w" not in {f.path for f in find_leaks(some_other)}  # 10 percent of the others have it


def test_a_cve_on_two_pages_is_counted_once_and_junk_is_skipped() -> None:
    page = _page(_cve(1, a=1), _cve(10))
    stats = _scan(page, page)
    assert stats.kev_total == 1 and stats.other_total == 1
    junk = json.dumps({"vulnerabilities": ["x", {"cve": 3}, {"cve": {"no_id": 1}}, {}]}).encode()
    scan_page(junk, KEV, stats)
    assert stats.kev_total == 1 and stats.other_total == 1


def test_with_no_kev_cves_in_the_scan_nothing_is_reported() -> None:
    stats = _scan(_page(*[_cve(n, x=1) for n in range(10, 20)]))
    assert find_leaks(stats) == []
    kev_only = _scan(_page(_cve(1, a=1), _cve(2, a=1)))
    assert find_leaks(kev_only, min_kev_cves=5) == []


def test_a_path_on_every_kev_cve_and_a_few_percent_of_the_others_is_still_a_leak() -> None:
    """The real "US Government Resource" tag: on every KEV CVE and about 3 percent of the others."""
    marker = {"references": [{"url": "https://e.invalid/x", "tags": ["Planted Marker"]}]}
    kev = [_cve(n, **marker) for n in (1, 2, 3)]
    other = [_cve(n, **marker) if n < 13 else _cve(n) for n in range(10, 110)]  # 3 of 100 carry it
    stats = _scan(_page(*kev, *other))
    by_path = {f.path: f for f in find_leaks(stats)}
    leak = by_path["references[].tags[]=Planted Marker"]
    assert leak.kev_fraction == 1.0 and 0.02 < leak.other_fraction < 0.04
    assert not leak.denied  # nobody had listed it, so the scan reports it as unexplained
    old_rule = {f.path for f in find_leaks(stats, ratio_min=float("inf"))}
    assert (
        "references[].tags[]=Planted Marker" not in old_rule
    )  # a 1 percent ceiling alone missed it


def test_a_common_path_is_not_a_leak_just_because_it_is_slightly_more_common_on_kev() -> None:
    kev = [_cve(n, common=1) for n in (1, 2, 3)]
    other = [_cve(n, common=1) if n % 10 else _cve(n) for n in range(10, 110)]  # 90 percent
    assert unexplained_leaks(_scan(_page(*kev, *other))) == []


def test_the_us_government_resource_tag_is_denied_so_the_real_scan_explains_it() -> None:
    tag = {"references": [{"url": "https://e.invalid/x", "tags": ["US Government Resource"]}]}
    kev = [_cve(n, **tag) for n in (1, 2, 3)]
    other = [_cve(n, **tag) if n < 13 else _cve(n) for n in range(10, 110)]
    stats = _scan(_page(*kev, *other))
    assert [f.path for f in find_leaks(stats) if f.denied] == [
        "references[].tags[]=US Government Resource"
    ]
    assert unexplained_leaks(stats) == []
