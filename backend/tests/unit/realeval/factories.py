"""Synthetic values for the real-evaluation tests. Invented ids (``CVE-0000-``) and dates only."""

from collections.abc import Mapping, Sequence
from datetime import date

from app.realeval.records import CveFacts, EpssRef, Inputs

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64


def facts(
    number: int,
    published: date,
    *,
    rejected: bool = False,
    cvss: float | None = 7.5,
    vendors: tuple[str, ...] = ("example",),
) -> CveFacts:
    return CveFacts(
        cve_id=f"CVE-0000-{number:05d}",
        published=published,
        rejected=rejected,
        cvss_v31_base_score=cvss,
        vendors=vendors,
    )


def cve(number: int) -> str:
    return f"CVE-0000-{number:05d}"


def inputs() -> Inputs:
    return Inputs(
        kev_sha256=SHA_A,
        kev_catalog_version="0000.00.00",
        kev_released=date(2026, 11, 20),
        nvd_page_count=1,
        nvd_pages_digest=SHA_B,
        epss_sha256s=(),
    )


class FakeEpss:
    """EPSS snapshots held in memory: each ref maps to a score table."""

    def __init__(self, tables: Mapping[EpssRef, Mapping[str, float]] | None = None) -> None:
        self._tables = dict(tables or {})
        self.loaded: list[EpssRef] = []

    def refs(self) -> Sequence[EpssRef]:
        return tuple(self._tables)

    def scores(self, ref: EpssRef) -> Mapping[str, float]:
        self.loaded.append(ref)
        return self._tables[ref]


def ref(score_date: date, sha: str = SHA_A, version: str | None = "v2023.03.01") -> EpssRef:
    return EpssRef(sha256=sha, score_date=score_date, model_version=version)
