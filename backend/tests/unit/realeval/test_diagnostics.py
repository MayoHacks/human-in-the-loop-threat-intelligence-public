"""Coverage by label: does a feature's presence, not its value, carry the label?"""

from collections.abc import Sequence
from datetime import date, timedelta

from app.realeval.diagnostics import (
    PRESENCE_FEATURES,
    FeatureCoverage,
    coverage_by_label,
    dataset_coverage_by_label,
)
from app.realeval.records import CohortFeatures, Dataset, EpssChoice, Exclusions, OriginDataset

from .factories import cve, facts, inputs

T = date(2023, 6, 30)


def _features(
    number: int, *, vendors: tuple[str, ...], cvss: float | None, epss: float | None
) -> CohortFeatures:
    return CohortFeatures(cve(number), T - timedelta(days=3), cvss, vendors, epss)


def _origin(rows: Sequence[tuple[int, tuple[str, ...], float | None, bool]]) -> OriginDataset:
    return OriginDataset(
        origin=T,
        cohort_start=T - timedelta(days=30),
        horizon_days=90,
        features=tuple(_features(n, vendors=v, cvss=c, epss=None) for n, v, c, _ in rows),
        positives=frozenset(cve(n) for n, _, _, positive in rows if positive),
        exclusions=Exclusions(rejected=0, already_on_kev=0),
        epss=EpssChoice(ref=None, lag_days=None, reason="no_snapshot_on_or_before_origin"),
    )


def test_a_feature_present_on_every_positive_but_few_negatives_shows_a_large_gap() -> None:
    rows = [
        (1, ("a",), 7.0, True),
        (2, ("b",), 8.0, True),
        (3, ("c",), 5.0, False),
        (4, (), None, False),
        (5, (), None, False),
        (6, (), 4.0, False),
    ]
    by_feature = {c.feature: c for c in coverage_by_label([_origin(rows)])}
    vendors = by_feature["vendors"]
    assert (vendors.positives_present, vendors.positives_total) == (2, 2)
    assert (vendors.negatives_present, vendors.negatives_total) == (1, 4)
    assert vendors.positive_rate == 1.0 and vendors.negative_rate == 0.25
    assert vendors.gap == 0.75
    cvss = by_feature["cvss_v31_base_score"]
    assert cvss.positive_rate == 1.0 and cvss.negative_rate == 0.5 and cvss.gap == 0.5


def test_a_feature_with_the_same_coverage_in_both_groups_has_no_gap() -> None:
    rows = [
        (1, ("a",), 7.0, True),
        (2, (), 8.0, True),
        (3, ("c",), 5.0, False),
        (4, (), 4.0, False),
    ]
    vendors = {c.feature: c for c in coverage_by_label([_origin(rows)])}["vendors"]
    assert vendors.gap == 0.0


def test_the_epss_score_is_counted_and_an_absent_one_is_not_present() -> None:
    by_feature = {c.feature: c for c in coverage_by_label([_origin([(1, ("a",), 1.0, True)])])}
    assert by_feature["epss"].positives_present == 0 and by_feature["epss"].positives_total == 1
    assert set(by_feature) == set(PRESENCE_FEATURES)


def test_an_empty_group_has_no_rate_and_no_gap() -> None:
    only_negatives = {c.feature: c for c in coverage_by_label([_origin([(1, ("a",), 1.0, False)])])}
    vendors = only_negatives["vendors"]
    assert vendors.positive_rate is None and vendors.gap is None and vendors.negative_rate == 1.0
    assert FeatureCoverage("x", 0, 0, 0, 0).gap is None


def test_coverage_is_pooled_over_all_origins_of_a_dataset() -> None:
    first = _origin([(1, ("a",), 7.0, True), (2, (), None, False)])
    second = _origin([(3, (), None, True), (4, ("d",), 3.0, False)])
    dataset = Dataset(
        inputs=inputs(), cohort_days=30, horizon_days=90, origins=(first, second), skipped=()
    )
    vendors = {c.feature: c for c in dataset_coverage_by_label(dataset)}["vendors"]
    assert (vendors.positives_present, vendors.positives_total) == (1, 2)
    assert (vendors.negatives_present, vendors.negatives_total) == (1, 2)
    assert facts(1, T).cve_id == cve(1)  # the factories agree on the id format
