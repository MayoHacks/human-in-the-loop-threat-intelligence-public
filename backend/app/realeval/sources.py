"""Reads the validated local snapshots for the evaluation (ADR-0031 D3, D8; rules L6 and L9).

Everything goes through ``app.publicdata``'s loader, which checks each file's hash against its
manifest, so a changed or damaged snapshot is refused (L6). The snapshot hashes and the KEV catalog
version are returned so a result can record them (L6, L9). This module is read-only: it writes
nothing and makes no request."""

import hashlib
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.publicdata.kev import ParsedKev
from app.publicdata.loader import PublicDatasetLoadError, list_snapshots, load_snapshot
from app.publicdata.nvd import ParsedNvd
from app.publicdata.records import NvdCveRecord, SnapshotManifest
from app.realeval.records import CveFacts, EpssRef

_CPE_SPLIT = re.compile(r"(?<!\\):")
_NO_VENDOR = {"", "*", "-"}


@dataclass(frozen=True, slots=True)
class KevView:
    """The KEV catalog as the evaluation uses it: when each CVE was added, and which catalog this
    is."""

    added: Mapping[str, date]
    sha256: str
    catalog_version: str
    released: date


@dataclass(frozen=True, slots=True)
class NvdView:
    """The newest copy of every CVE in the NVD snapshot, and which pages it was read from."""

    facts: Mapping[str, CveFacts]
    page_count: int
    pages_digest: str


def load_kev(root: Path) -> KevView:
    """The newest KEV snapshot; ``PublicDatasetLoadError`` if none exists or it is damaged."""
    manifests = list_snapshots(root, "cisa_kev")
    if not manifests:
        raise PublicDatasetLoadError()
    loaded = load_snapshot(root, "cisa_kev", manifests[0])
    parsed = loaded.parsed
    assert isinstance(parsed, ParsedKev)
    return KevView(
        added={entry.cve_id: entry.date_added for entry in parsed.entries},
        sha256=loaded.manifest.sha256,
        catalog_version=parsed.catalog_version,
        released=parsed.released,
    )


def _cpe_vendor(criteria: str) -> str | None:
    """The vendor of a CPE 2.3 (``cpe:2.3:a:vendor:...``) or 2.2 (``cpe:/a:vendor:...``) name."""
    if criteria.startswith("cpe:2.3:"):
        parts = _CPE_SPLIT.split(criteria)
        vendor = parts[3] if len(parts) > 3 else ""
    elif criteria.startswith("cpe:/"):
        parts = _CPE_SPLIT.split(criteria[len("cpe:/") :])
        vendor = parts[1] if len(parts) > 1 else ""
    else:
        return None
    vendor = vendor.lower()
    return None if vendor in _NO_VENDOR else vendor


def facts_from_record(record: NvdCveRecord) -> CveFacts:
    """What the evaluation keeps of one NVD record (the vendors are those of the vulnerable CPE
    matches)."""
    vendors = {
        vendor
        for configuration in record.configurations
        for node in configuration.nodes
        for match in node.matches
        if match.vulnerable and (vendor := _cpe_vendor(match.criteria)) is not None
    }
    return CveFacts(
        cve_id=record.cve_id,
        published=record.published.date(),
        rejected=record.vuln_status == "Rejected",
        cvss_v31_base_score=record.cvss_v31_base_score,
        vendors=tuple(sorted(vendors)),
    )


def load_nvd(root: Path) -> NvdView:
    """Every NVD page, newest first and one page at a time, keeping only the newest copy of each CVE
    (the assessment runner's rule, so the overlap between pages never counts a CVE twice)."""
    manifests = list_snapshots(root, "nvd_cve")
    if not manifests:
        raise PublicDatasetLoadError()
    facts: dict[str, CveFacts] = {}
    for manifest in manifests:
        parsed = load_snapshot(root, "nvd_cve", manifest).parsed
        assert isinstance(parsed, ParsedNvd)
        for record in parsed.records:
            if record.cve_id not in facts:
                facts[record.cve_id] = facts_from_record(record)
    # The digest covers the pages **in the order they were read** (newest first): when two pages
    # hold different versions of one CVE the order decides which wins, so the same pages in another
    # order are a different dataset and must not share a digest.
    digest = hashlib.sha256("\n".join(m.sha256 for m in manifests).encode()).hexdigest()
    return NvdView(facts=facts, page_count=len(manifests), pages_digest=digest)


def iter_nvd_raw_pages(root: Path) -> Iterator[bytes]:
    """The raw bytes of each NVD page, newest first, each checked against its manifest hash.

    For the label-leak scan, which has to see the fields the parser does not keep."""
    for manifest in list_snapshots(root, "nvd_cve"):
        path = root / "nvd_cve" / manifest.sha256 / "raw.bin"
        if path.is_symlink() or not path.is_file():
            raise PublicDatasetLoadError()
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest.sha256:
            raise PublicDatasetLoadError()
        yield raw


class EpssLibrary:
    """The EPSS snapshots in a snapshot root, each placed in time by its score date and tagged with
    its model version. A snapshot with no score date cannot be placed in time and is left out
    (counted in ``undated``). Scores are loaded one snapshot at a time and the latest is kept."""

    def __init__(self, root: Path) -> None:
        self._root = root
        manifests = list_snapshots(root, "epss")
        self._by_sha: dict[str, SnapshotManifest] = {m.sha256: m for m in manifests}
        self._refs = tuple(
            sorted(
                (
                    EpssRef(m.sha256, m.source_date, m.source_version)
                    for m in manifests
                    if m.source_date is not None
                ),
                key=lambda ref: (ref.score_date, ref.sha256),
            )
        )
        self.undated = sum(1 for m in manifests if m.source_date is None)
        self._cached: tuple[str, Mapping[str, float]] | None = None

    def refs(self) -> Sequence[EpssRef]:
        return self._refs

    def scores(self, ref: EpssRef) -> Mapping[str, float]:
        if self._cached is not None and self._cached[0] == ref.sha256:
            return self._cached[1]
        manifest = self._by_sha.get(ref.sha256)
        if manifest is None:
            raise PublicDatasetLoadError()
        parsed = load_snapshot(self._root, "epss", manifest).parsed
        scores = {score.cve_id: score.epss for score in parsed.scores}  # type: ignore[union-attr]
        self._cached = (ref.sha256, scores)
        return scores
