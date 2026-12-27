"""Precision, recall, lift, average precision, pooling, and time-block intervals (ADR-0031 D6)."""

from collections.abc import Sequence
from datetime import date

import pytest

from app.realeval.metrics import (
    DEFAULT_KS,
    Interval,
    OriginMetrics,
    evaluate_ranking,
    lift_at_k,
    pooled_average_precision,
    pooled_lift_at_k,
    pooled_precision_at_k,
    pooled_prevalence,
    pooled_recall_at_k,
    precision_at_k,
    prevalence,
    recall_at_k,
    time_block_interval,
)

from .factories import cve

D = date(2023, 6, 30)


def _ids(*numbers: int) -> list[str]:
    return [cve(n) for n in numbers]


def _metrics(
    ranking: Sequence[str],
    positives: Sequence[str],
    *,
    origin: date = D,
    ks: Sequence[int] = (2, 3),
) -> OriginMetrics:
    return evaluate_ranking(origin, ranking, positives, ks=ks)


def test_the_default_cutoffs_are_the_adrs_one_hundred_and_five_hundred() -> None:
    assert DEFAULT_KS == (100, 500)


def test_precision_and_recall_at_k_from_a_hand_checked_ranking() -> None:
    # ranking best first: 1 (pos), 2, 3 (pos), 4, 5, 6 (pos); 3 positives in 6
    metrics = _metrics(_ids(1, 2, 3, 4, 5, 6), _ids(1, 3, 6), ks=(1, 3, 6))
    assert metrics.cohort_size == 6 and metrics.positives == 3
    assert precision_at_k(metrics, 1) == 1.0 and recall_at_k(metrics, 1) == pytest.approx(1 / 3)
    assert precision_at_k(metrics, 3) == pytest.approx(2 / 3)
    assert recall_at_k(metrics, 3) == pytest.approx(2 / 3)
    assert precision_at_k(metrics, 6) == 0.5 and recall_at_k(metrics, 6) == 1.0


def test_lift_is_precision_over_the_cohorts_own_positive_rate() -> None:
    metrics = _metrics(_ids(1, 2, 3, 4, 5, 6), _ids(1, 3, 6), ks=(2,))
    assert prevalence(metrics) == 0.5
    assert lift_at_k(metrics, 2) == pytest.approx(
        0.5 / 0.5
    )  # 1 hit in the top 2: no better than chance
    best = _metrics(_ids(1, 2, 3, 4, 5, 6), _ids(1, 2), ks=(2,))
    assert lift_at_k(best, 2) == pytest.approx(
        1.0 / (2 / 6)
    )  # a perfect top 2 is three times as good


def test_a_k_larger_than_the_cohort_takes_the_whole_cohort() -> None:
    metrics = _metrics(_ids(1, 2, 3), _ids(2), ks=(100,))
    assert metrics.for_k(100).taken == 3 and metrics.for_k(100).hits == 1
    assert precision_at_k(metrics, 100) == pytest.approx(1 / 3)
    assert recall_at_k(metrics, 100) == 1.0


def test_average_precision_from_a_hand_checked_ranking() -> None:
    # positives at ranks 1 and 3 of 4: (1/1 + 2/3) / 2
    assert _metrics(_ids(1, 2, 3, 4), _ids(1, 3)).average_precision == pytest.approx(
        (1 + 2 / 3) / 2
    )
    assert _metrics(_ids(1, 2, 3, 4), _ids(1, 2)).average_precision == 1.0
    worst = _metrics(_ids(1, 2, 3, 4), _ids(3, 4)).average_precision
    assert worst == pytest.approx((1 / 3 + 2 / 4) / 2)


def test_an_origin_with_no_positive_has_no_recall_lift_or_average_precision() -> None:
    metrics = _metrics(_ids(1, 2, 3), [])
    assert metrics.positives == 0 and metrics.average_precision is None
    assert recall_at_k(metrics, 2) is None and lift_at_k(metrics, 2) is None
    assert precision_at_k(metrics, 2) == 0.0 and prevalence(metrics) == 0.0


def test_an_empty_ranking_has_no_precision() -> None:
    metrics = _metrics([], [])
    assert precision_at_k(metrics, 2) is None and prevalence(metrics) is None


def test_only_positives_in_the_ranking_count_so_a_subset_is_judged_on_its_own_positives() -> None:
    subset = _metrics(_ids(1, 2, 3), _ids(1, 99), ks=(3,))  # 99 is not in this ranking
    assert subset.positives == 1 and recall_at_k(subset, 3) == 1.0


def test_asking_for_a_k_that_was_not_computed_is_an_error() -> None:
    with pytest.raises(ValueError, match="k = 5"):
        precision_at_k(_metrics(_ids(1, 2), _ids(1)), 5)


def test_pooled_figures_sum_the_counts_across_origins() -> None:
    first = _metrics(_ids(1, 2, 3, 4), _ids(1, 4), ks=(2,))  # 1 hit in the top 2; 2 positives
    second = _metrics(_ids(5, 6, 7, 8, 9, 10), _ids(8), ks=(2,))  # 0 hits in the top 2; 1 positive
    both = [first, second]
    assert pooled_precision_at_k(both, 2) == pytest.approx(1 / 4)  # 1 hit over 2 + 2 taken
    assert pooled_recall_at_k(both, 2) == pytest.approx(1 / 3)  # 1 hit over 2 + 1 positives
    assert pooled_prevalence(both) == pytest.approx(3 / 10)
    assert pooled_lift_at_k(both, 2) == pytest.approx((1 / 4) / (3 / 10))


