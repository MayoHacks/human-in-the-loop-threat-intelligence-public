"""The version-aware match of scanned services to known-exploited and high-EPSS CVEs (18D-3b).

Implements the method of ``docs/phase-18/18d-implementation-note.md``, section 4, as pure
functions over parsed public-dataset records (``app.publicdata.records`` only; nothing is
loaded or fetched here):

1. **The index.** ``build_index`` streams NVD records and keeps only the vulnerable software
   entries for the (vendor, product) pairs a scan actually has, so memory stays small however
   large the NVD snapshot is. A Rejected record is skipped. A record's configurations are used
   when they are readable; otherwise its CVE-record ``affected`` list is the fallback (always
   low confidence).
2. **The match.** A service needs a usable CPE with a version; a product string alone is never
   mapped to a vendor by guesswork. The version must lie in the entry's range by a conservative
   comparison; a version that cannot be ordered is "not comparable", never a match.
3. **Confidence.** Exact version or a two-sided range is high; a one-sided bound is medium; an
   unbounded "all versions" entry or an affected-list match is low. A match inside an AND
   configuration (or beside non-vulnerable platform entries) is capped at medium, and so is a
   service that was not identified by probing with Nmap confidence 8 or more.
4. **Categories.** KEV plus a configuration match of at least medium confidence is a
   ``kev_version_match`` (the only thing that sets Bad). A lower-confidence KEV match, or a
   name-only match on vendor and product, is ``kev_name_match`` (a possible match, version not
   checked; it never sets Bad). A non-KEV match of at least medium confidence whose EPSS score
   is at or above the threshold is ``epss_high`` (a category, never a status).

Nothing here says "vulnerable": every finding is a possible match with its evidence.
"""

import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.netobs.assess.cpe import Cpe, compare_versions, in_version_range, parse_cpe, parse_version
from app.netobs.assess.records import Confidence, Finding
from app.netobs.records import Asset, ServiceObservation
from app.publicdata.records import EpssScore, KevEntry, NvdCveRecord

KEV_VERSION_RULE = "kev-version-match-v1"
KEV_LOW_RULE = "kev-low-confidence-match-v1"
KEV_NAME_RULE = "kev-name-match-v1"
EPSS_HIGH_RULE = "epss-high-v1"
EPSS_HIGH_THRESHOLD = 0.10

type NameKey = tuple[str, str]
Source = Literal["configuration", "affected"]
Kind = Literal["exact", "range", "all"]

_RANK: dict[Confidence, int] = {"low": 0, "medium": 1, "high": 2}
_ACCEPTED_VERSION_TYPES = frozenset({None, "semver", "custom"})
_SAFE = re.compile(r"^[a-z0-9._+~-]{1,40}$")
_NAME_SEPARATORS = re.compile(r"[\s\-]+")


def normalize_name(value: str) -> str:
    """Names compare case-insensitively; spaces and hyphens become underscores."""
    return _NAME_SEPARATORS.sub("_", value.strip().lower())


def _lower_of(first: Confidence, second: Confidence) -> Confidence:
    return first if _RANK[first] <= _RANK[second] else second


@dataclass(frozen=True)
class IndexedMatch:
    """One vulnerable software entry for a CVE, reduced to what the match needs."""

    cve_id: str
    source: Source
    kind: Kind
    part: str | None
    exact_version: str | None = None
    start_including: str | None = None
    start_excluding: str | None = None
    end_including: str | None = None
    end_excluding: str | None = None
    platform_unverified: bool = False

    @property
    def two_sided(self) -> bool:
        return bool(self.start_including or self.start_excluding) and bool(
            self.end_including or self.end_excluding
        )

    def describe(self) -> str:
        if self.kind == "exact":
            return f"match:exact:{self.exact_version}"
        if self.kind == "all":
            return "match:all-versions"
        bounds: list[str] = []
        if self.start_including:
            bounds.append(f">={self.start_including}")
        if self.start_excluding:
            bounds.append(f">{self.start_excluding}")
        if self.end_including:
            bounds.append(f"<={self.end_including}")
        if self.end_excluding:
            bounds.append(f"<{self.end_excluding}")
        return "match:range:" + ",".join(bounds)


@dataclass
class CpeIndex:
    """Vulnerable software entries for the wanted (vendor, product) pairs only."""

    wanted: frozenset[NameKey]
    entries: dict[NameKey, list[IndexedMatch]] = field(default_factory=lambda: defaultdict(list))
    records_seen: int = 0
    records_skipped_rejected: int = 0
    records_without_usable_data: int = 0

    def lookup(self, vendor: str, product: str) -> Sequence[IndexedMatch]:
        return self.entries.get((vendor, product), ())


def wanted_names(services: Iterable[ServiceObservation]) -> frozenset[NameKey]:
    """The (vendor, product) pairs of every usable service CPE, to bound what the index keeps."""
    names: set[NameKey] = set()
    for service in services:
        for text in service.cpes:
            cpe = parse_cpe(text)
            if cpe is not None:
                names.add((normalize_name(cpe.vendor), normalize_name(cpe.product)))
    return frozenset(names)


