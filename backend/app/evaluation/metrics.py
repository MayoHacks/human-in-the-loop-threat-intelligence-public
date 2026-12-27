"""Deterministic, pure-Python scoring metrics for a ``Predictor`` benchmark
run (ADR-0011).

This module has zero third-party numeric dependencies -- no NumPy, no
pandas -- by design: at Phase 4A's synthetic-dataset scale, plain Python
(``math`` from the standard library) is sufficient, and NumPy is
deliberately not yet a project dependency (a later, separately-approved
task adds it). Every computation below (confusion matrix, AUC via the
trapezoidal rule, calibration binning, selective risk) is implemented with
built-in arithmetic and comparisons only.

Every metric function returns a ``MetricValue`` and never raises for a
mathematically undefined case (e.g. precision with zero predicted
positives, or ROC-AUC with a single-class sample) -- it reports
``value=None`` with a human-readable ``undefined_reason`` instead of
silently substituting ``0.0``, which would misrepresent "cannot be
computed" as "computed and equal to zero."

``MetricsReport.accuracy`` is computed for completeness but MUST NOT be
treated or labeled as *the* headline metric anywhere built on top of this
module (report formatting is a later task) -- accuracy is well known to be
misleading on the class-imbalanced, low-base-rate data this system targets,
which is exactly why precision/recall/F1/PR-AUC/calibration are computed
alongside it rather than accuracy alone.

**ROC-AUC reliability caveat (ADR-0011 plan Section J).** ROC-AUC is
reported here like every other metric, but at small sample sizes and under
the heavy class imbalance expected of real threat-intelligence-style data,
ROC-AUC is an unreliable summary -- it can look deceptively strong on a
rare positive class purely because true negatives dominate the denominator
of the false-positive rate. Prefer PR-AUC and the fixed-FPR / fixed-K
metrics below when the positive class is rare; do not present ROC-AUC in
isolation as evidence of predictor quality.

**Time-to-detection is deliberately NOT computed anywhere in this module,**
per ADR-0011. The current data model (``PredictorInput`` / ``EvaluationCase``)
has no distinct "outcome event" separate from the single observed event per
scenario, so there is no real timestamp pair to subtract; a manufactured
detection-latency value would be fabricated rather than derived from actual
data. If a future data model adds a genuine outcome-event timestamp, a
time-to-detection metric belongs in a new module built against that model,
not retrofitted here.
"""

import math
from collections.abc import Callable
from typing import NamedTuple, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.evaluation.cases import EvaluationCase
from app.evaluation.predictor import PredictionOutcome, PredictionResult


class MetricValue(BaseModel):
    """The result of one metric computation: either a defined ``value`` or
    an explanation of why it could not be computed.

    ``value`` is ``None`` if and only if ``undefined_reason`` is a
    non-empty string -- enforced below -- so a caller can never mistake an
    undefined metric for a computed ``0.0``.
    """

    model_config = ConfigDict(frozen=True)

    value: float | None
    undefined_reason: str | None = None

    @model_validator(mode="after")
    def _check_reason_matches_value(self) -> Self:
        if self.value is None and not self.undefined_reason:
            raise ValueError("undefined_reason must be a non-empty string when value is None")
        if self.value is not None and self.undefined_reason is not None:
            raise ValueError("undefined_reason must be None when value is not None")
        return self


def _defined(value: float) -> MetricValue:
    return MetricValue(value=value)


def _undefined(reason: str) -> MetricValue:
    return MetricValue(value=None, undefined_reason=reason)


class ConfusionMatrix(BaseModel):
    """Counts from comparing ``prediction.outcome`` directly against
    ``label.is_positive`` over non-abstained predictions.

    ``abstained`` is tracked separately and is not part of any of the four
    counts above -- an abstention is neither a positive nor a negative
    verdict.
    """

    model_config = ConfigDict(frozen=True)

    true_positive: int
    false_positive: int
    true_negative: int
    false_negative: int
    abstained: int


