"""The four public baselines a candidate must beat (ADR-0031 D5 and its amendment, rule 1).

Random, CVSS only, EPSS as of the prediction date, and the vendor's prior KEV rate. Pure functions
over the builder's types; standard library only; no trained model.

Two rules matter more than the rest:

* **A baseline never reads the label.** Every baseline takes an ``OriginDataset`` and uses only its
  ``features`` (and the origin date); a test gives each baseline a dataset with different positives
  and checks the ranking does not change (rule L1).
* **A baseline never ranks a CVE by the absence of a feature** (amendment rule 1). A CVE with a
  missing value takes the baseline's *neutral score*, the median of the scores of the cohort's CVEs
  that have one, so missing data neither helps nor hurts it. The real snapshots show every positive
  has a CVSS score and a vendor while many negatives do not, so ranking a missing value last would
  be partly ranking by whether NVD has analyzed the CVE yet. Each run also says which CVEs had a
  real value (``present``), so a result can be reported on that subset too."""

import bisect
import hashlib
import statistics
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from app.realeval.records import CveFacts, OriginDataset

RANDOM = "random"
CVSS = "cvss"
EPSS = "epss"
VENDOR_PRIOR = "vendor_prior"
BASELINE_NAMES: tuple[str, ...] = (RANDOM, CVSS, EPSS, VENDOR_PRIOR)


def rank_by_score(scores: Mapping[str, float]) -> tuple[str, ...]:
    """CVE ids from the highest score to the lowest; equal scores are ordered by CVE id."""
    return tuple(sorted(scores, key=lambda cve_id: (-scores[cve_id], cve_id)))


def neutral_score(values: Iterable[float]) -> float | None:
    """The median of the scores that exist, or ``None`` if none do. This is what a missing value
    gets."""
    present = list(values)
    return statistics.median(present) if present else None


@dataclass(frozen=True, slots=True)
class BaselineRun:
    """One baseline's ranking of one origin's cohort, or the reason it could not be computed."""

    name: str
    origin: date
    computed: bool
    reason: str | None
    ranking: tuple[str, ...]
    """The whole cohort, best first, with the neutral score given to every CVE with no value."""
    present: frozenset[str]
    """The CVEs that had a real value. The rest were given the neutral score."""
    neutral: float | None
    missing: int
    """How many CVEs were given the neutral score."""
    model_version: str | None = None
    """The EPSS model version of the snapshot used, for the EPSS baseline: never pooled across
    versions."""

    @property
    def ranking_present(self) -> tuple[str, ...]:
        """The ranking restricted to the CVEs that had a real value (the like-with-like view)."""
        return tuple(cve_id for cve_id in self.ranking if cve_id in self.present)


def _not_computed(
    name: str, origin: date, reason: str, *, model_version: str | None = None
) -> BaselineRun:
    return BaselineRun(
        name=name,
        origin=origin,
        computed=False,
        reason=reason,
        ranking=(),
        present=frozenset(),
        neutral=None,
        missing=0,
        model_version=model_version,
    )


def _ranked(
    name: str,
    dataset: OriginDataset,
    values: Mapping[str, float],
    *,
    model_version: str | None = None,
) -> BaselineRun:
    """Rank the cohort by ``values`` (only the CVEs that have one), giving the rest the neutral
    score."""
    cohort = [features.cve_id for features in dataset.features]
    neutral = neutral_score(values.values())
    if neutral is None:
        return _not_computed(name, dataset.origin, "no_feature_values", model_version=model_version)
    scores = {cve_id: values.get(cve_id, neutral) for cve_id in cohort}
    return BaselineRun(
        name=name,
        origin=dataset.origin,
        computed=True,
        reason=None,
        ranking=rank_by_score(scores),
        present=frozenset(cve_id for cve_id in cohort if cve_id in values),
        neutral=neutral,
        missing=sum(1 for cve_id in cohort if cve_id not in values),
        model_version=model_version,
    )


def _seeded_value(seed: int, origin: date, cve_id: str) -> float:
    digest = hashlib.sha256(f"{seed}|{origin.isoformat()}|{cve_id}".encode()).hexdigest()
    return int(digest[:16], 16) / 2**64