def test_pooled_average_precision_is_the_mean_over_origins_that_have_a_positive() -> None:
    first = _metrics(_ids(1, 2, 3), _ids(1))  # 1.0
    second = _metrics(_ids(4, 5, 6), _ids(6))  # 1/3
    empty = _metrics(_ids(7, 8, 9), [])  # undefined: left out
    assert pooled_average_precision([first, second, empty]) == pytest.approx((1 + 1 / 3) / 2)
    assert pooled_average_precision([empty]) is None


def test_pooled_figures_of_nothing_are_undefined() -> None:
    assert pooled_precision_at_k([], 2) is None and pooled_recall_at_k([], 2) is None
    assert pooled_prevalence([]) is None and pooled_lift_at_k([], 2) is None


# ---- the time-block interval ----------------------------------------------------------------


def _years_of_origins() -> list[OriginMetrics]:
    """Twelve origins, one in each quarter of three years; two in three have a hit in the top 2."""
    result: list[OriginMetrics] = []
    for index in range(12):
        origin = date(2023 + index // 4, 1 + 3 * (index % 4), 15)
        ranking = _ids(1, 2, 3, 4)
        positives = _ids(1) if index % 3 else _ids(4)
        result.append(evaluate_ranking(origin, ranking, positives, ks=(2,)))
    return result


def _precision_at_2(metrics: Sequence[OriginMetrics]) -> float | None:
    return pooled_precision_at_k(metrics, 2)


def test_the_interval_is_reproducible_from_its_seed_and_brackets_the_estimate() -> None:
    metrics = _years_of_origins()
    one = time_block_interval(metrics, _precision_at_2, seed=11)
    again = time_block_interval(metrics, _precision_at_2, seed=11)
    other = time_block_interval(metrics, _precision_at_2, seed=12)
    assert one == again
    assert one.low is not None and one.high is not None
    estimate = _precision_at_2(metrics)
    assert estimate is not None and one.low <= estimate <= one.high
    assert one.blocks == 12  # one origin in each of twelve different quarters
    assert one.valid == one.resamples == 1000 and one.level == 0.95
    assert other.low is not None and other.high is not None and other.valid == 1000


def test_origins_are_grouped_by_calendar_quarter() -> None:
    metrics = [
        evaluate_ranking(date(2023, 1, 5), _ids(1), _ids(1), ks=(1,)),
        evaluate_ranking(date(2023, 3, 31), _ids(1), _ids(1), ks=(1,)),  # same quarter as January
        evaluate_ranking(date(2023, 4, 1), _ids(1), _ids(1), ks=(1,)),
        evaluate_ranking(
            date(2024, 1, 5), _ids(1), _ids(1), ks=(1,)
        ),  # same quarter number, next year
    ]
    interval = time_block_interval(
        metrics, lambda ms: pooled_precision_at_k(ms, 1), seed=1, resamples=50
    )
    assert interval.blocks == 3


def test_a_single_time_block_gives_no_interval_and_says_why() -> None:
    metrics = [
        evaluate_ranking(date(2023, 1, 5), _ids(1, 2), _ids(1), ks=(2,)),
        evaluate_ranking(date(2023, 2, 5), _ids(1, 2), _ids(2), ks=(2,)),
    ]
    interval = time_block_interval(metrics, _precision_at_2, seed=1)
    assert interval == Interval(None, None, 1, 0, 1000, 0.95, "fewer than two time blocks")
    assert time_block_interval([], _precision_at_2, seed=1).blocks == 0


def test_an_interval_is_wider_when_the_blocks_disagree_and_zero_wide_when_they_agree() -> None:
    same = [
        evaluate_ranking(date(2023 + i // 4, 1 + 3 * (i % 4), 5), _ids(1, 2), _ids(1), ks=(2,))
        for i in range(8)
    ]
    flat = time_block_interval(same, _precision_at_2, seed=5)
    assert flat.low == flat.high == 0.5
    mixed = _years_of_origins()
    spread = time_block_interval(mixed, _precision_at_2, seed=5)
    assert spread.low is not None and spread.high is not None and spread.high > spread.low


def test_resamples_where_the_statistic_is_undefined_are_skipped_and_counted() -> None:
    metrics = _years_of_origins()

    def sometimes_undefined(sample: Sequence[OriginMetrics]) -> float | None:
        return None if len(sample) % 2 else _precision_at_2(sample)

    interval = time_block_interval(metrics, sometimes_undefined, seed=3, resamples=200)
    assert 0 < interval.valid <= interval.resamples == 200
    never = time_block_interval(metrics, lambda _: None, seed=3, resamples=20)
    assert never.low is None and never.valid == 0
    assert never.note == "the statistic was undefined in every resample"


def test_a_level_outside_zero_and_one_is_refused() -> None:
    for level in (0.0, 1.0, 1.5, -0.1):
        with pytest.raises(ValueError, match="between 0 and 1"):
            time_block_interval(_years_of_origins(), _precision_at_2, seed=1, level=level)
