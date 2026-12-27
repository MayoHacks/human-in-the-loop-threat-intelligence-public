"""The as-of dataset builder: cohort, label, exclusions, features, censoring (ADR-0031 D2, D3)."""

from datetime import date, timedelta
from typing import Any

import pytest

from app.realeval.dataset import build_dataset, build_origin
from app.realeval.leakage import assert_features_clean
from app.realeval.records import (
    FEATURE_FIELDS,
    CohortFeatures,
    CveFacts,
    Dataset,
    OriginDataset,
)

from .factories import SHA_A, FakeEpss, cve, facts, inputs, ref

T = date(2023, 6, 30)
H = 90


def _build(
    items: list[CveFacts],
    kev: dict[str, date],
    *,
    epss: FakeEpss | None = None,
    origin: date = T,
) -> OriginDataset:
    ordered = sorted(items, key=lambda f: (f.published, f.cve_id))
    source = epss or FakeEpss()
    return build_origin(
        origin,
        sorted_facts=ordered,
        published_dates=[f.published for f in ordered],
        kev_added=kev,
        horizon_days=H,
        cohort_days=30,
        epss=source,
        epss_refs=tuple(source.refs()),
    )


def test_the_cohort_is_the_cves_published_in_the_thirty_days_before_the_origin() -> None:
    items = [
        facts(1, T - timedelta(days=31)),  # one day before the window opens
        facts(2, T - timedelta(days=30)),  # the first day of the window: included
        facts(3, T - timedelta(days=1)),  # the last day of the window: included
        facts(4, T),  # the origin itself: not yet published as of T
        facts(5, T + timedelta(days=5)),
    ]
    dataset = _build(items, {})
    assert [f.cve_id for f in dataset.features] == [cve(2), cve(3)]
    assert dataset.cohort_start == T - timedelta(days=30)


def test_the_label_window_is_after_the_origin_up_to_and_including_the_horizon() -> None:
    items = [facts(n, T - timedelta(days=10)) for n in range(1, 7)]
    kev = {
        cve(1): T,  # added on the origin: already listed at T, so excluded, not a positive
        cve(2): T + timedelta(days=1),  # the first day of the label window: positive
        cve(3): T + timedelta(days=H),  # the last day of the label window: positive
        cve(4): T + timedelta(days=H + 1),  # one day too late: a negative
        # cve(5) is never on KEV: a negative
    }
    dataset = _build(items, kev)
    assert dataset.positives == {cve(2), cve(3)}
    assert {f.cve_id for f in dataset.features} == {cve(2), cve(3), cve(4), cve(5), cve(6)}
    assert dataset.exclusions.already_on_kev == 1
    assert cve(1) not in {f.cve_id for f in dataset.features}


def test_a_cve_already_on_kev_before_it_was_published_is_excluded_and_counted() -> None:
    items = [facts(1, T - timedelta(days=5))]
    dataset = _build(items, {cve(1): T - timedelta(days=20)})  # NVD published it after KEV added it
    assert dataset.cohort_size == 0 and dataset.exclusions.already_on_kev == 1


def test_rejected_cves_are_excluded_and_counted() -> None:
    items = [
        facts(1, T - timedelta(days=5), rejected=True),
        facts(2, T - timedelta(days=5)),
    ]
    dataset = _build(items, {cve(1): T + timedelta(days=3)})  # a rejected CVE is never a positive
    assert [f.cve_id for f in dataset.features] == [cve(2)]
    assert dataset.positives == frozenset()
    assert dataset.exclusions.rejected == 1


def test_the_label_is_a_separate_set_and_no_feature_reads_kev() -> None:
    assert FEATURE_FIELDS == ("cve_id", "published", "cvss_v31_base_score", "vendors", "epss")
    assert_features_clean(FEATURE_FIELDS)  # rule L1: nothing here names a KEV value
    sample = CohortFeatures(cve(1), T, 5.0, ("example",), None)
    assert not any("kev" in name or "positive" in name or "label" in name for name in dir(sample))
    dataset = _build([facts(1, T - timedelta(days=3))], {cve(1): T + timedelta(days=3)})
    assert dataset.positives == {cve(1)}  # the answer lives only here, apart from the features