class CalibrationBin(BaseModel):
    """One equal-width bin of ``[0, 1]`` used for calibration analysis.

    ``predicted_mean`` and ``observed_rate`` are ``None`` when ``count`` is
    ``0`` -- there is nothing to average -- and required (non-``None``)
    otherwise; enforced below, not just documented, since this type is also
    embedded verbatim in the Phase 4B trusted model artifact
    (``app.training.artifact.ArtifactPayload``) and strictly validated on
    every load (ADR-0012 Task #7 calibration-bin persistence). ``extra=
    "forbid"`` and the numeric bounds below reject a malformed or tampered
    bin record before it can reach an abstention decision.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    bin_lower: float = Field(ge=0.0, le=1.0)
    bin_upper: float = Field(ge=0.0, le=1.0)
    predicted_mean: float | None = Field(default=None, ge=0.0, le=1.0)
    observed_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    count: int = Field(ge=0)

    @model_validator(mode="after")
    def _check_bounds_and_count_consistency(self) -> Self:
        if self.bin_upper <= self.bin_lower:
            raise ValueError(
                f"CalibrationBin.bin_upper ({self.bin_upper}) must be greater than "
                f"bin_lower ({self.bin_lower})"
            )
        if self.count == 0:
            if self.predicted_mean is not None or self.observed_rate is not None:
                raise ValueError(
                    "CalibrationBin.predicted_mean/observed_rate must both be None when "
                    "count is 0"
                )
        elif self.predicted_mean is None or self.observed_rate is None:
            raise ValueError(
                "CalibrationBin.predicted_mean/observed_rate must both be set when count "
                "is greater than 0"
            )
        return self


class MetricsConfig(BaseModel):
    """Tunable parameters for ``compute_metrics``.

    ``decision_threshold`` is reserved for a possible future re-thresholded
    confusion-matrix variant; it is **not** used anywhere in this module
    today. The primary ``ConfusionMatrix`` (and everything derived from it
    -- precision, recall, F1, accuracy) always uses ``prediction.outcome``
    directly, since that outcome was already decided by the predictor
    itself and re-thresholding it here would silently substitute this
    module's judgment for the predictor's.
    """

    model_config = ConfigDict(frozen=True)

    decision_threshold: float = 0.5
    k_values: tuple[int, ...] = (5, 10)
    fixed_fpr_values: tuple[float, ...] = (0.1, 0.2)
    calibration_bin_count: int = Field(default=10, ge=1)
    coverage_levels: tuple[float, ...] = (0.5, 0.75, 1.0)


class MetricsReport(BaseModel):
    """The full set of metrics computed for one (cases, predictions) pair
    under a ``MetricsConfig``. See ``compute_metrics``.
    """

    model_config = ConfigDict(frozen=True)

    count: int
    positive_count: int
    negative_count: int
    abstained_count: int
    confusion_matrix: ConfusionMatrix
    precision: MetricValue
    recall: MetricValue
    f1: MetricValue
    accuracy: MetricValue
    pr_auc: MetricValue
    roc_auc: MetricValue
    brier_score: MetricValue
    calibration_bins: list[CalibrationBin]
    calibration_error: MetricValue
    abstention_coverage: MetricValue
    precision_at_k: dict[int, MetricValue]
    recall_at_k: dict[int, MetricValue]
    recall_at_fixed_fpr: dict[float, MetricValue]
    selective_risk_at_coverage: dict[float, MetricValue]


class _Pair(NamedTuple):
    """One matched (case, prediction) for the same ``scenario_id``."""

    case: EvaluationCase
    prediction: PredictionResult


class _CurvePoint(NamedTuple):
    """One cumulative operating point on the swept score-threshold curve,
    used to derive both the PR curve and the ROC curve from a single pass.
    """

    fpr: float
    tpr: float
    precision: float
    recall: float


def _match_cases_and_predictions(
    cases: list[EvaluationCase], predictions: list[PredictionResult]
) -> list[_Pair]:
    """Pairs ``cases`` and ``predictions`` by ``scenario_id``.

    Raises ``ValueError`` if either list contains a duplicate
    ``scenario_id``, or if the two lists do not cover exactly the same set
    of ``scenario_id`` values -- a mismatch here is a caller bug (the
    benchmark harness failed to run every case, or ran extras), not a
    metrics-undefined case, so it fails loudly rather than silently
    dropping or ignoring entries.
    """
    cases_by_id: dict[UUID, EvaluationCase] = {case.input.scenario_id: case for case in cases}
    if len(cases_by_id) != len(cases):
        raise ValueError("compute_metrics: duplicate scenario_id among cases")

    predictions_by_id: dict[UUID, PredictionResult] = {
        prediction.scenario_id: prediction for prediction in predictions
    }
    if len(predictions_by_id) != len(predictions):
        raise ValueError("compute_metrics: duplicate scenario_id among predictions")

    case_ids = set(cases_by_id)
    prediction_ids = set(predictions_by_id)
    missing_predictions = case_ids - prediction_ids
    missing_cases = prediction_ids - case_ids
    if missing_predictions or missing_cases:
        raise ValueError(
            "compute_metrics: cases and predictions must cover the same scenario_ids "
            f"(cases without a matching prediction: "
            f"{sorted(str(sid) for sid in missing_predictions)}; "
            f"predictions without a matching case: "
            f"{sorted(str(sid) for sid in missing_cases)})"
        )

    return [_Pair(cases_by_id[sid], predictions_by_id[sid]) for sid in cases_by_id]


def _score(pair: _Pair) -> float:
    score = pair.prediction.score
    if score is None:
        raise AssertionError("_score called on a pair with no score (should be pre-filtered)")
    return score


def _scored_pairs(pairs: list[_Pair]) -> list[_Pair]:
    """Non-abstained predictions with a non-``None`` score. By
    ``PredictionResult``'s own validation, ``score is None`` iff
    ``outcome is ABSTAIN``, so this is equivalent to filtering out
    abstentions -- but the filter is written on ``score`` directly (the
    condition ADR-0011's plan actually pins for AUC/K/FPR/calibration/Brier)
    rather than relying on that equivalence.
    """
    return [pair for pair in pairs if pair.prediction.score is not None]


def _sorted_by_score(pairs: list[_Pair]) -> list[_Pair]:
    """Sorts ``pairs`` by score descending, ties broken by ``scenario_id``
    ascending (string comparison of the UUID) -- the exact, pinned tie-break
    used for AUC curve construction, precision/recall@K, and selective risk.
    """
    return sorted(pairs, key=lambda pair: (-_score(pair), str(pair.prediction.scenario_id)))


def _confusion_matrix(included: list[_Pair]) -> ConfusionMatrix:
    true_positive = false_positive = true_negative = false_negative = abstained = 0
    for pair in included:
        if pair.prediction.outcome is PredictionOutcome.ABSTAIN:
            abstained += 1
            continue
        predicted_positive = pair.prediction.outcome is PredictionOutcome.POSITIVE
        actual_positive = pair.case.label.is_positive
        if predicted_positive and actual_positive:
            true_positive += 1
        elif predicted_positive and not actual_positive:
            false_positive += 1
        elif not predicted_positive and not actual_positive:
            true_negative += 1
        else:
            false_negative += 1
    return ConfusionMatrix(
        true_positive=true_positive,
        false_positive=false_positive,
        true_negative=true_negative,
        false_negative=false_negative,
        abstained=abstained,
    )


def _precision(cm: ConfusionMatrix) -> MetricValue:
    denominator = cm.true_positive + cm.false_positive
    if denominator == 0:
        return _undefined("no positive predictions")
    return _defined(cm.true_positive / denominator)


def _recall(cm: ConfusionMatrix) -> MetricValue:
    denominator = cm.true_positive + cm.false_negative
    if denominator == 0:
        return _undefined("no actual positive examples among non-abstained predictions")
    return _defined(cm.true_positive / denominator)


def _f1(precision: MetricValue, recall: MetricValue) -> MetricValue:
    if precision.value is None or recall.value is None:
        return _undefined("precision or recall is undefined")
    if precision.value + recall.value == 0:
        return _undefined("precision and recall are both zero")
    return _defined(2 * precision.value * recall.value / (precision.value + recall.value))


def _accuracy(cm: ConfusionMatrix) -> MetricValue:
    denominator = cm.true_positive + cm.false_positive + cm.true_negative + cm.false_negative
    if denominator == 0:
        return _undefined("no non-abstained predictions")
    return _defined((cm.true_positive + cm.true_negative) / denominator)


def _roc_pr_curve(scored_sorted: list[_Pair]) -> list[_CurvePoint] | None:
    """Builds the cumulative (fpr, tpr, precision, recall) curve by
    sweeping thresholds at each distinct score value in ``scored_sorted``
    (already sorted score descending, ``scenario_id`` ascending), from the
    "predict nothing positive" starting point ``(fpr=0, tpr=0, precision=1,
    recall=0)`` down to the lowest score.

    Tied scores are grouped into one threshold step: every prediction with
    that score is added to the running TP/FP counts together before the
    next curve point is recorded. This is a deliberate implementation
    choice (not separately spelled out by ADR-0011's plan beyond "sweep
    thresholds at each distinct score value" and the pinned sort order) --
    grouping ties this way means the pinned ``scenario_id`` tie-break only
    fixes iteration order/determinism and never biases the curve by
    arbitrarily treating one tied example as "more positive" than another
    with the same score.

    Returns ``None`` if there are zero positive or zero negative labels
    among ``scored_sorted`` -- both the PR and ROC curves are undefined in
    that case (a single-class sample has no meaningful operating-point
    sweep).
    """
    total_positive = sum(1 for pair in scored_sorted if pair.case.label.is_positive)
    total_negative = len(scored_sorted) - total_positive
    if total_positive == 0 or total_negative == 0:
        return None

    points = [_CurvePoint(fpr=0.0, tpr=0.0, precision=1.0, recall=0.0)]
    cumulative_tp = 0
    cumulative_fp = 0
    index = 0
    n = len(scored_sorted)
    while index < n:
        current_score = _score(scored_sorted[index])
        while index < n and _score(scored_sorted[index]) == current_score:
            if scored_sorted[index].case.label.is_positive:
                cumulative_tp += 1
            else:
                cumulative_fp += 1
            index += 1
        tpr = cumulative_tp / total_positive
        fpr = cumulative_fp / total_negative
        precision = cumulative_tp / (cumulative_tp + cumulative_fp)
        points.append(_CurvePoint(fpr=fpr, tpr=tpr, precision=precision, recall=tpr))
    return points


def _trapezoidal_area(points: list[tuple[float, float]]) -> float:
    """Integrates ``y`` over ``x`` via the trapezoidal rule for a sequence
    of ``(x, y)`` points already in non-decreasing ``x`` order.
    """
    area = 0.0
    # points and points[1:] are deliberately offset by one element to walk
    # consecutive pairs, so they can never be the same length -- strict=False
    # is correct here, not an oversight.
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        area += (x1 - x0) * (y0 + y1) / 2.0
    return area


_CURVE_UNDEFINED_REASON = "fewer than one positive and one negative example among non-abstained scored predictions"  # noqa: E501


def _pr_auc(curve: list[_CurvePoint] | None) -> MetricValue:
    if curve is None:
        return _undefined(_CURVE_UNDEFINED_REASON)
    return _defined(_trapezoidal_area([(point.recall, point.precision) for point in curve]))


def _roc_auc(curve: list[_CurvePoint] | None) -> MetricValue:
    if curve is None:
        return _undefined(_CURVE_UNDEFINED_REASON)
    return _defined(_trapezoidal_area([(point.fpr, point.tpr) for point in curve]))


def _brier_score(scored_sorted: list[_Pair]) -> MetricValue:
    if not scored_sorted:
        return _undefined("no non-abstained scored predictions")
    total = 0.0
    for pair in scored_sorted:
        target = 1.0 if pair.case.label.is_positive else 0.0
        total += (_score(pair) - target) ** 2
    return _defined(total / len(scored_sorted))


def _calibration_bins(scored_sorted: list[_Pair], bin_count: int) -> list[CalibrationBin]:
    """Assigns each scored prediction to one of ``bin_count`` equal-width
    bins over ``[0, 1]`` by ``min(int(score * bin_count), bin_count - 1)``,
    which puts a boundary score of exactly ``bin_upper`` into the *next*
    bin except at the top edge (``score == 1.0``, which is clamped into the
    last bin rather than an out-of-range ``bin_count``-th bin).
    """
    members: list[list[_Pair]] = [[] for _ in range(bin_count)]
    for pair in scored_sorted:
        index = min(int(_score(pair) * bin_count), bin_count - 1)
        members[index].append(pair)

    bins: list[CalibrationBin] = []
    for i, bin_members in enumerate(members):
        count = len(bin_members)
        predicted_mean = sum(_score(pair) for pair in bin_members) / count if count else None
        observed_rate = (
            sum(1 for pair in bin_members if pair.case.label.is_positive) / count
            if count
            else None
        )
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


def _calibration_error(bins: list[CalibrationBin]) -> MetricValue:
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
        return _undefined("no calibration bins have any non-abstained scored predictions")
    return _defined(weighted_total / total_count)


def _abstention_coverage(count: int, abstained_count: int) -> MetricValue:
    if count == 0:
        return _undefined("no included predictions")
    return _defined((count - abstained_count) / count)


def _precision_at_k(scored_sorted: list[_Pair], k: int) -> MetricValue:
    if not scored_sorted:
        return _undefined("no non-abstained scored predictions")
    top_k = scored_sorted[:k]
    positives = sum(1 for pair in top_k if pair.case.label.is_positive)
    return _defined(positives / k)


def _recall_at_k(scored_sorted: list[_Pair], k: int) -> MetricValue:
    total_positive = sum(1 for pair in scored_sorted if pair.case.label.is_positive)
    if total_positive == 0:
        return _undefined("no actual positive examples among non-abstained scored predictions")
    top_k = scored_sorted[:k]
    positives = sum(1 for pair in top_k if pair.case.label.is_positive)
    return _defined(positives / total_positive)


def _recall_at_fixed_fpr(curve: list[_CurvePoint] | None, target_fpr: float) -> MetricValue:
    if curve is None:
        return _undefined(_CURVE_UNDEFINED_REASON)
    eligible = [point.tpr for point in curve if point.fpr <= target_fpr]
    if not eligible:
        return _undefined(f"no achievable operating point with fpr <= {target_fpr}")
    return _defined(max(eligible))


def _selective_risk_at_coverage(scored_sorted: list[_Pair], level: float) -> MetricValue:
    """Ranks non-abstained scored predictions by ``abs(score - 0.5)``
    descending (most-confident first -- the standard selective-prediction
    setup: predictions near 0.5 are treated as least confident), takes the
    top ``ceil(level * M)`` of them (``M`` = the number of non-abstained
    scored predictions), and reports the error rate (``1 - accuracy``)
    restricted to that most-confident subset.

    Ties in ``abs(score - 0.5)`` are broken by ``scenario_id`` ascending
    for determinism. This particular tie-break is a judgment call made
    here -- ADR-0011's plan pins the confidence ranking direction but not
    an explicit tie-break for this metric -- chosen for consistency with
    the tie-break used everywhere else in this module.
    """
    m = len(scored_sorted)
    if m == 0:
        return _undefined("no non-abstained scored predictions")
    subset_size = math.ceil(level * m)
    if subset_size <= 0:
        return _undefined(f"coverage level {level} selects zero predictions")

    ranked = sorted(
        scored_sorted,
        key=lambda pair: (-abs(_score(pair) - 0.5), str(pair.prediction.scenario_id)),
    )
    subset = ranked[:subset_size]
    correct = sum(
        1
        for pair in subset
        if (pair.prediction.outcome is PredictionOutcome.POSITIVE) == pair.case.label.is_positive
    )
    accuracy = correct / len(subset)
    return _defined(1.0 - accuracy)


def compute_metrics(
    cases: list[EvaluationCase], predictions: list[PredictionResult], config: MetricsConfig
) -> MetricsReport:
    """Computes the full ``MetricsReport`` for ``predictions`` scored
    against the ground truth in ``cases``, matched by ``scenario_id``.

    ``cases`` and ``predictions`` must cover exactly the same set of
    ``scenario_id`` values with no duplicates on either side -- see
    ``_match_cases_and_predictions`` for the exact ``ValueError`` this
    raises otherwise. Cases whose ``label.excluded`` is ``True`` are
    dropped entirely before computing anything, so they affect none of the
    fields below (not just the confusion matrix).
    """
    pairs = _match_cases_and_predictions(cases, predictions)
    included = [pair for pair in pairs if not pair.case.label.excluded]

    count = len(included)
    positive_count = sum(1 for pair in included if pair.case.label.is_positive)
    negative_count = count - positive_count
    abstained_count = sum(
        1 for pair in included if pair.prediction.outcome is PredictionOutcome.ABSTAIN
    )

    non_abstained = [
        pair for pair in included if pair.prediction.outcome is not PredictionOutcome.ABSTAIN
    ]
    scored_sorted = _sorted_by_score(_scored_pairs(non_abstained))

    confusion_matrix = _confusion_matrix(included)
    precision = _precision(confusion_matrix)
    recall = _recall(confusion_matrix)
    f1 = _f1(precision, recall)
    accuracy = _accuracy(confusion_matrix)

    curve = _roc_pr_curve(scored_sorted)
    pr_auc = _pr_auc(curve)
    roc_auc = _roc_auc(curve)
    brier_score = _brier_score(scored_sorted)

    calibration_bins = _calibration_bins(scored_sorted, config.calibration_bin_count)
    calibration_error = _calibration_error(calibration_bins)

    abstention_coverage = _abstention_coverage(count, abstained_count)

    precision_at_k = {k: _precision_at_k(scored_sorted, k) for k in config.k_values}
    recall_at_k = {k: _recall_at_k(scored_sorted, k) for k in config.k_values}
    recall_at_fixed_fpr = {
        fpr: _recall_at_fixed_fpr(curve, fpr) for fpr in config.fixed_fpr_values
    }
    selective_risk_at_coverage = {
        level: _selective_risk_at_coverage(scored_sorted, level) for level in config.coverage_levels
    }

    return MetricsReport(
        count=count,
        positive_count=positive_count,
        negative_count=negative_count,
        abstained_count=abstained_count,
        confusion_matrix=confusion_matrix,
        precision=precision,
        recall=recall,
        f1=f1,
        accuracy=accuracy,
        pr_auc=pr_auc,
        roc_auc=roc_auc,
        brier_score=brier_score,
        calibration_bins=calibration_bins,
        calibration_error=calibration_error,
        abstention_coverage=abstention_coverage,
        precision_at_k=precision_at_k,
        recall_at_k=recall_at_k,
        recall_at_fixed_fpr=recall_at_fixed_fpr,
        selective_risk_at_coverage=selective_risk_at_coverage,
    )


def compute_subgroup_metrics(
    cases: list[EvaluationCase],
    predictions: list[PredictionResult],
    config: MetricsConfig,
    key_fn: Callable[[EvaluationCase], str],
) -> dict[str, MetricsReport]:
    """Groups ``(case, prediction)`` pairs by ``key_fn(case)`` and calls
    ``compute_metrics`` per group.

    Kept generic -- no ``EventCategory``/severity-specific code lives in
    this module. A later task (the benchmark runner) will call this twice:
    once with ``key_fn=lambda case: case.input.event.category.value``
    (subgroup by ``EventCategory``) and once with
    ``key_fn=lambda case: case.label.severity.value`` (subgroup by label
    severity, the label-side representative of the generator's
    ``signal_level`` per ADR-0011's default severity mapping --
    ``signal_level`` itself is deliberately not exposed on
    ``PredictorInput``/``EvaluationCase``, since it is closer to ground
    truth than a predictor-facing type should carry).

    Each group's predictions are looked up from ``predictions`` by
    ``scenario_id``; if a case in a group has no matching prediction, the
    per-group call to ``compute_metrics`` raises ``ValueError`` exactly as
    it would for a mismatched full-dataset call -- this function performs
    no extra validation of its own beyond delegating to ``compute_metrics``.
    """
    predictions_by_id: dict[UUID, PredictionResult] = {
        prediction.scenario_id: prediction for prediction in predictions
    }

    groups: dict[str, list[EvaluationCase]] = {}
    for case in cases:
        groups.setdefault(key_fn(case), []).append(case)

    result: dict[str, MetricsReport] = {}
    for key, group_cases in groups.items():
        group_predictions = [
            predictions_by_id[case.input.scenario_id]
            for case in group_cases
            if case.input.scenario_id in predictions_by_id
        ]
        result[key] = compute_metrics(group_cases, group_predictions, config)
    return result
