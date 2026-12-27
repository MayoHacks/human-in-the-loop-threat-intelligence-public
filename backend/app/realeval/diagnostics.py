"""Diagnostics that show whether a feature's *presence* leaks the label (ADR-0031 D3, rule L1).

NVD analyzes some CVEs sooner than others. On the real snapshots every positive (a CVE KEV adds in
the horizon) has a CVSS score and a vendor, while only about 95 percent and 71 percent of the
negatives do (59 percent for vendors in recent origins). A ranking that puts a CVE with a missing
value at the bottom therefore gets a head start that has nothing to do with the CVE: the *absence*
of NVD's analysis predicts the label. This module measures that gap so every report can show it.

Pure functions over a built ``Dataset``; standard library only."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from app.realeval.records import CohortFeatures, Dataset, OriginDataset


@dataclass(frozen=True, slots=True)
class FeatureCoverage:
    """How often a feature is present among the positives and among the negatives."""

    feature: str
    positives_present: int
    positives_total: int
    negatives_present: int
    negatives_total: int

    @property
    def positive_rate(self) -> float | None:
        return self.positives_present / self.positives_total if self.positives_total else None

    @property
    def negative_rate(self) -> float | None:
        return self.negatives_present / self.negatives_total if self.negatives_total else None

    @property
    def gap(self) -> float | None:
        """Positive rate minus negative rate; ``None`` if either group is empty. A large gap means
        the feature's presence, not its value, carries information about the label."""
        if self.positive_rate is None or self.negative_rate is None:
            return None
        return self.positive_rate - self.negative_rate


_PRESENCE: dict[str, Callable[[CohortFeatures], bool]] = {
    "cvss_v31_base_score": lambda f: f.cvss_v31_base_score is not None,
    "vendors": lambda f: bool(f.vendors),
    "epss": lambda f: f.epss is not None,
}
PRESENCE_FEATURES: tuple[str, ...] = tuple(_PRESENCE)


def coverage_by_label(origins: Iterable[OriginDataset]) -> tuple[FeatureCoverage, ...]:
    """The presence of each optional feature among positives and negatives, pooled over ``origins``.

    Report this beside every result (and per EPSS version and per period): a baseline that ranks a
    missing value low is partly ranking by whether NVD has analyzed the CVE yet."""
    # for each feature: positives present, positives total, negatives present, negatives total
    counts = {name: [0, 0, 0, 0] for name in _PRESENCE}
    for origin in origins:
        for features in origin.features:
            positive = features.cve_id in origin.positives
            for name, present in _PRESENCE.items():
                row = counts[name]
                row[0 if positive else 2] += present(features)
                row[1 if positive else 3] += 1
    return tuple(
        FeatureCoverage(name, row[0], row[1], row[2], row[3]) for name, row in counts.items()
    )


def dataset_coverage_by_label(dataset: Dataset) -> tuple[FeatureCoverage, ...]:
    return coverage_by_label(dataset.origins)
