"""The four baselines under the missing-value rule (ADR-0031 D5 and its amendment, rule 1)."""

from dataclasses import replace
from datetime import date, timedelta

import pytest

from app.realeval.baselines import (
    BASELINE_NAMES,
    CVSS,
    EPSS,
    RANDOM,
    VENDOR_PRIOR,
    VendorHistory,
    cvss_baseline,
    epss_baseline,
    group_by_model_version,
    neutral_score,
    random_baseline,
    rank_by_score,
    run_baselines,
    vendor_prior_baseline,
)
from app.realeval.records import CohortFeatures, EpssChoice, Exclusions, OriginDataset

from .factories import cve, facts, ref

T = date(2023, 6, 30)


def _feat(
    number: int,
    *,
    cvss: float | None = None,
    vendors: tuple[str, ...] = (),
    epss: float | None = None,
) -> CohortFeatures:
    return CohortFeatures(cve(number), T - timedelta(days=3), cvss, vendors, epss)


def _ds(
    features: list[CohortFeatures],
    *,
    positives: frozenset[str] = frozenset(),
    epss_version: str | None = None,
    origin: date = T,
) -> OriginDataset:
    choice = (
        EpssChoice(
            ref=ref(origin - timedelta(days=5), version=epss_version), lag_days=5, reason=None
        )
        if epss_version is not None
        else EpssChoice(ref=None, lag_days=None, reason="no_snapshot_on_or_before_origin")
    )
    return OriginDataset(
        origin=origin,
        cohort_start=origin - timedelta(days=30),
        horizon_days=90,
        features=tuple(features),
        positives=positives,
        exclusions=Exclusions(rejected=0, already_on_kev=0),
        epss=choice,
    )


def test_a_ranking_is_best_first_and_equal_scores_are_ordered_by_cve_id() -> None:
    scores = {cve(3): 0.5, cve(1): 0.5, cve(2): 0.9, cve(4): 0.1}
    assert rank_by_score(scores) == (cve(2), cve(1), cve(3), cve(4))


def test_the_neutral_score_is_the_median_of_the_scores_that_exist() -> None:
    assert neutral_score([9.0, 8.0, 2.0, 1.0]) == 5.0
    assert neutral_score([9.0, 5.0, 1.0]) == 5.0
    assert neutral_score([]) is None


# ---- random ---------------------------------------------------------------------------


def test_random_is_reproducible_depends_on_the_seed_and_not_on_the_order_the_cohort_is_held() -> (
    None
):
    cohort = [_feat(n) for n in range(1, 21)]
    one = random_baseline(_ds(cohort), seed=7)
    again = random_baseline(_ds(list(reversed(cohort))), seed=7)
    other = random_baseline(_ds(cohort), seed=8)
    assert one.ranking == again.ranking
    assert one.ranking != other.ranking
    assert sorted(one.ranking) == sorted(f.cve_id for f in cohort)
    assert one.computed and one.name == RANDOM and one.missing == 0
    assert len(one.present) == 20  # a random value is never missing


def test_random_orders_each_origin_independently() -> None:
    cohort = [_feat(n) for n in range(1, 21)]
    first = random_baseline(_ds(cohort, origin=T), seed=7)
    second = random_baseline(_ds(cohort, origin=T + timedelta(days=30)), seed=7)
    assert first.ranking != second.ranking


# ---- CVSS -----------------------------------------------------------------------------


def test_cvss_ranks_by_score_and_a_missing_value_takes_the_neutral_score_not_the_bottom() -> None:
    cohort = [
        _feat(1, cvss=9.0),
        _feat(2, cvss=8.0),
        _feat(3, cvss=None),
        _feat(4, cvss=2.0),
        _feat(5, cvss=1.0),
    ]
    run = cvss_baseline(_ds(cohort))
    assert run.computed and run.name == CVSS
    assert run.neutral == 5.0  # the median of 9, 8, 2, and 1
    assert run.ranking == (
        cve(1),
        cve(2),
        cve(3),
        cve(4),
        cve(5),
    )  # the missing one is in the middle
    assert run.ranking[-1] != cve(3)
    assert run.missing == 1
    assert run.present == {cve(1), cve(2), cve(4), cve(5)}
    assert run.ranking_present == (cve(1), cve(2), cve(4), cve(5))  # the like-with-like view


