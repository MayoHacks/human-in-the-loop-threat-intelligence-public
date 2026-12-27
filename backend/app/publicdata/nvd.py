"""NVD CVE API 2.0 page parser (ADR-0029 D2).

Reads one response page (``{"vulnerabilities": [{"cve": {...}}, ...]}``) and keeps a normalized,
**derived** summary of each CVE: id, dates, status, the English description, the CVSS v3.1 base
score and severity when present, CWE ids, and reference URLs (references are never fetched). The
raw page stays unmodified in the snapshot and is the only NVD content; these records are not
presented as NVD's (``docs/real-data-sources.md``, rule 2).

A page whose shape is wrong is refused. An individual record that is malformed is **dropped** and
counted with a fixed reason identifier (never its content), because NVD records vary in age and
completeness and one odd record should not discard a page.
"""

import re
from dataclasses import dataclass
from typing import Any

from app.publicdata._common import ParseLimits, check_count, load_json, parse_utc
from app.publicdata.errors import InvalidSnapshotError, PublicDataError
from app.publicdata.records import (
    CVE_ID_PATTERN,
    LICENSE_IDS,
    NvdAffectedEntry,
    NvdAffectedVersion,
    NvdConfigNode,
    NvdConfiguration,
    NvdCpeMatch,
    NvdCveRecord,
)

SOURCE = "nvd_cve"
_CVE = re.compile(CVE_ID_PATTERN)

MAX_CPE_MATCHES_PER_RECORD = 5000
MAX_AFFECTED_VERSIONS_PER_RECORD = 5000
"""Caps on the derived configuration and affected data of one record. A record over a cap keeps its
other fields and is flagged unreadable for that data, so a hostile or odd record cannot exhaust
memory
and the manifest's record counts never depend on this derived view."""


@dataclass(frozen=True)
class ParsedNvd:
    records: tuple[NvdCveRecord, ...]
    dropped_reasons: tuple[str, ...]
    total_results: int | None


def _items(obj: dict[str, Any], key: str) -> list[Any]:
    """A collection field: absent or null is empty, a list is itself, anything else is a malformed
    record (the caller drops it with a fixed reason)."""
    value = obj.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise InvalidSnapshotError(SOURCE, f"bad_{key}")
    return value


def _english_description(cve: dict[str, Any]) -> str | None:
    for item in _items(cve, "descriptions"):
        if not isinstance(item, dict) or item.get("lang") != "en":
            continue
        value = item.get("value")
        if isinstance(value, str):
            return value
    return None


def _cvss_v31(cve: dict[str, Any]) -> tuple[float | None, str | None]:
    metrics = cve.get("metrics")
    if metrics is None:
        return None, None
    if not isinstance(metrics, dict):
        raise InvalidSnapshotError(SOURCE, "bad_metrics")
    for item in _items(metrics, "cvssMetricV31"):
        data = item.get("cvssData") if isinstance(item, dict) else None
        if isinstance(data, dict) and isinstance(data.get("baseScore"), (int, float)):
            severity = data.get("baseSeverity")
            return float(data["baseScore"]), severity if isinstance(severity, str) else None
    return None, None


def _cwes(cve: dict[str, Any]) -> tuple[str, ...]:
    found: list[str] = []
    for weakness in _items(cve, "weaknesses"):
        if not isinstance(weakness, dict):
            continue
        for desc in _items(weakness, "description"):
            value = desc.get("value") if isinstance(desc, dict) else None
            if isinstance(value, str) and value not in found:
                found.append(value)
    return tuple(found)


def _references(cve: dict[str, Any]) -> tuple[str, ...]:
    urls: list[str] = []
    for ref in _items(cve, "references"):
        url = ref.get("url") if isinstance(ref, dict) else None
        if isinstance(url, str) and url.startswith(("http://", "https://")) and url not in urls:
            urls.append(url)
    return tuple(urls)


def _opt(obj: dict[str, Any], key: str) -> str | None:
    value = obj.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidSnapshotError(SOURCE, f"bad_{key}")
    return value or None


