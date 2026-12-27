"""The as-of dataset builder (ADR-0031 D2, D3; leakage rules L1 to L6, L9, L10).

For each prediction date T it builds the **cohort**: CVEs published in ``[T - 30 days, T)``, not
Rejected, and not on KEV at T. The **label** is kept apart: a positive is a cohort CVE that KEV
added in ``(T, T + H]``. The features a ranking may read are the CVE id, the published date, the
CVSS v3.1 base score and the vendors (both NVD **current-state**, see ``CveFacts``), and the EPSS
score from the latest snapshot dated on or before T. Nothing KEV-derived is a feature.

An origin whose horizon is not yet mature on the catalog's release date is skipped and the skip is
recorded (right-censoring). Pure over the values it is given; ``sources.py`` reads the snapshots."""

import bisect
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Protocol

from app.realeval.asof import choose_epss, cohort_window, latest_mature_origin, origins
from app.realeval.records import (
    COHORT_DAYS,
    EPSS_MAX_LAG_DAYS,
    FIRST_ORIGIN,
    HORIZON_DAYS,
    STEP_DAYS,
    WINDOW_START,
    CohortFeatures,
    CveFacts,
    Dataset,
    EpssChoice,
    EpssRef,
    Exclusions,
    Inputs,
    OriginDataset,
    OriginSkip,
)


class EpssSource(Protocol):
    """Where EPSS snapshots and their scores come from."""

    def refs(self) -> Sequence[EpssRef]: ...

    def scores(self, ref: EpssRef) -> Mapping[str, float]: ...


def build_origin(
    origin: date,
    *,
    sorted_facts: Sequence[CveFacts],
    published_dates: Sequence[date],
    kev_added: Mapping[str, date],
    horizon_days: int,
    cohort_days: int,
    epss: EpssSource,
    epss_refs: Sequence[EpssRef],
) -> OriginDataset:
    """One origin's cohort, features, and positives. ``sorted_facts`` is ordered by published date
    and ``published_dates`` is the matching list of dates (so the window is found by bisection)."""
    start, end = cohort_window(origin, cohort_days)
    low = bisect.bisect_left(published_dates, start)
    high = bisect.bisect_left(published_dates, end)
    window = sorted_facts[low:high]

    rejected = 0
    already_listed = 0
    members: list[CveFacts] = []
    for facts in window:
        if facts.rejected:
            rejected += 1
            continue
        added = kev_added.get(facts.cve_id)
        if added is not None and added <= origin:
            already_listed += 1
            continue
        members.append(facts)
    members.sort(key=lambda facts: facts.cve_id)

    choice: EpssChoice = choose_epss(origin, epss_refs, max_lag_days=EPSS_MAX_LAG_DAYS)
    scores: Mapping[str, float] = epss.scores(choice.ref) if choice.ref is not None else {}
    horizon_end = origin + timedelta(days=horizon_days)

    features = tuple(
        CohortFeatures(
            cve_id=facts.cve_id,
            published=facts.published,
            cvss_v31_base_score=facts.cvss_v31_base_score,
            vendors=facts.vendors,
            epss=scores.get(facts.cve_id),
        )
        for facts in members
    )
    positives = frozenset(
        facts.cve_id
        for facts in members
        if (added := kev_added.get(facts.cve_id)) is not None and origin < added <= horizon_end
    )
    return OriginDataset(
        origin=origin,
        cohort_start=start,
        horizon_days=horizon_days,
        features=features,
        positives=positives,
        exclusions=Exclusions(rejected=rejected, already_on_kev=already_listed),
        epss=choice,
    )


def build_dataset(
    *,
    facts: Mapping[str, CveFacts],
    kev_added: Mapping[str, date],
    kev_released: date,
    inputs: Inputs,
    epss: EpssSource,
    first_origin: date = FIRST_ORIGIN,
    window_start: date = WINDOW_START,
    horizon_days: int = HORIZON_DAYS,
    cohort_days: int = COHORT_DAYS,
    step_days: int = STEP_DAYS,
) -> Dataset:
    """Every origin from ``first_origin`` whose horizon is mature, and a record of each one that is
    not.

    Origins whose cohort would start before ``window_start`` are skipped with a reason, and so are
    origins whose horizon runs past the catalog's release date (``horizon_not_matured``)."""
    ordered = sorted(facts.values(), key=lambda f: (f.published, f.cve_id))
    published_dates = [f.published for f in ordered]
    refs = tuple(epss.refs())
    last_mature = latest_mature_origin(kev_released, horizon_days)

    built: list[OriginDataset] = []
    skipped: list[OriginSkip] = []
    for origin in origins(first_origin, kev_released, step_days=step_days, cohort_days=cohort_days):
        if origin - timedelta(days=cohort_days) < window_start:
            skipped.append(OriginSkip(origin, "cohort_before_window"))
        elif origin > last_mature:
            skipped.append(OriginSkip(origin, "horizon_not_matured"))
        else:
            built.append(
                build_origin(
                    origin,
                    sorted_facts=ordered,
                    published_dates=published_dates,
                    kev_added=kev_added,
                    horizon_days=horizon_days,
                    cohort_days=cohort_days,
                    epss=epss,
                    epss_refs=refs,
                )
            )
    return Dataset(
        inputs=inputs,
        cohort_days=cohort_days,
        horizon_days=horizon_days,
        origins=tuple(built),
        skipped=tuple(skipped),
    )