def test_a_baseline_that_ranked_missing_values_last_would_beat_one_that_does_not() -> None:
    """The shortcut the rule removes.

    Positives 4 and 5 and negative 1 all score 5.0; negatives 2, 3, and 6 have no score. Ranking the
    missing ones last pulls both positives into the top three. The neutral score ties everyone, so
    nothing is gained from which CVEs NVD has analyzed."""
    cohort = [
        _feat(1, cvss=5.0),
        _feat(2, cvss=None),
        _feat(3, cvss=None),
        _feat(4, cvss=5.0),
        _feat(5, cvss=5.0),
        _feat(6, cvss=None),
    ]
    positives = {cve(4), cve(5)}
    run = cvss_baseline(_ds(cohort, positives=frozenset(positives)))
    assert run.ranking == tuple(cve(n) for n in range(1, 7))  # one tie, broken by CVE id
    assert len(positives & set(run.ranking[:3])) == 0  # nothing is gained from who NVD analyzed
    bottom_rule = [cve(1), cve(4), cve(5), cve(2), cve(3), cve(6)]  # what ADR-0031 D5 first said
    assert len(positives & set(bottom_rule[:3])) == 2


def test_cvss_with_no_score_in_the_cohort_is_not_computed() -> None:
    run = cvss_baseline(_ds([_feat(1), _feat(2)]))
    assert not run.computed and run.reason == "no_feature_values"
    assert run.ranking == () and run.neutral is None


# ---- EPSS -----------------------------------------------------------------------------


def test_epss_without_a_snapshot_is_not_computed_with_the_builders_reason() -> None:
    run = epss_baseline(_ds([_feat(1, epss=0.5)]))
    assert not run.computed and run.name == EPSS
    assert run.reason == "no_snapshot_on_or_before_origin"
    assert run.model_version is None and run.ranking == ()


def test_epss_ranks_by_score_gives_the_neutral_score_to_a_cve_not_in_the_snapshot() -> None:
    cohort = [_feat(1, epss=0.9), _feat(2, epss=None), _feat(3, epss=0.1), _feat(4, epss=0.3)]
    run = epss_baseline(_ds(cohort, epss_version="v2023.03.07"))
    assert run.computed and run.model_version == "v2023.03.07"
    assert run.neutral == 0.3  # the median of 0.9, 0.3, and 0.1
    assert run.ranking == (
        cve(1),
        cve(2),
        cve(4),
        cve(3),
    )  # the missing one ties 0.3, ordered by id
    assert run.missing == 1 and run.present == {cve(1), cve(3), cve(4)}


def test_epss_with_a_snapshot_but_no_scores_for_the_cohort_is_not_computed() -> None:
    run = epss_baseline(_ds([_feat(1), _feat(2)], epss_version="v2023.03.07"))
    assert not run.computed and run.reason == "no_feature_values"
    assert run.model_version == "v2023.03.07"


def test_epss_runs_are_grouped_by_model_version_and_never_pooled_across_one() -> None:
    cohort = [_feat(1, epss=0.5)]
    v3 = epss_baseline(_ds(cohort, epss_version="v2023.03.07", origin=T))
    v4 = epss_baseline(_ds(cohort, epss_version="v2025.03.17", origin=T + timedelta(days=900)))
    other = cvss_baseline(_ds([_feat(1, cvss=5.0)]))
    groups = group_by_model_version([v3, v4, other])
    assert set(groups) == {"v2023.03.07", "v2025.03.17", None}
    assert groups["v2023.03.07"] == [v3] and groups["v2025.03.17"] == [v4]


# ---- vendor prior ---------------------------------------------------------------------


def _history() -> tuple[VendorHistory, dict[str, date]]:
    items = [
        facts(1, date(2023, 1, 10), vendors=("acme",)),  # on KEV from 2023-02-01
        facts(2, date(2023, 2, 10), vendors=("acme",)),  # never on KEV
        facts(3, date(2023, 3, 10), vendors=("acme",)),  # added to KEV only on 2023-07-15
        facts(4, date(2023, 4, 1), vendors=("acme",), rejected=True),  # rejected: ignored
        facts(5, T, vendors=("acme",)),  # published on the origin: not earlier than it
        facts(6, date(2023, 8, 1), vendors=("acme",)),  # published after the origin
        facts(7, date(2023, 5, 1), vendors=("gamma",)),  # added to KEV before NVD published it
        facts(8, date(2023, 2, 1), vendors=("beta",)),  # a vendor with no KEV CVE at all
    ]
    kev = {
        cve(1): date(2023, 2, 1),
        cve(3): date(2023, 7, 15),
        cve(4): date(2023, 4, 5),
        cve(7): date(2023, 4, 20),
    }
    return VendorHistory({f.cve_id: f for f in items}, kev), kev


def test_the_vendor_rate_is_kev_cves_over_all_earlier_cves_of_the_vendor() -> None:
    history, _ = _history()
    # earlier CVEs: 1, 2, 3 (4 is rejected, 5 and 6 are not earlier); on KEV by T: only CVE 1
    assert history.rate("acme", T) == pytest.approx(1 / 3)
    assert history.rate("beta", T) == 0.0  # known, and none of its CVEs is on KEV
    assert (
        history.rate("gamma", T) == 1.0
    )  # published 2023-05-01, listed 2023-04-20: counts once published