def configuration_matches(record: NvdCveRecord, index: CpeIndex) -> int:
    added = 0
    for configuration in record.configurations:
        if configuration.negate:
            continue
        unverified = configuration.operator == "AND" or any(
            not match.vulnerable for node in configuration.nodes for match in node.matches
        )
        for node in configuration.nodes:
            if node.negate:
                continue
            for entry in node.matches:
                if not entry.vulnerable:
                    continue
                cpe = parse_cpe(entry.criteria)
                if cpe is None or cpe.version == "-":
                    continue
                key = (normalize_name(cpe.vendor), normalize_name(cpe.product))
                if key not in index.wanted:
                    continue
                bounds = (
                    entry.version_start_including,
                    entry.version_start_excluding,
                    entry.version_end_including,
                    entry.version_end_excluding,
                )
                if cpe.version is not None:
                    kind: Kind = "exact"
                elif any(bounds):
                    kind = "range"
                else:
                    kind = "all"
                index.entries[key].append(
                    IndexedMatch(
                        cve_id=record.cve_id,
                        source="configuration",
                        kind=kind,
                        part=cpe.part,
                        exact_version=cpe.version,
                        start_including=entry.version_start_including,
                        start_excluding=entry.version_start_excluding,
                        end_including=entry.version_end_including,
                        end_excluding=entry.version_end_excluding,
                        platform_unverified=unverified,
                    )
                )
                added += 1
    return added


def affected_matches(record: NvdCveRecord, index: CpeIndex) -> int:
    added = 0
    for entry in record.affected:
        key = (normalize_name(entry.vendor), normalize_name(entry.product))
        if key not in index.wanted:
            continue
        for version in entry.versions:
            if version.status != "affected" or version.version_type not in _ACCEPTED_VERSION_TYPES:
                continue
            if parse_version(version.version) is None:
                continue
            if version.less_than or version.less_than_or_equal:
                lower = (
                    None if parse_version(version.version) == ((0,), 0, "", 0) else version.version
                )
                index.entries[key].append(
                    IndexedMatch(
                        cve_id=record.cve_id,
                        source="affected",
                        kind="range",
                        part=None,
                        start_including=lower,
                        end_excluding=version.less_than,
                        end_including=version.less_than_or_equal,
                    )
                )
            else:
                index.entries[key].append(
                    IndexedMatch(
                        cve_id=record.cve_id,
                        source="affected",
                        kind="exact",
                        part=None,
                        exact_version=version.version,
                    )
                )
            added += 1
    return added


def build_index(records: Iterable[NvdCveRecord], wanted: Collection[NameKey]) -> CpeIndex:
    """Streams ``records`` and keeps only the entries for ``wanted`` names (pass a generator
    over every page's records so no page is held in memory longer than it is read)."""
    index = CpeIndex(wanted=frozenset(wanted))
    for record in records:
        index.records_seen += 1
        if record.vuln_status == "Rejected":
            index.records_skipped_rejected += 1
            continue
        usable_configurations = bool(record.configurations) and not record.configurations_unreadable
        if usable_configurations:
            added = configuration_matches(record, index)
        elif record.affected and not record.affected_unreadable:
            added = affected_matches(record, index)
        else:
            index.records_without_usable_data += 1
            continue
        del added
    return index


def kev_name_index(kev: Iterable[KevEntry]) -> dict[NameKey, tuple[str, ...]]:
    """KEV CVE ids by normalized (vendorProject, product), for the name-only category."""
    names: dict[NameKey, list[str]] = defaultdict(list)
    for entry in kev:
        names[(normalize_name(entry.vendor_project), normalize_name(entry.product))].append(
            entry.cve_id
        )
    return {key: tuple(sorted(ids)) for key, ids in names.items()}


def _safe(value: str | None) -> str | None:
    return value if value is not None and _SAFE.match(value) else None


def _verdict(match: IndexedMatch, service_cpe: Cpe) -> bool | None:
    """True for a match, False for no match, None when the version is not comparable."""
    if match.part is not None and match.part != service_cpe.part:
        return False
    version = service_cpe.version
    if version is None or version == "-":
        return False
    if match.kind == "all":
        return True
    if match.kind == "exact":
        assert match.exact_version is not None
        order = compare_versions(version, match.exact_version)
        return None if order is None else order == 0
    return in_version_range(
        version,
        start_including=match.start_including,
        start_excluding=match.start_excluding,
        end_including=match.end_including,
        end_excluding=match.end_excluding,
    )


def _confidence(match: IndexedMatch, service: ServiceObservation) -> Confidence:
    if match.source == "affected" or match.kind == "all":
        return "low"
    base: Confidence = "high" if match.kind == "exact" or match.two_sided else "medium"
    if match.platform_unverified:
        base = _lower_of(base, "medium")
    probed = (
        service.identification_method == "probed" and (service.identification_confidence or 0) >= 8
    )
    if not probed:
        base = _lower_of(base, "medium")
    return base


