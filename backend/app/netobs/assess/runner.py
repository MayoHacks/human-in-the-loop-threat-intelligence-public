"""Loads what an assessment needs from local storage and runs it (18D-4). The only I/O of the
``assess`` package, and read-only: it opens stored imports, the baseline history, and the local
public-data snapshots, and writes nothing.

NVD is stored as many pages. They are read newest first, one page at a time, and a CVE already
seen in a newer page is skipped, so only the newest copy of each record counts and no more than
one page is in memory at once (the index keeps only the entries the scan can match).
"""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from app.netobs.assess.baseline import current_baseline
from app.netobs.assess.compose import assess_with_rules
from app.netobs.assess.matching import wanted_names
from app.netobs.assess.prebuilt_index import (
    PrebuiltIndexError,
    index_is_unreadable,
    load_prebuilt_data,
)
from app.netobs.assess.records import ImportAssessment, SnapshotDates
from app.netobs.mode import require_data_mode
from app.netobs.reader import load_import
from app.publicdata.loader import (
    get_default_snapshot_root,
    list_snapshots,
    load_latest,
    load_snapshot,
)
from app.publicdata.nvd import ParsedNvd
from app.publicdata.records import NvdCveRecord, SnapshotManifest


def _snapshot_date(manifest: SnapshotManifest) -> date:
    return manifest.source_date or manifest.retrieved_at.date()


def _nvd_records(
    root: Path, manifests: tuple[SnapshotManifest, ...], pages: list[int]
) -> Iterator[NvdCveRecord]:
    seen: set[str] = set()
    for manifest in manifests:
        parsed = load_snapshot(root, "nvd_cve", manifest).parsed
        assert isinstance(parsed, ParsedNvd)
        pages[0] += 1
        for record in parsed.records:
            if record.cve_id not in seen:
                seen.add(record.cve_id)
                yield record


def run_assessment(
    import_id: str,
    *,
    use_baseline: bool = True,
    observations_root: Path | None = None,
    baselines_root: Path | None = None,
    snapshot_root: Path | None = None,
) -> ImportAssessment:
    """The assessment of one stored import with the accepted baseline and the local snapshots."""
    require_data_mode()
    current = load_import(import_id, observations_root)
    baseline = None
    record = current_baseline(baselines_root) if use_baseline else None
    if record is not None:
        baseline = load_import(record.import_sha256, observations_root)

    root = snapshot_root if snapshot_root is not None else get_default_snapshot_root()
    kev_manifests = list_snapshots(root, "cisa_kev")
    epss_manifests = list_snapshots(root, "epss")
    nvd_manifests = list_snapshots(root, "nvd_cve")

    try:
        prebuilt = load_prebuilt_data(
            root,
            nvd_manifests=nvd_manifests,
            kev_manifests=kev_manifests,
            epss_manifests=epss_manifests,
            wanted=wanted_names(current.services),
        )
    except PrebuiltIndexError:
        prebuilt = None

    kev = prebuilt.kev if prebuilt is not None else None
    if kev_manifests and kev is None:
        kev = load_latest(root, "cisa_kev").parsed.entries  # type: ignore[union-attr]
    epss = prebuilt.epss if prebuilt is not None else None
    if epss_manifests and epss is None:
        epss = load_latest(root, "epss").parsed.scores  # type: ignore[union-attr]
    dates = SnapshotDates(
        kev=_snapshot_date(kev_manifests[0]) if kev_manifests else None,
        nvd=_snapshot_date(nvd_manifests[0]) if nvd_manifests else None,
        epss=_snapshot_date(epss_manifests[0]) if epss_manifests else None,
    )
    pages = [0]
    nvd_index = prebuilt.nvd_index if prebuilt is not None else None
    # The prebuilt path opens no NVD snapshot page, so nvd_pages_read remains zero.
    nvd_records = (
        _nvd_records(root, nvd_manifests, pages) if nvd_manifests and nvd_index is None else None
    )
    assessment = assess_with_rules(
        current,
        baseline,
        snapshots=dates,
        nvd_records=nvd_records,
        kev=kev,
        epss=epss,
        nvd_index=nvd_index,
        prebuilt_kev_names=prebuilt.kev_names if prebuilt is not None else None,
    )
    if assessment.coverage:
        coverage = {
            **assessment.coverage,
            "nvd_pages_read": pages[0],
            "index_prebuilt": int(nvd_index is not None),
        }
        # Present only when the index exists but this account cannot read it (a permission problem):
        # the assessment is still correct, but it used the slower full path.
        if nvd_index is None and index_is_unreadable(root):
            coverage["index_unreadable"] = 1
        assessment = assessment.model_copy(update={"coverage": coverage})
    return assessment
