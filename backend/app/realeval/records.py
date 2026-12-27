"""The values the evaluation passes around (ADR-0031 D2, D3, D5).

Plain frozen dataclasses, standard library only. The **label is kept apart from the features on
purpose**: an ``OriginDataset`` holds ``features`` (what a ranking may read) and ``positives`` (the
answer, a set of CVE ids), and no feature carries a KEV value, so a ranking cannot read the label by
accident (rule L1)."""

from dataclasses import dataclass, fields
from datetime import date

COHORT_DAYS = 30
"""A cohort is the CVEs published in the 30 days before the prediction date (ADR-0031 D2)."""

HORIZON_DAYS = 90
"""A CVE is a positive when KEV adds it within this many days after the prediction date."""

STEP_DAYS = 30
"""Origins are this far apart, so the cohorts of consecutive origins do not overlap (L4)."""

FIRST_ORIGIN = date(2023, 5, 1)
WINDOW_START = date(2023, 3, 7)
"""Cohorts are published from the start of EPSS model v3 (ADR-0031 D2)."""

EPSS_MAX_LAG_DAYS = 31
"""An EPSS snapshot older than this before the prediction date is not used (ADR-0031 D5)."""


@dataclass(frozen=True, slots=True)
class CveFacts:
    """What the evaluation keeps of one NVD record: only fields a feature may use, plus
    ``rejected``.

    ``cvss_v31_base_score`` and ``vendors`` come from NVD's **current** record, which can carry
    edits made after the CVE was published (the current-state caveat of ADR-0031 D3)."""

    cve_id: str
    published: date
    rejected: bool
    cvss_v31_base_score: float | None
    vendors: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EpssRef:
    """One EPSS snapshot: its hash, the date of its scores, and its model version."""

    sha256: str
    score_date: date
    model_version: str | None


@dataclass(frozen=True, slots=True)
class EpssChoice:
    """The EPSS snapshot used as of an origin, or why none could be (``reason``): never a later
    file."""

    ref: EpssRef | None
    lag_days: int | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class CohortFeatures:
    """What a ranking may read about one CVE as of the origin. There is no KEV field here."""

    cve_id: str
    published: date
    cvss_v31_base_score: float | None
    vendors: tuple[str, ...]
    epss: float | None


FEATURE_FIELDS: tuple[str, ...] = tuple(f.name for f in fields(CohortFeatures))
"""Every field a ranking can see. Tests check that none of them is, or comes from, a KEV value."""


@dataclass(frozen=True, slots=True)
class Exclusions:
    """CVEs in the publication window that were left out of the cohort, and why (rule L10)."""

    rejected: int
    already_on_kev: int


@dataclass(frozen=True, slots=True)
class OriginDataset:
    """The cohort of one prediction date, its features, and (separately) its positives."""

    origin: date
    cohort_start: date
    horizon_days: int
    features: tuple[CohortFeatures, ...]
    positives: frozenset[str]
    exclusions: Exclusions
    epss: EpssChoice

    @property
    def cohort_size(self) -> int:
        return len(self.features)

    @property
    def positive_count(self) -> int:
        return len(self.positives)


@dataclass(frozen=True, slots=True)
class OriginSkip:
    """An origin that was not evaluated, with the reason (for example its horizon is not mature)."""

    origin: date
    reason: str


@dataclass(frozen=True, slots=True)
class Inputs:
    """What the dataset was built from, so a result is tied to its inputs (rules L6 and L9)."""

    kev_sha256: str
    kev_catalog_version: str
    kev_released: date
    nvd_page_count: int
    nvd_pages_digest: str
    epss_sha256s: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Dataset:
    inputs: Inputs
    cohort_days: int
    horizon_days: int
    origins: tuple[OriginDataset, ...]
    skipped: tuple[OriginSkip, ...]
