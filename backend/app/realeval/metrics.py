"""Metrics and uncertainty for a ranking against KEV outcomes (ADR-0031 D6).

Pure functions; standard library only. Headline figures are precision and recall at k (k = 100 and
500 by default), lift over prevalence, and average precision (the step-wise area under the
precision-recall curve, the "PR-AUC" of the ADR). Accuracy and ROC-AUC are not offered: at a
positive rate near 0.1 percent they say almost nothing.

Per origin, each metric is computed from one ranking. **Pooled** figures sum the counts across
origins (a micro pool), except average precision, which is the mean over the origins that have a
positive. The positive count is part of every figure's inputs and must be shown with it. Intervals
resample by **time block** (a calendar quarter), not by row, with a fixed seed."""

import math
import random
from collections import defaultdict
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import date

DEFAULT_KS: tuple[int, ...] = (100, 500)


@dataclass(frozen=True, slots=True)
class AtK:
    """The top ``taken`` CVEs of a ranking (``k``, or fewer for a small cohort) and its hits."""

    k: int
    taken: int
    hits: int


@dataclass(frozen=True, slots=True)
class OriginMetrics:
    """The counts one origin's ranking produces: everything a pooled figure needs."""

    origin: date
    cohort_size: int
    positives: int
    at_k: tuple[AtK, ...]
    average_precision: float | None
    """``None`` when the origin has no positive: average precision is undefined there."""

    def for_k(self, k: int) -> AtK:
        for entry in self.at_k:
            if entry.k == k:
                return entry
        raise ValueError(f"k = {k} was not computed for this origin")


def evaluate_ranking(
    origin: date,
    ranking: Sequence[str],
    positives: Collection[str],
    *,
    ks: Sequence[int] = DEFAULT_KS,
) -> OriginMetrics:
    """Counts for one ranking (best first). Only positives that are in the ranking count, so a
    ranking restricted to a subset is judged against that subset's positives."""
    wanted = set(positives)
    flags = [cve_id in wanted for cve_id in ranking]
    total = sum(flags)
    at_k: list[AtK] = []
    for k in ks:
        taken = min(k, len(ranking))
        at_k.append(AtK(k=k, taken=taken, hits=sum(flags[:taken])))
    average = None
    if total:
        hits = 0
        running = 0.0
        for index, is_positive in enumerate(flags, start=1):
            if is_positive:
                hits += 1
                running += hits / index
        average = running / total
    return OriginMetrics(
        origin=origin,
        cohort_size=len(ranking),
        positives=total,
        at_k=tuple(at_k),
        average_precision=average,
    )


def precision_at_k(metrics: OriginMetrics, k: int) -> float | None:
    entry = metrics.for_k(k)
    return entry.hits / entry.taken if entry.taken else None


def recall_at_k(metrics: OriginMetrics, k: int) -> float | None:
    return metrics.for_k(k).hits / metrics.positives if metrics.positives else None


def prevalence(metrics: OriginMetrics) -> float | None:
    """The share of the ranked cohort that is positive."""
    return metrics.positives / metrics.cohort_size if metrics.cohort_size else None


def lift_at_k(metrics: OriginMetrics, k: int) -> float | None:
    """Precision at k divided by prevalence: 1.0 is no better than the cohort's own rate."""
    precision, base = precision_at_k(metrics, k), prevalence(metrics)
    return precision / base if precision is not None and base else None


def pooled_precision_at_k(all_metrics: Sequence[OriginMetrics], k: int) -> float | None:
    taken = sum(m.for_k(k).taken for m in all_metrics)
    return sum(m.for_k(k).hits for m in all_metrics) / taken if taken else None


def pooled_recall_at_k(all_metrics: Sequence[OriginMetrics], k: int) -> float | None:
    positives = sum(m.positives for m in all_metrics)
    return sum(m.for_k(k).hits for m in all_metrics) / positives if positives else None


def pooled_prevalence(all_metrics: Sequence[OriginMetrics]) -> float | None:
    cohort = sum(m.cohort_size for m in all_metrics)
    return sum(m.positives for m in all_metrics) / cohort if cohort else None


def pooled_lift_at_k(all_metrics: Sequence[OriginMetrics], k: int) -> float | None:
    precision, base = pooled_precision_at_k(all_metrics, k), pooled_prevalence(all_metrics)
    return precision / base if precision is not None and base else None


def pooled_average_precision(all_metrics: Sequence[OriginMetrics]) -> float | None:
    """The mean average precision over the origins that have at least one positive."""
    values = [m.average_precision for m in all_metrics if m.average_precision is not None]
    return sum(values) / len(values) if values else None


@dataclass(frozen=True, slots=True)
class Interval:
    """A percentile interval from resampling time blocks, with what it was computed from.

    ``low`` and ``high`` are ``None`` when no interval could be made, with the reason in ``note``.
    """

    low: float | None
    high: float | None
    blocks: int
    """How many distinct time blocks (calendar quarters) the origins fall in."""
    valid: int
    """How many resamples gave a defined statistic."""
    resamples: int
    level: float
    note: str | None = None


def _block(origin: date) -> tuple[int, int]:
    return origin.year, (origin.month - 1) // 3


def time_block_interval(
    all_metrics: Sequence[OriginMetrics],
    statistic: Callable[[Sequence[OriginMetrics]], float | None],
    *,
    seed: int,
    resamples: int = 1000,
    level: float = 0.95,
) -> Interval:
    """A percentile interval for ``statistic``, resampling whole calendar quarters with replacement.

    Resampling blocks keeps origins that are close in time together, which row-level resampling
    would not. The generator is ``random.Random(seed)``, so the interval is reproducible. With fewer
    than two blocks, or if the statistic is undefined in every resample, no interval is returned."""
    if not 0.0 < level < 1.0:
        raise ValueError("The interval level must be between 0 and 1.")
    groups: dict[tuple[int, int], list[OriginMetrics]] = defaultdict(list)
    for metrics in all_metrics:
        groups[_block(metrics.origin)].append(metrics)
    blocks = sorted(groups)
    if len(blocks) < 2:
        return Interval(None, None, len(blocks), 0, resamples, level, "fewer than two time blocks")
    rng = random.Random(seed)
    values: list[float] = []
    for _ in range(resamples):
        drawn = [rng.choice(blocks) for _ in blocks]
        value = statistic([m for block in drawn for m in groups[block]])
        if value is not None:
            values.append(value)
    if not values:
        note = "the statistic was undefined in every resample"
        return Interval(None, None, len(blocks), 0, resamples, level, note)
    values.sort()
    count = len(values)
    alpha = 1.0 - level
    low_index = min(count - 1, max(0, math.floor(alpha / 2 * count)))
    high_index = min(count - 1, max(0, math.ceil((1 - alpha / 2) * count) - 1))
    return Interval(values[low_index], values[high_index], len(blocks), count, resamples, level)