def _cpe_match(raw: Any) -> NvdCpeMatch:
    if not isinstance(raw, dict):
        raise InvalidSnapshotError(SOURCE, "bad_cpeMatch")
    criteria = raw.get("criteria")
    vulnerable = raw.get("vulnerable")
    if not isinstance(criteria, str) or not criteria.startswith("cpe:2.3:"):
        raise InvalidSnapshotError(SOURCE, "bad_criteria")
    if not isinstance(vulnerable, bool):
        raise InvalidSnapshotError(SOURCE, "bad_vulnerable")
    return NvdCpeMatch(
        criteria=criteria,
        vulnerable=vulnerable,
        match_criteria_id=_opt(raw, "matchCriteriaId"),
        version_start_including=_opt(raw, "versionStartIncluding"),
        version_start_excluding=_opt(raw, "versionStartExcluding"),
        version_end_including=_opt(raw, "versionEndIncluding"),
        version_end_excluding=_opt(raw, "versionEndExcluding"),
    )


def _configurations(cve: dict[str, Any]) -> tuple[NvdConfiguration, ...]:
    """The configuration tree with its operators and negation kept. Raises ``InvalidSnapshotError``
    when the value is not in the published shape or is over the size cap."""
    result: list[NvdConfiguration] = []
    budget = MAX_CPE_MATCHES_PER_RECORD
    raw_configs = _items(cve, "configurations")
    # Every collection's length is checked against the remaining budget BEFORE any model is built,
    # so an oversized list is refused at the cost of ``len`` and never amplified into objects.
    if len(raw_configs) > budget:
        raise InvalidSnapshotError(SOURCE, "too_many_matches")
    for raw_config in raw_configs:
        if not isinstance(raw_config, dict):
            raise InvalidSnapshotError(SOURCE, "bad_configuration")
        raw_nodes = _items(raw_config, "nodes")
        if len(raw_nodes) > budget:
            raise InvalidSnapshotError(SOURCE, "too_many_matches")
        nodes: list[NvdConfigNode] = []
        for raw_node in raw_nodes:
            if not isinstance(raw_node, dict):
                raise InvalidSnapshotError(SOURCE, "bad_node")
            raw_matches = _items(raw_node, "cpeMatch")
            if len(raw_matches) > budget:
                raise InvalidSnapshotError(SOURCE, "too_many_matches")
            budget -= len(raw_matches) + 1  # each node also spends one unit
            matches = tuple(_cpe_match(item) for item in raw_matches)
            nodes.append(
                NvdConfigNode(
                    operator=_opt(raw_node, "operator"),
                    negate=raw_node.get("negate") is True,
                    matches=matches,
                )
            )
        result.append(
            NvdConfiguration(
                operator=_opt(raw_config, "operator"),
                negate=raw_config.get("negate") is True,
                nodes=tuple(nodes),
            )
        )
    return tuple(result)


def _affected(cve: dict[str, Any]) -> tuple[NvdAffectedEntry, ...]:
    """CNA-supplied affected data, flattened across sources. Entries with no vendor or product text
    (or the placeholder ``n/a``) are skipped; a malformed shape raises ``InvalidSnapshotError``."""
    result: list[NvdAffectedEntry] = []
    budget = MAX_AFFECTED_VERSIONS_PER_RECORD
    raw_blocks = _items(cve, "affected")
    if len(raw_blocks) > budget:
        raise InvalidSnapshotError(SOURCE, "too_many_versions")
    for source_block in raw_blocks:
        if not isinstance(source_block, dict):
            raise InvalidSnapshotError(SOURCE, "bad_affected")
        source = _opt(source_block, "source")
        raw_entries = _items(source_block, "affectedData")
        if len(raw_entries) > budget:
            raise InvalidSnapshotError(SOURCE, "too_many_versions")
        for entry in raw_entries:
            if not isinstance(entry, dict):
                raise InvalidSnapshotError(SOURCE, "bad_affectedData")
            vendor, product = _opt(entry, "vendor"), _opt(entry, "product")
            raw_versions = _items(entry, "versions")
            if len(raw_versions) > budget:
                raise InvalidSnapshotError(SOURCE, "too_many_versions")
            budget -= len(raw_versions) + 1  # each entry also spends one unit
            versions: list[NvdAffectedVersion] = []
            for item in raw_versions:
                if not isinstance(item, dict):
                    raise InvalidSnapshotError(SOURCE, "bad_version")
                version = _opt(item, "version")
                if version is None:
                    continue
                versions.append(
                    NvdAffectedVersion(
                        version=version,
                        less_than=_opt(item, "lessThan"),
                        less_than_or_equal=_opt(item, "lessThanOrEqual"),
                        version_type=_opt(item, "versionType"),
                        status=_opt(item, "status"),
                    )
                )
            if vendor and product and vendor.lower() != "n/a" and product.lower() != "n/a":
                result.append(
                    NvdAffectedEntry(
                        source=source,
                        vendor=vendor,
                        product=product,
                        default_status=_opt(entry, "defaultStatus"),
                        versions=tuple(versions),
                    )
                )
    return tuple(result)