def test_features_carry_the_facts_and_the_epss_score_from_the_chosen_snapshot() -> None:
    snapshot = ref(T - timedelta(days=7), SHA_A, "v2023.03.01")
    epss = FakeEpss({snapshot: {cve(1): 0.25}})
    items = [
        facts(1, T - timedelta(days=3), cvss=9.8, vendors=("a", "b")),
        facts(2, T - timedelta(days=4)),
    ]
    dataset = _build(items, {}, epss=epss)
    by_id = {f.cve_id: f for f in dataset.features}
    assert by_id[cve(1)].epss == 0.25 and by_id[cve(1)].cvss_v31_base_score == 9.8
    assert by_id[cve(1)].vendors == ("a", "b")
    assert by_id[cve(2)].epss is None  # in the cohort but absent from that snapshot
    assert dataset.epss.ref == snapshot and dataset.epss.lag_days == 7
    assert dataset.epss.ref is not None and dataset.epss.ref.model_version == "v2023.03.01"
    assert epss.loaded == [snapshot]


def test_a_snapshot_dated_after_the_origin_is_never_read() -> None:
    later = ref(T + timedelta(days=1), SHA_A)
    epss = FakeEpss({later: {cve(1): 0.99}})
    dataset = _build([facts(1, T - timedelta(days=3))], {}, epss=epss)
    assert dataset.epss.ref is None and dataset.epss.reason == "no_snapshot_on_or_before_origin"
    assert dataset.features[0].epss is None
    assert epss.loaded == []  # the future file was not even opened (rule L2)


def test_features_are_ordered_by_cve_id_so_a_build_is_reproducible() -> None:
    items = [facts(n, T - timedelta(days=3)) for n in (9, 3, 7, 1)]
    one = _build(items, {})
    two = _build(list(reversed(items)), {})
    assert [f.cve_id for f in one.features] == [cve(1), cve(3), cve(7), cve(9)]
    assert one == two


def _dataset(items: list[CveFacts], kev: dict[str, date], released: date, **kwargs: Any) -> Dataset:
    return build_dataset(
        facts={f.cve_id: f for f in items},
        kev_added=kev,
        kev_released=released,
        inputs=inputs(),
        epss=FakeEpss(),
        **kwargs,
    )


def test_an_origin_whose_horizon_is_not_mature_is_skipped_and_recorded() -> None:
    released = date(2023, 10, 1)
    result = _dataset([], {}, released, first_origin=date(2023, 5, 1))
    built = [o.origin for o in result.origins]
    skipped = {s.origin: s.reason for s in result.skipped}
    assert built == [date(2023, 5, 1), date(2023, 5, 31), date(2023, 6, 30)]  # T + 90 <= released
    assert all(o + timedelta(days=90) <= released for o in built)
    assert skipped == {
        date(2023, 7, 30): "horizon_not_matured",
        date(2023, 8, 29): "horizon_not_matured",
        date(2023, 9, 28): "horizon_not_matured",
    }


def test_an_origin_whose_cohort_starts_before_the_window_is_skipped() -> None:
    result = _dataset([], {}, date(2023, 12, 1), first_origin=date(2023, 4, 1))
    assert result.skipped[0].origin == date(2023, 4, 1)
    assert result.skipped[0].reason == "cohort_before_window"  # 2023-03-02 is before 2023-03-07
    assert result.origins[0].origin == date(2023, 5, 1)


def test_no_cve_is_in_more_than_one_origin_cohort() -> None:
    start = date(2023, 4, 1)
    items = [facts(n, start + timedelta(days=n)) for n in range(1, 400)]
    result = _dataset(items, {}, date(2025, 1, 1), first_origin=date(2023, 5, 1))
    seen: set[str] = set()
    for origin in result.origins:
        ids = {f.cve_id for f in origin.features}
        assert not ids & seen  # rule L4
        seen |= ids
    assert len(result.origins) > 10 and len(seen) > 300


def test_a_step_shorter_than_the_cohort_cannot_build_a_dataset() -> None:
    with pytest.raises(ValueError, match="shorter than the cohort"):
        _dataset([], {}, date(2025, 1, 1), step_days=20)


def test_the_inputs_and_exclusion_counts_are_recorded_with_the_dataset() -> None:
    items = [facts(1, date(2023, 5, 20), rejected=True), facts(2, date(2023, 5, 21))]
    result = _dataset(items, {cve(2): date(2023, 5, 25)}, date(2023, 10, 1))
    assert result.inputs == inputs()  # the snapshot hashes and the KEV catalog version (L6, L9)
    first = result.origins[1]  # the origin of 2023-05-31 covers 2023-05-01 .. 2023-05-30
    assert first.exclusions.rejected == 1 and first.exclusions.already_on_kev == 1
    assert result.horizon_days == 90 and result.cohort_days == 30
