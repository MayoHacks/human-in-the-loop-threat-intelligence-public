"""The NVD configuration tree and the CVE-record affected list (18D-3a): structure is preserved, a
bad configuration never changes the record counts, and the caps hold."""

import json
from pathlib import Path
from typing import Any

import pytest

from app.publicdata import nvd
from app.publicdata.nvd import ParsedNvd, parse_nvd_page
from app.publicdata.records import NvdAffectedVersion, NvdCveRecord

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "publicdata"
HASH = "a" * 64


def _parse() -> ParsedNvd:
    data = (FIX / "nvd_configurations_format_fixture.json").read_bytes()
    return parse_nvd_page(data, snapshot_sha256=HASH)


def _by_id() -> dict[str, NvdCveRecord]:
    return {record.cve_id: record for record in _parse().records}


def test_every_record_is_kept_and_nothing_is_dropped() -> None:
    parsed = _parse()
    assert [r.cve_id for r in parsed.records] == [f"CVE-0000-0010{i}" for i in range(1, 6)]
    assert parsed.dropped_reasons == ()  # derived data never adds a drop reason


def test_an_or_configuration_keeps_every_version_bound() -> None:
    (config,) = _by_id()["CVE-0000-00101"].configurations
    (node,) = config.nodes
    assert config.operator is None and node.operator == "OR" and node.negate is False
    exact, ranged, other = node.matches
    assert exact.criteria.endswith("1.2.3:*:*:*:*:*:*:*") and exact.vulnerable is True
    assert exact.match_criteria_id == "00000000-0000-0000-0000-000000000001"
    assert (ranged.version_start_including, ranged.version_end_excluding) == ("2.0", "2.5")
    assert (other.version_start_excluding, other.version_end_including) == ("3.0", "3.4")
    assert ranged.version_start_excluding is None and other.version_end_excluding is None


def test_an_and_configuration_keeps_the_platform_and_the_negated_node() -> None:
    (config,) = _by_id()["CVE-0000-00102"].configurations
    assert config.operator == "AND" and len(config.nodes) == 3
    app_node, platform_node, negated_node = config.nodes
    assert app_node.matches[0].vulnerable is True
    assert (
        platform_node.matches[0].vulnerable is False
    )  # a platform condition, not a vulnerable part
    assert negated_node.negate is True


def test_the_affected_list_is_flattened_and_skips_unusable_entries() -> None:
    record = _by_id()["CVE-0000-00103"]
    assert record.configurations == () and record.vuln_status == "Deferred"
    (entry,) = record.affected  # the vendor and product "n/a" entry is skipped as unusable
    assert (entry.vendor, entry.product, entry.default_status) == (
        "Example Vendor",
        "Example Product",
        "unaffected",
    )
    first, unaffected, na = entry.versions
    assert (first.version, first.less_than, first.version_type, first.status) == (
        "1.0.0",
        "1.4.2",
        "semver",
        "affected",
    )
    assert unaffected.status == "unaffected" and na.version == "n/a"


def test_a_rejected_record_is_kept_with_its_status() -> None:
    assert _by_id()["CVE-0000-00104"].vuln_status == "Rejected"


def test_an_unreadable_configuration_keeps_the_record_and_flags_it() -> None:
    record = _by_id()["CVE-0000-00105"]
    assert record.configurations == () and record.configurations_unreadable is True
    assert record.affected_unreadable is False


def test_a_hostile_shape_never_raises_and_never_drops_the_record() -> None:
    doc = json.loads((FIX / "nvd_configurations_format_fixture.json").read_text("utf-8"))
    cve = doc["vulnerabilities"][0]["cve"]
    cve["configurations"] = "not a list"
    cve["affected"] = [{"affectedData": [{"vendor": "v", "product": "p", "versions": 7}]}]
    parsed = parse_nvd_page(json.dumps(doc).encode(), snapshot_sha256=HASH)
    record = next(r for r in parsed.records if r.cve_id == "CVE-0000-00101")
    assert record.configurations_unreadable and record.affected_unreadable
    assert parsed.dropped_reasons == ()


def test_the_size_caps_flag_a_record_instead_of_dropping_or_exhausting_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(nvd, "MAX_CPE_MATCHES_PER_RECORD", 2)
    monkeypatch.setattr(nvd, "MAX_AFFECTED_VERSIONS_PER_RECORD", 1)
    records = _by_id()
    assert records["CVE-0000-00101"].configurations_unreadable is True  # three matches, cap two
    assert records["CVE-0000-00101"].configurations == ()
    assert records["CVE-0000-00103"].affected_unreadable is True  # three versions, cap one
    assert records["CVE-0000-00102"].configurations_unreadable is True  # also three matches
    assert records["CVE-0000-00104"].configurations_unreadable is False  # none to cap


def test_an_oversized_list_is_refused_before_any_model_is_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review finding: the caps must bound the work, not just the result."""
    built: list[int] = []
    real_match = nvd._cpe_match

    def counting_match(raw: Any) -> Any:
        built.append(1)
        return real_match(raw)

    def counting_version(**kwargs: Any) -> Any:
        built.append(1)
        return NvdAffectedVersion(**kwargs)

    monkeypatch.setattr(nvd, "_cpe_match", counting_match)
    monkeypatch.setattr("app.publicdata.nvd.NvdAffectedVersion", counting_version)
    monkeypatch.setattr(nvd, "MAX_CPE_MATCHES_PER_RECORD", 100)
    monkeypatch.setattr(nvd, "MAX_AFFECTED_VERSIONS_PER_RECORD", 100)
    huge_match = {"vulnerable": True, "criteria": "cpe:2.3:a:v:p:1:*:*:*:*:*:*:*"}
    doc = json.loads((FIX / "nvd_configurations_format_fixture.json").read_text("utf-8"))
    doc["vulnerabilities"] = doc["vulnerabilities"][:1]
    cve = doc["vulnerabilities"][0]["cve"]
    cve["configurations"] = [{"nodes": [{"cpeMatch": [huge_match] * 50_000}]}]
    cve["affected"] = [
        {"affectedData": [{"vendor": "v", "product": "p", "versions": [{"version": "1"}] * 50_000}]}
    ]

    parsed = parse_nvd_page(json.dumps(doc).encode(), snapshot_sha256=HASH)

    (record,) = parsed.records
    assert record.configurations_unreadable and record.affected_unreadable
    assert built == []  # nothing was constructed for the oversized lists
    assert parsed.dropped_reasons == ()
