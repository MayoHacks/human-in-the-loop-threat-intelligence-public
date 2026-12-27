"""The as-of rules: origins, windows, the EPSS snapshot to use, and the development/holdout split.

Pure functions over dates (ADR-0031 D2, D4, D5; leakage rules L2 to L5 and L7 of the design note).
Nothing here reads a file or the clock."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from app.realeval.records import EPSS_MAX_LAG_DAYS, EpssChoice, EpssRef


class HoldoutNotAllowedError(Exception):
    """The holdout origins were asked for outside the single final evaluation (rule L7)."""

    def __init__(self) -> None:
        super().__init__("The holdout origins are evaluated once, at closeout, and not otherwise.")


def origins(first: date, last: date, *, step_days: int, cohort_days: int) -> tuple[date, ...]:
    """The prediction dates from ``first`` to ``last`` inclusive, ``step_days`` apart.

    ``step_days`` may not be shorter than ``cohort_days``: otherwise two cohorts would share a CVE,
    and a CVE would sit in more than one origin (rule L4)."""
    if step_days < cohort_days:
        raise ValueError("The step between origins may not be shorter than the cohort window.")
    result: list[date] = []
    current = first
    while current <= last:
        result.append(current)
        current += timedelta(days=step_days)
    return tuple(result)


def cohort_window(origin: date, cohort_days: int) -> tuple[date, date]:
    """``[start, origin)``: published on or after ``start`` and strictly before the origin."""
    return origin - timedelta(days=cohort_days), origin


def latest_mature_origin(kev_released: date, horizon_days: int) -> date:
    """The last origin whose label window ``(T, T + H]`` is complete on the catalog release date."""
    return kev_released - timedelta(days=horizon_days)


def choose_epss(
    origin: date, refs: Sequence[EpssRef], *, max_lag_days: int = EPSS_MAX_LAG_DAYS
) -> EpssChoice:
    """The latest EPSS snapshot dated **on or before** the origin, or the reason there is none.

    A snapshot dated after the origin is never chosen (rule L2), and an old one is not used either:
    one more than ``max_lag_days`` before the origin gives ``reason`` instead of a stale score. The
    choice carries the snapshot's model version so scores are never pooled across versions (L5)."""
    dated = [ref for ref in refs if ref.score_date <= origin]
    if not dated:
        return EpssChoice(ref=None, lag_days=None, reason="no_snapshot_on_or_before_origin")
    best = max(dated, key=lambda ref: (ref.score_date, ref.sha256))
    lag = (origin - best.score_date).days
    if lag > max_lag_days:
        return EpssChoice(ref=None, lag_days=lag, reason="latest_snapshot_too_old")
    return EpssChoice(ref=best, lag_days=lag, reason=None)


@dataclass(frozen=True, slots=True)
class OriginSplit:
    """Development origins, the reserved holdout, and the origins purged to keep a gap."""

    development: tuple[date, ...]
    holdout: tuple[date, ...]
    purged: tuple[date, ...]


def split_origins(
    all_origins: Sequence[date], *, holdout_count: int, horizon_days: int
) -> OriginSplit:
    """Reserve the last ``holdout_count`` origins and keep a gap of at least the horizon before
    them.

    A development origin whose label window ``(T, T + H]`` reaches the first holdout prediction date
    is purged, so no label used in development is decided by an outcome inside the holdout (L3)."""
    ordered = tuple(sorted(all_origins))
    if holdout_count < 0 or holdout_count > len(ordered):
        raise ValueError("The holdout count must be between zero and the number of origins.")
    holdout = ordered[len(ordered) - holdout_count :]
    earlier = ordered[: len(ordered) - holdout_count]
    if not holdout:
        return OriginSplit(development=earlier, holdout=(), purged=())
    first_holdout = holdout[0]
    horizon = timedelta(days=horizon_days)
    development = tuple(t for t in earlier if t + horizon <= first_holdout)
    purged = tuple(t for t in earlier if t + horizon > first_holdout)
    return OriginSplit(development=development, holdout=holdout, purged=purged)


def select_origins(
    split: OriginSplit, purpose: Literal["development", "holdout"], *, final: bool = False
) -> tuple[date, ...]:
    """The origins for ``purpose``. The holdout is refused unless ``final`` is set, which only the
    one closeout evaluation does (rule L7)."""
    if purpose == "development":
        return split.development
    if not final:
        raise HoldoutNotAllowedError
    return split.holdout