def _record(raw: Any, snapshot_sha256: str) -> NvdCveRecord:
    cve = raw.get("cve") if isinstance(raw, dict) else None
    if not isinstance(cve, dict):
        raise InvalidSnapshotError(SOURCE, "record_not_object")
    cve_id = cve.get("id")
    if not isinstance(cve_id, str) or _CVE.match(cve_id) is None:
        raise InvalidSnapshotError(SOURCE, "bad_id")
    published = cve.get("published")
    modified = cve.get("lastModified")
    if not isinstance(published, str) or not isinstance(modified, str):
        raise InvalidSnapshotError(SOURCE, "bad_dates")
    score, severity = _cvss_v31(cve)
    status = cve.get("vulnStatus")
    configurations: tuple[NvdConfiguration, ...] = ()
    configurations_unreadable = False
    try:
        configurations = _configurations(cve)
    except (InvalidSnapshotError, ValueError, TypeError):
        configurations_unreadable = True
    affected: tuple[NvdAffectedEntry, ...] = ()
    affected_unreadable = False
    try:
        affected = _affected(cve)
    except (InvalidSnapshotError, ValueError, TypeError):
        affected_unreadable = True
    return NvdCveRecord(
        snapshot_sha256=snapshot_sha256,
        license_id=LICENSE_IDS[SOURCE],
        cve_id=cve_id,
        published=parse_utc(published, SOURCE, "bad_published"),
        last_modified=parse_utc(modified, SOURCE, "bad_lastModified"),
        vuln_status=status if isinstance(status, str) else None,
        description_en=_english_description(cve),
        cvss_v31_base_score=score,
        cvss_v31_severity=severity,
        cwes=_cwes(cve),
        reference_urls=_references(cve),
        configurations=configurations,
        affected=affected,
        configurations_unreadable=configurations_unreadable,
        affected_unreadable=affected_unreadable,
    )


def parse_nvd_page(
    data: bytes, *, snapshot_sha256: str, limits: ParseLimits | None = None
) -> ParsedNvd:
    """Parse one NVD API 2.0 page. Raises ``PublicDataError`` if the page's shape is wrong."""
    limits = limits or ParseLimits(max_records=10_000)
    doc = load_json(data, SOURCE, limits)
    if not isinstance(doc, dict) or not isinstance(doc.get("vulnerabilities"), list):
        raise InvalidSnapshotError(SOURCE, "bad_vulnerabilities")
    items = doc["vulnerabilities"]
    check_count(len(items), limits)
    total = doc.get("totalResults")
    records: list[NvdCveRecord] = []
    dropped: list[str] = []
    for raw in items:
        try:
            records.append(_record(raw, snapshot_sha256))
        except InvalidSnapshotError as exc:
            dropped.append(exc.reason)
        except (PublicDataError, ValueError, TypeError, AttributeError):
            dropped.append("invalid_record")
    seen: set[str] = set()
    unique: list[NvdCveRecord] = []
    for rec in records:
        if rec.cve_id in seen:
            dropped.append("duplicate_id")
            continue
        seen.add(rec.cve_id)
        unique.append(rec)
    return ParsedNvd(
        records=tuple(unique),
        dropped_reasons=tuple(dropped),
        total_results=total if isinstance(total, int) and not isinstance(total, bool) else None,
    )
