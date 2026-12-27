"""Sigmoid (Platt) probability calibration, fit on ``validation_calibration``
only, with a documented minimum-support fallback (ADR-0012).

Isotonic calibration is explicitly deferred -- ``fit_calibration`` only
ever fits a sigmoid (1-D logistic regression of label on raw score) or
falls back to no calibration at all.

Brier score and calibration-bin/ECE computation here is a deliberate,
small, local re-implementation of the same bin-then-average algorithm
``app.evaluation.metrics`` uses internally (``_calibration_bins``/
``_calibration_error``/``_brier_score``) -- those are private
(underscore-prefixed) and operate on ``(EvaluationCase, PredictionResult)``
pairs, which do not exist yet at the point calibration is fit (before any
``PredictionResult`` is built). This module operates on the lighter-weight
``ScoredExample`` shape instead and reuses ``app.evaluation.metrics``'s
public ``CalibrationBin`` type, so the two representations stay directly
comparable, without duplicating or modifying any Phase 4A file.

``fit_calibration`` takes exactly the examples a caller passes in --
calling it with anything other than ``validation_calibration`` examples is
a caller error this module cannot detect.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict
from sklearn.linear_model import LogisticRegression

from app.evaluation.metrics import CalibrationBin
from app.evaluation.warnings import EvaluationWarning
from app.training._math import sigmoid
from app.training.contract import CalibrationConfig, ScoredExample

_BIN_COUNT = 10
_SOLVER = "lbfgs"
_MAX_ITER = 1000
_UNREGULARIZED_C = 1e6


class SigmoidCalibrationParams(BaseModel):
    """``calibrated = sigmoid(a * raw_score + b)``."""

    model_config = ConfigDict(frozen=True)

    a: float
    b: float


class CalibrationReport(BaseModel):
    """The full record of one calibration attempt on
    ``validation_calibration`` -- whether the minimum-support gate passed,
    and before/after Brier/ECE/bin diagnostics."""

    model_config = ConfigDict(frozen=True)

    method: Literal["sigmoid", "none"]
    subsplit: Literal["validation_calibration"] = "validation_calibration"
    sample_count: int
    positive_count: int
    negative_count: int
    scenario_count: int
    gate_passed: bool
    brier_before: float | None
    brier_after: float | None
    ece_before: float | None
    ece_after: float | None
    calibration_bins_before: list[CalibrationBin]
    calibration_bins_after: list[CalibrationBin] | None


def _bin_examples(scores: list[float], labels: list[bool], bin_count: int) -> list[CalibrationBin]:
    """Bins ``(score, label)`` pairs into ``bin_count`` equal-width bins
    over ``[0, 1]``, matching ``app.evaluation.metrics``'s private
    ``_calibration_bins`` bin-index convention exactly (``min(int(score *
    bin_count), bin_count - 1)``), so results computed here and results
    computed there remain numerically comparable."""
    members: list[list[tuple[float, bool]]] = [[] for _ in range(bin_count)]
    for score, label in zip(scores, labels, strict=True):
        index = min(int(score * bin_count), bin_count - 1)
        members[index].append((score, label))

    bins: list[CalibrationBin] = []
    for i, bin_members in enumerate(members):
        count = len(bin_members)
        predicted_mean = sum(s for s, _ in bin_members) / count if count else None
        observed_rate = sum(1 for _, label in bin_members if label) / count if count else None
        bins.append(
            CalibrationBin(
                bin_lower=i / bin_count,
                bin_upper=(i + 1) / bin_count,
                predicted_mean=predicted_mean,
                observed_rate=observed_rate,
                count=count,
            )
        )
    return bins


def _brier(scores: list[float], labels: list[bool]) -> float | None:
    if not scores:
        return None
    squared_errors = (
        (score - (1.0 if label else 0.0)) ** 2 for score, label in zip(scores, labels, strict=True)
    )
    return sum(squared_errors) / len(scores)


def _ece(bins: list[CalibrationBin]) -> float | None:
    weighted_total = 0.0
    total_count = 0
    for calibration_bin in bins:
        if (
            calibration_bin.count == 0
            or calibration_bin.predicted_mean is None
            or calibration_bin.observed_rate is None
        ):
            continue
        weighted_total += calibration_bin.count * abs(
            calibration_bin.predicted_mean - calibration_bin.observed_rate
        )
        total_count += calibration_bin.count
    if total_count == 0:
        return None
    return weighted_total / total_count


def apply_calibration(raw_score: float, params: SigmoidCalibrationParams | None) -> float:
    """Applies fitted sigmoid calibration to ``raw_score``, or returns it
    unchanged when ``params`` is ``None`` (the no-calibration fallback)."""
    if params is None:
        return raw_score
    return sigmoid(params.a * raw_score + params.b)


def fit_calibration(
    examples: list[ScoredExample], config: CalibrationConfig
) -> tuple[CalibrationReport, SigmoidCalibrationParams | None, list[EvaluationWarning]]:
    """Fits sigmoid calibration on ``examples`` if the minimum-support gate
    passes, otherwise retains the uncalibrated model and returns a
    structured warning -- never silently forces a fit on insufficient
    data.

    ``examples`` must contain only ``validation_calibration`` scenarios.
    """
    scores = [example.score for example in examples]
    labels = [example.is_positive for example in examples]
    scenario_ids = {example.scenario_id for example in examples}

    sample_count = len(examples)
    positive_count = sum(1 for label in labels if label)
    negative_count = sample_count - positive_count
    scenario_count = len(scenario_ids)

    bins_before = _bin_examples(scores, labels, _BIN_COUNT)
    brier_before = _brier(scores, labels)
    ece_before = _ece(bins_before)

    gate_passed = (
        sample_count >= config.min_total_samples
        and positive_count >= config.min_positive_count
        and negative_count >= config.min_negative_count
        and scenario_count >= config.min_scenario_count
    )

    if not gate_passed:
        report = CalibrationReport(
            method="none",
            sample_count=sample_count,
            positive_count=positive_count,
            negative_count=negative_count,
            scenario_count=scenario_count,
            gate_passed=False,
            brier_before=brier_before,
            brier_after=None,
            ece_before=ece_before,
            ece_after=None,
            calibration_bins_before=bins_before,
            calibration_bins_after=None,
        )
        warning = EvaluationWarning(
            code="calibration_insufficient_support",
            message=(
                f"validation_calibration has {sample_count} sample(s) "
                f"({positive_count} positive, {negative_count} negative, "
                f"{scenario_count} scenario(s)); below the configured minimums "
                f"(min_total_samples={config.min_total_samples}, "
                f"min_positive_count={config.min_positive_count}, "
                f"min_negative_count={config.min_negative_count}, "
                f"min_scenario_count={config.min_scenario_count}); retaining the "
                "uncalibrated model rather than fitting on insufficient data"
            ),
            scenario_id=None,
        )
        return report, None, [warning]

    model = LogisticRegression(C=_UNREGULARIZED_C, solver=_SOLVER, max_iter=_MAX_ITER)
    model.fit([[score] for score in scores], labels)
    params = SigmoidCalibrationParams(a=float(model.coef_[0][0]), b=float(model.intercept_[0]))

    calibrated_scores = [apply_calibration(score, params) for score in scores]
    bins_after = _bin_examples(calibrated_scores, labels, _BIN_COUNT)
    brier_after = _brier(calibrated_scores, labels)
    ece_after = _ece(bins_after)

    report = CalibrationReport(
        method="sigmoid",
        sample_count=sample_count,
        positive_count=positive_count,
        negative_count=negative_count,
        scenario_count=scenario_count,
        gate_passed=True,
        brier_before=brier_before,
        brier_after=brier_after,
        ece_before=ece_before,
        ece_after=ece_after,
        calibration_bins_before=bins_before,
        calibration_bins_after=bins_after,
    )
    return report, params, []