def test_a_cve_published_before_the_origin_but_added_after_it_is_in_the_denominator_only() -> None:
    history, _ = _history()
    assert history.rate("acme", T) == pytest.approx(1 / 3)  # CVE 3 is not yet listed at T
    later = date(2023, 8, 1)  # CVE 3 (listed 2023-07-15) and CVE 5 (published 2023-06-30) now count
    assert history.rate("acme", later) == pytest.approx(2 / 4)


def test_a_vendor_with_no_earlier_cves_has_no_rate_not_a_zero() -> None:
    history, _ = _history()
    assert (
        history.rate("acme", date(2023, 1, 10)) is None
    )  # its first CVE is published on the origin
    assert history.rate("nobody", T) is None


def test_the_vendor_prior_ranks_by_the_vendors_rate_with_the_neutral_score_for_the_rest() -> None:
    history, _ = _history()
    cohort = [
        _feat(21, vendors=("acme",)),  # 1/3
        _feat(22, vendors=("beta",)),  # 0.0
        _feat(23, vendors=("nobody",)),  # no history: neutral
        _feat(24, vendors=()),  # no vendor: neutral
        _feat(25, vendors=("gamma",)),  # 1.0
        _feat(26, vendors=("beta", "acme")),  # the highest of its vendors: 1/3
    ]
    run = vendor_prior_baseline(_ds(cohort), history)
    assert run.computed and run.name == VENDOR_PRIOR
    assert run.neutral == pytest.approx(1 / 3)  # the median of 1/3, 0, 1, and 1/3
    assert run.ranking[0] == cve(25)
    assert run.ranking[-1] == cve(22)  # a known vendor with no KEV CVE ranks below the neutral ones
    assert run.ranking[1:5] == (
        cve(21),
        cve(23),
        cve(24),
        cve(26),
    )  # tied at the neutral score, by id
    assert run.missing == 2 and run.present == {cve(21), cve(22), cve(25), cve(26)}


def test_the_vendor_prior_uses_only_what_was_known_at_the_origin() -> None:
    history, _ = _history()
    cohort = [_feat(21, vendors=("acme",)), _feat(22, vendors=("gamma",))]
    early = vendor_prior_baseline(_ds(cohort, origin=date(2023, 4, 1)), history)
    # at 2023-04-01 gamma has no earlier CVE (its CVE is published 2023-05-01): neutral, not 1.0
    assert early.present == {cve(21)}
    assert history.rate("acme", date(2023, 4, 1)) == pytest.approx(
        1 / 3
    )  # CVEs 1, 2, and 3 earlier


# ---- every baseline ---------------------------------------------------------------------


def _cohort() -> list[CohortFeatures]:
    return [
        _feat(1, cvss=9.8, vendors=("acme",), epss=0.7),
        _feat(2, cvss=None, vendors=("beta",), epss=None),
        _feat(3, cvss=4.0, vendors=(), epss=0.1),
        _feat(4, cvss=7.5, vendors=("gamma",), epss=0.4),
        _feat(5, cvss=5.0, vendors=("acme", "beta"), epss=0.2),
    ]


def test_no_baseline_reads_the_label_so_other_positives_give_the_same_ranking() -> None:
    history, _ = _history()
    base = _ds(_cohort(), epss_version="v2023.03.07")
    flipped = replace(base, positives=frozenset({cve(1), cve(2), cve(3)}))
    nothing = replace(base, positives=frozenset())
    reference = run_baselines(base, history, random_seed=3)
    assert run_baselines(flipped, history, random_seed=3) == reference  # rule L1
    assert run_baselines(nothing, history, random_seed=3) == reference


def test_no_baseline_depends_on_the_order_the_cohort_is_held_in() -> None:
    history, _ = _history()
    base = _ds(_cohort(), epss_version="v2023.03.07")
    reversed_cohort = replace(base, features=tuple(reversed(base.features)))
    assert run_baselines(reversed_cohort, history, random_seed=3) == run_baselines(
        base, history, random_seed=3
    )


def test_run_baselines_returns_the_four_in_a_fixed_order_and_epss_waits_for_a_snapshot() -> None:
    history, _ = _history()
    runs = run_baselines(_ds(_cohort()), history, random_seed=1)
    assert tuple(run.name for run in runs) == BASELINE_NAMES
    by_name = {run.name: run for run in runs}
    assert not by_name[EPSS].computed and by_name[EPSS].reason == "no_snapshot_on_or_before_origin"
    assert all(by_name[name].computed for name in (RANDOM, CVSS, VENDOR_PRIOR))
    assert all(set(run.ranking) <= {f.cve_id for f in _cohort()} for run in runs)