@dataclass(frozen=True)
class AssetMatches:
    findings: tuple[Finding, ...]
    services_checked: int
    services_without_cpe: int
    not_comparable: int
    """How many (service, CVE) pairs had a vendor and product match but a version that could not be
    ordered: reported as "version not checked", never as a match."""


def match_asset(
    asset: Asset,
    services: Iterable[ServiceObservation],
    index: CpeIndex,
    kev: Mapping[str, KevEntry],
    epss: Mapping[str, EpssScore],
    kev_names: Mapping[NameKey, Sequence[str]] | None = None,
    *,
    epss_threshold: float = EPSS_HIGH_THRESHOLD,
) -> AssetMatches:
    """The vulnerability findings for one asset from its open services."""
    services = tuple(services)  # two passes below; a generator must not be exhausted by the first
    best: dict[tuple[str, str], Finding] = {}
    version_matched_cves: set[str] = set()
    checked = without_cpe = not_comparable = 0

    def keep(key: tuple[str, str], finding: Finding) -> None:
        current = best.get(key)
        if current is None or _RANK[finding.confidence] > _RANK[current.confidence]:
            best[key] = finding

    for service in services:
        if service.asset_id != asset.asset_id or service.state != "open":
            continue
        cpes = [c for c in (parse_cpe(t) for t in service.cpes) if c is not None]
        usable = [c for c in cpes if c.version not in (None, "-")]
        if not usable:
            without_cpe += 1
        else:
            checked += 1
        for cpe in usable:
            key_name = (normalize_name(cpe.vendor), normalize_name(cpe.product))
            for match in index.lookup(*key_name):
                verdict = _verdict(match, cpe)
                if verdict is None:
                    not_comparable += 1
                    continue
                if not verdict:
                    continue
                confidence = _confidence(match, service)
                cve = match.cve_id
                evidence = [
                    f"cve:{cve}",
                    f"service:{service.protocol}/{service.port}",
                    match.describe(),
                ]
                version = _safe(cpe.version)
                if version is not None:
                    evidence.append(f"service-version:{version}")
                evidence.append(
                    "source:nvd-configuration"
                    if match.source == "configuration"
                    else "source:cve-affected-list"
                )
                if match.platform_unverified:
                    evidence.append("platform-condition-not-verified")
                kev_entry = kev.get(cve)
                score = epss.get(cve)
                if kev_entry is not None:
                    evidence.append(f"kev-date-added:{kev_entry.date_added.isoformat()}")
                    strong = (
                        match.source == "configuration" and _RANK[confidence] >= _RANK["medium"]
                    )
                    if strong:
                        version_matched_cves.add(cve)
                        keep(
                            ("kev_version_match", cve),
                            Finding(
                                category="kev_version_match",
                                rule=KEV_VERSION_RULE,
                                confidence=confidence,
                                evidence=tuple(evidence),
                            ),
                        )
                    else:
                        keep(
                            ("kev_name_match", cve),
                            Finding(
                                category="kev_name_match",
                                rule=KEV_LOW_RULE,
                                confidence="low",
                                evidence=tuple(evidence),
                            ),
                        )
                elif (
                    score is not None
                    and score.epss >= epss_threshold
                    and match.source == "configuration"
                    and _RANK[confidence] >= _RANK["medium"]
                ):
                    when = score.score_date.isoformat() if score.score_date else "unknown"
                    model = _safe(score.model_version) or "unknown"
                    evidence.append(f"epss:{score.epss:.3f} date:{when} model:{model}")
                    keep(
                        ("epss_high", cve),
                        Finding(
                            category="epss_high",
                            rule=EPSS_HIGH_RULE,
                            confidence=confidence,
                            evidence=tuple(evidence),
                        ),
                    )

    for service in services:
        if service.asset_id != asset.asset_id or service.state != "open" or not kev_names:
            continue
        for text in service.cpes:
            name_cpe = parse_cpe(text)
            if name_cpe is None:
                continue
            cpe = name_cpe
            cves = [
                c
                for c in kev_names.get(
                    (normalize_name(cpe.vendor), normalize_name(cpe.product)), ()
                )
                if c not in version_matched_cves
            ]
            if cves:
                keep(
                    (
                        "kev_name_match",
                        "name:" + normalize_name(cpe.vendor) + "/" + normalize_name(cpe.product),
                    ),
                    Finding(
                        category="kev_name_match",
                        rule=KEV_NAME_RULE,
                        confidence="low",
                        evidence=(
                            "name-only",
                            f"service:{service.protocol}/{service.port}",
                            *(f"cve:{cve}" for cve in cves[:5]),
                        ),
                    ),
                )

    ordered = tuple(best[key] for key in sorted(best))
    return AssetMatches(
        findings=ordered,
        services_checked=checked,
        services_without_cpe=without_cpe,
        not_comparable=not_comparable,
    )
