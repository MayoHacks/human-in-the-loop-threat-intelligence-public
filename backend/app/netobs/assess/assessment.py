"""Composes the 18D rules into one deterministic assessment of a stored import.

Inputs are plain parsed records, so it does no I/O. Findings that need other data (the legacy-
service rule, the public-dataset matches) are supplied by the caller through ``extra_findings``
as those rules land; device types likewise through ``device_types``. With no baseline or no
snapshot, the result says so in ``inputs_missing`` and the notes instead of returning a clean-
looking answer.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence

from app.netobs.assess.deviation import (
    DEVIATION_RULE_VERSION,
    compare_to_baseline,
    deviation_findings,
)
from app.netobs.assess.records import (
    AssetAssessment,
    DeviceTypeAssessment,
    Finding,
    ImportAssessment,
    SnapshotDates,
)
from app.netobs.assess.status import STATUS_RULES_VERSION, derive_statuses
from app.netobs.records import ImportedObservations, ServiceObservation


def assess_import(
    current: ImportedObservations,
    baseline: ImportedObservations | None,
    *,
    snapshots: SnapshotDates | None = None,
    extra_findings: Mapping[str, Sequence[Finding]] | None = None,
    device_types: Mapping[str, DeviceTypeAssessment] | None = None,
    rule_versions: Mapping[str, str] | None = None,
) -> ImportAssessment:
    """Assesses every asset in ``current``. ``extra_findings`` and ``device_types`` are keyed by
    ``asset_id``. Deterministic: the same inputs give an equal result."""
    dates = snapshots or SnapshotDates()
    comparison = compare_to_baseline(baseline, current) if baseline is not None else None
    vulnerability_data = dates.kev is not None and dates.nvd is not None

    services_by_asset: dict[str, list[ServiceObservation]] = defaultdict(list)
    for service in current.services:
        services_by_asset[service.asset_id].append(service)

    assessments: list[AssetAssessment] = []
    for asset in sorted(current.assets, key=lambda item: (item.address, item.asset_id)):
        findings: list[Finding] = []
        in_baseline = False
        previous_address: str | None = None
        if comparison is not None:
            deviation = comparison.by_address.get(asset.address)
            if deviation is not None:
                in_baseline = deviation.in_baseline
                previous_address = deviation.previous_address
                findings.extend(deviation_findings(deviation))
        findings.extend((extra_findings or {}).get(asset.asset_id, ()))
        result = derive_statuses(
            services_by_asset.get(asset.asset_id, []),
            findings,
            baseline_present=baseline is not None,
            in_baseline=in_baseline,
            vulnerability_data_present=vulnerability_data,
        )
        notes = list(result.notes)
        if previous_address is not None:
            # Information only, never a status or a finding, and never the MAC itself (ADR-0030 MAC
            # amendment, item 4): why "new host" did not fire for this device.
            notes.append(
                f"recognized by its hardware address; address changed from {previous_address}"
            )
        if "good" in result.statuses and dates.kev is not None and dates.nvd is not None:
            notes.append(
                f"no known issues as of KEV {dates.kev.isoformat()} and NVD {dates.nvd.isoformat()}"
            )
        assessments.append(
            AssetAssessment(
                asset_id=asset.asset_id,
                address=asset.address,
                device_type=(device_types or {}).get(asset.asset_id),
                statuses=result.statuses,
                display_status=result.display_status,
                findings=tuple(findings),
                notes=tuple(notes),
            )
        )

    coverage: dict[str, int] = {}
    if comparison is not None and comparison.hosts_recognized_by_hardware_address:
        coverage["hosts_recognized_by_hardware_address"] = (
            comparison.hosts_recognized_by_hardware_address
        )
    missing: list[str] = []
    if baseline is None:
        missing.append("baseline")
    if dates.kev is None:
        missing.append("kev_snapshot")
    if dates.nvd is None:
        missing.append("nvd_snapshot")
    if dates.epss is None:
        missing.append("epss_snapshot")
    versions = {"baseline-deviation": DEVIATION_RULE_VERSION, "status": STATUS_RULES_VERSION}
    versions.update(rule_versions or {})
    return ImportAssessment(
        import_sha256=current.manifest.source_sha256,
        baseline_import_sha256=baseline.manifest.source_sha256 if baseline is not None else None,
        snapshots=dates,
        inputs_missing=tuple(missing),
        rule_versions=versions,
        coverage=coverage,
        assessments=tuple(assessments),
    )
