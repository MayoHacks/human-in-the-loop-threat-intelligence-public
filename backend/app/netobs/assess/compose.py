"""Puts the 18D rules together into one assessment (18D-4). Pure: no file is read here.

The device-type rule, the legacy-service rule, the baseline deviation rule, and the public-data
matcher each produce their own result type; this module adapts them to ``Finding`` and
``DeviceTypeAssessment`` and hands them to ``assess_import``. Public data is optional: without the
KEV catalog and NVD records the matcher does not run, the snapshot dates stay empty, and the
result says so in ``inputs_missing`` (so no asset can be Good or Bad from data that was never
loaded).
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence

from app.netobs.assess.assessment import assess_import
from app.netobs.assess.classify import DEVICE_TYPE_VERSION, classify_device
from app.netobs.assess.legacy_services import (
    LEGACY_SERVICES_VERSION,
    LegacyServiceFinding,
    find_legacy_services,
)
from app.netobs.assess.maker_hints import MAKER_HINTS_VERSION
from app.netobs.assess.matching import (
    EPSS_HIGH_RULE,
    KEV_LOW_RULE,
    KEV_NAME_RULE,
    KEV_VERSION_RULE,
    CpeIndex,
    NameKey,
    build_index,
    kev_name_index,
    match_asset,
    wanted_names,
)
from app.netobs.assess.records import (
    DeviceTypeAssessment,
    Finding,
    ImportAssessment,
    SnapshotDates,
)
from app.netobs.records import ImportedObservations, ServiceObservation
from app.publicdata.records import EpssScore, KevEntry, NvdCveRecord


def legacy_finding(item: LegacyServiceFinding) -> Finding:
    """The legacy-service result as a ``Finding``. The recorded service name is raw scan text, so
    it is left out of the evidence."""
    return Finding(
        category="legacy_service",
        rule=item.rule_version,
        confidence=item.confidence,
        evidence=(
            f"service:{item.service}",
            f"{item.protocol}/{item.port}",
            f"matched-by:{item.matched_by}",
        ),
    )


def assess_with_rules(
    current: ImportedObservations,
    baseline: ImportedObservations | None,
    *,
    snapshots: SnapshotDates | None = None,
    nvd_records: Iterable[NvdCveRecord] | None = None,
    kev: Sequence[KevEntry] | None = None,
    epss: Sequence[EpssScore] | None = None,
    nvd_index: CpeIndex | None = None,
    prebuilt_kev_names: Mapping[NameKey, Sequence[str]] | None = None,
) -> ImportAssessment:
    """Assesses ``current`` with every 18D rule. ``nvd_records`` is consumed once (it may be a
    generator over many pages); the matcher runs only when both it and ``kev`` are given."""
    dates = snapshots or SnapshotDates()
    services_by_asset: dict[str, list[ServiceObservation]] = defaultdict(list)
    for service in current.services:
        services_by_asset[service.asset_id].append(service)

    device_types: dict[str, DeviceTypeAssessment] = {}
    extra: dict[str, list[Finding]] = defaultdict(list)
    for asset in current.assets:
        services = services_by_asset.get(asset.asset_id, [])
        result = classify_device(asset, services)
        device_types[asset.asset_id] = DeviceTypeAssessment(
            device_type=result.device_type,
            confidence=result.confidence,
            evidence=result.evidence,
            rule=result.rule_version,
        )
        extra[asset.asset_id].extend(
            legacy_finding(item) for item in find_legacy_services(asset, services)
        )

    coverage: dict[str, int] = {}
    versions = {
        "device-type": DEVICE_TYPE_VERSION,
        "legacy-services": LEGACY_SERVICES_VERSION,
        "maker-hints": MAKER_HINTS_VERSION,
    }
    if (nvd_index is not None or nvd_records is not None) and kev is not None:
        if nvd_index is not None:
            index = nvd_index
        else:
            assert nvd_records is not None
            index = build_index(nvd_records, wanted_names(current.services))
        kev_by_id = {entry.cve_id: entry for entry in kev}
        epss_by_id = {score.cve_id: score for score in (epss or ())}
        names = prebuilt_kev_names if prebuilt_kev_names is not None else kev_name_index(kev)
        checked = unchecked = not_comparable = 0
        for asset in current.assets:
            matched = match_asset(
                asset,
                services_by_asset.get(asset.asset_id, []),
                index,
                kev_by_id,
                epss_by_id,
                names,
            )
            extra[asset.asset_id].extend(matched.findings)
            checked += matched.services_checked
            unchecked += matched.services_without_cpe
            not_comparable += matched.not_comparable
        coverage = {
            "services_checked": checked,
            "services_without_usable_cpe": unchecked,
            "version_not_comparable": not_comparable,
            "nvd_records_read": index.records_seen,
            "nvd_records_rejected": index.records_skipped_rejected,
            "nvd_records_without_usable_data": index.records_without_usable_data,
        }
        versions.update(
            {
                "kev-version-match": KEV_VERSION_RULE,
                "kev-low-confidence-match": KEV_LOW_RULE,
                "kev-name-match": KEV_NAME_RULE,
                "epss-high": EPSS_HIGH_RULE,
            }
        )

    assessment = assess_import(
        current,
        baseline,
        snapshots=dates,
        extra_findings=extra,
        device_types=device_types,
        rule_versions=versions,
    )
    return assessment.model_copy(update={"coverage": {**assessment.coverage, **coverage}})