def random_baseline(dataset: OriginDataset, *, seed: int) -> BaselineRun:
    """Rank at random: the floor. Each CVE's value comes from the seed, the origin, and its id, so
    the ranking is reproducible and does not depend on the order the cohort is held in."""
    values = {f.cve_id: _seeded_value(seed, dataset.origin, f.cve_id) for f in dataset.features}
    return _ranked(RANDOM, dataset, values)


def cvss_baseline(dataset: OriginDataset) -> BaselineRun:
    """Rank by the CVSS v3.1 base score (NVD's current value; see the caveat in ADR-0031 D3)."""
    values = {
        f.cve_id: f.cvss_v31_base_score
        for f in dataset.features
        if f.cvss_v31_base_score is not None
    }
    return _ranked(CVSS, dataset, values)


def epss_baseline(dataset: OriginDataset) -> BaselineRun:
    """Rank by the EPSS score of the snapshot dated on or before the origin.

    With no usable snapshot the baseline is **not computed** for this origin, with the builder's
    reason, and never filled from a later file. A CVE absent from the snapshot gets the neutral
    score. The run carries the snapshot's model version so scores are not pooled across versions."""
    choice = dataset.epss
    if choice.ref is None:
        return _not_computed(EPSS, dataset.origin, choice.reason or "no_epss_snapshot")
    version = choice.ref.model_version
    values = {f.cve_id: f.epss for f in dataset.features if f.epss is not None}
    return _ranked(EPSS, dataset, values, model_version=version)


class VendorHistory:
    """Each vendor's KEV rate as of any date, from every CVE NVD lists for the vendor.

    The rate at T is a ratio. The **denominator** is every non-Rejected CVE of the vendor published
    before T, whether or not it is on KEV; the **numerator** is those of them whose KEV
    ``dateAdded`` is on or before T. A CVE published before T but added to KEV after T is in the
    denominator only, which keeps the baseline as-of safe. A CVE with several vendors counts for
    each of them."""

    def __init__(self, facts: Mapping[str, CveFacts], kev_added: Mapping[str, date]) -> None:
        published: dict[str, list[date]] = defaultdict(list)
        listed: dict[str, list[date]] = defaultdict(list)
        for entry in facts.values():
            if entry.rejected:
                continue
            added = kev_added.get(entry.cve_id)
            for vendor in entry.vendors:
                published[vendor].append(entry.published)
                if added is not None:
                    # counted from the first day on which it is both published (before T) and listed
                    listed[vendor].append(max(entry.published + timedelta(days=1), added))
        self._published = {vendor: sorted(dates) for vendor, dates in published.items()}
        self._listed = {vendor: sorted(dates) for vendor, dates in listed.items()}

    def rate(self, vendor: str, origin: date) -> float | None:
        """The vendor's KEV rate as of ``origin``, or ``None`` if it has no earlier CVEs."""
        dates = self._published.get(vendor)
        if not dates:
            return None
        denominator = bisect.bisect_left(dates, origin)
        if denominator == 0:
            return None
        numerator = bisect.bisect_right(self._listed.get(vendor, []), origin)
        return numerator / denominator


def vendor_prior_baseline(dataset: OriginDataset, history: VendorHistory) -> BaselineRun:
    """Rank by the highest KEV rate among the CVE's vendors as of the origin.

    A vendor with no earlier CVEs, and a CVE with no vendor, take the neutral score: not the bottom.
    """
    values: dict[str, float] = {}
    for features in dataset.features:
        rates = [
            rate
            for vendor in features.vendors
            if (rate := history.rate(vendor, dataset.origin)) is not None
        ]
        if rates:
            values[features.cve_id] = max(rates)
    return _ranked(VENDOR_PRIOR, dataset, values)


def run_baselines(
    dataset: OriginDataset, history: VendorHistory, *, random_seed: int
) -> tuple[BaselineRun, ...]:
    """All four baselines for one origin, in a fixed order."""
    return (
        random_baseline(dataset, seed=random_seed),
        cvss_baseline(dataset),
        epss_baseline(dataset),
        vendor_prior_baseline(dataset, history),
    )


def group_by_model_version(runs: Iterable[BaselineRun]) -> dict[str | None, list[BaselineRun]]:
    """EPSS runs grouped by model version (rule L5): scores from different versions are never
    pooled.

    Runs of the other baselines have no version and fall under ``None``."""
    groups: dict[str | None, list[BaselineRun]] = defaultdict(list)
    for run in runs:
        groups[run.model_version].append(run)
    return dict(groups)
