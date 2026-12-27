"""The as-of rules: origins, windows, the EPSS snapshot used, and the development/holdout split."""

from datetime import date, timedelta

import pytest

from app.realeval.asof import (
    HoldoutNotAllowedError,
    choose_epss,
    cohort_window,
    latest_mature_origin,
    origins,
    select_origins,
    split_origins,
)

from .factories import SHA_A, SHA_B, ref


def test_origins_are_one_step_apart_and_include_the_last_date() -> None:
    result = origins(date(2023, 5, 1), date(2023, 7, 30), step_days=30, cohort_days=30)
    assert result == (date(2023, 5, 1), date(2023, 5, 31), date(2023, 6, 30), date(2023, 7, 30))


def test_a_step_shorter_than_the_cohort_window_is_refused_so_a_cve_cannot_sit_in_two_origins() -> (
    None
):
    with pytest.raises(ValueError, match="shorter than the cohort"):
        origins(date(2023, 5, 1), date(2024, 1, 1), step_days=29, cohort_days=30)  # rule L4


def test_the_cohort_window_is_half_open_and_consecutive_windows_do_not_share_a_day() -> None:
    first = cohort_window(date(2023, 5, 31), 30)
    second = cohort_window(date(2023, 6, 30), 30)
    assert first == (date(2023, 5, 1), date(2023, 5, 31))
    assert (
        second[0] == first[1]
    )  # the end of one window is the start of the next, which is exclusive


def test_the_latest_mature_origin_leaves_the_whole_horizon_inside_the_catalog() -> None:
    released = date(2026, 11, 20)
    last = latest_mature_origin(released, 90)
    assert last == date(2026, 8, 22)
    assert last + timedelta(days=90) <= released < last + timedelta(days=91)


def test_the_latest_snapshot_on_or_before_the_origin_is_chosen_with_its_model_version() -> None:
    older = ref(date(2023, 5, 1), SHA_A, "v2023.03.01")
    newer = ref(date(2023, 5, 20), SHA_B, "v2023.03.01")
    choice = choose_epss(date(2023, 6, 1), [older, newer])
    assert choice.ref == newer and choice.lag_days == 12 and choice.reason is None
    assert choice.ref is not None and choice.ref.model_version == "v2023.03.01"


def test_a_snapshot_dated_after_the_origin_is_never_used() -> None:
    before = ref(date(2023, 5, 25), SHA_A)
    after = ref(date(2023, 6, 2), SHA_B)  # one day after the origin: it knows the future (rule L2)
    assert choose_epss(date(2023, 6, 1), [before, after]).ref == before
    only_later = choose_epss(date(2023, 6, 1), [after])
    assert only_later.ref is None and only_later.reason == "no_snapshot_on_or_before_origin"


def test_a_snapshot_dated_on_the_origin_is_used_and_one_at_the_lag_limit_is_used() -> None:
    assert choose_epss(date(2023, 6, 1), [ref(date(2023, 6, 1))]).lag_days == 0
    at_limit = choose_epss(date(2023, 6, 1), [ref(date(2023, 5, 1))])  # exactly 31 days before
    assert at_limit.lag_days == 31 and at_limit.ref is not None


def test_a_snapshot_too_old_is_not_used_and_says_so_instead_of_going_stale() -> None:
    choice = choose_epss(date(2023, 6, 1), [ref(date(2023, 4, 30))])  # 32 days before
    assert choice.ref is None and choice.reason == "latest_snapshot_too_old"
    assert choice.lag_days == 32


def test_with_no_snapshots_at_all_the_reason_is_recorded() -> None:
    choice = choose_epss(date(2023, 6, 1), [])
    assert choice.ref is None and choice.reason == "no_snapshot_on_or_before_origin"


def test_two_snapshots_on_the_same_date_are_chosen_deterministically() -> None:
    low = ref(date(2023, 5, 30), SHA_A)
    high = ref(date(2023, 5, 30), SHA_B)
    assert choose_epss(date(2023, 6, 1), [low, high]).ref == high
    assert choose_epss(date(2023, 6, 1), [high, low]).ref == high


def _twelve() -> tuple[date, ...]:
    last = date(2023, 5, 1) + timedelta(days=30 * 11)
    return origins(date(2023, 5, 1), last, step_days=30, cohort_days=30)


def test_the_holdout_is_the_last_origins_and_development_keeps_a_gap_of_the_horizon() -> None:
    every = _twelve()
    split = split_origins(every, holdout_count=3, horizon_days=90)
    assert split.holdout == every[-3:]
    first_holdout = split.holdout[0]
    for origin in split.development:  # rule L3: no development label window reaches the holdout
        assert origin + timedelta(days=90) <= first_holdout
    assert split.purged == every[7:9]
    assert set(split.development) | set(split.purged) | set(split.holdout) == set(every)
    assert not set(split.development) & set(split.purged)


def test_no_holdout_keeps_every_origin_for_development() -> None:
    every = _twelve()
    split = split_origins(every, holdout_count=0, horizon_days=90)
    assert split.development == every and split.holdout == () and split.purged == ()


def test_a_holdout_larger_than_the_origins_is_refused() -> None:
    with pytest.raises(ValueError, match="holdout count"):
        split_origins(_twelve(), holdout_count=13, horizon_days=90)


def test_the_holdout_is_refused_unless_this_is_the_final_evaluation() -> None:
    split = split_origins(_twelve(), holdout_count=3, horizon_days=90)
    assert select_origins(split, "development") == split.development
    with pytest.raises(HoldoutNotAllowedError):  # rule L7
        select_origins(split, "holdout")
    assert select_origins(split, "holdout", final=True) == split.holdout
