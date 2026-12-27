"""Bounded, deterministic, explainable uncertainty and abstention checks
(ADR-0012).

Five checks only, never a learned OOD/anomaly model. Any check firing
routes to abstention (union-of-reasons, not first-match-wins) -- a
prediction never silently proceeds once any check fires, and this module
never suppresses a firing check to force a definite verdict.

The schema check is evaluated first and short-circuits the remaining four:
if a feature vector's declared names do not match the fitted
``PreprocessingSpec`` at all, the other four checks (which index into
``vector.values``/``vector.missingness`` by name) cannot run safely.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from app.evaluation.metrics import CalibrationBin
from app.features.extraction import FeatureVector
from app.training.contract import AbstentionConfig
from app.training.preprocessing import PreprocessingSpec


class AbstentionReason(StrEnum):
    THRESHOLD_MARGIN = "threshold_margin"
    CALIBRATION_BIN_SUPPORT = "calibration_bin_support"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    OUT_OF_DISTRIBUTION = "out_of_distribution"
    SCHEMA_MISMATCH = "schema_mismatch"


class AbstentionAssessment(BaseModel):
    """Whether a prediction should abstain, and every reason that fired."""

    model_config = ConfigDict(frozen=True)

    should_abstain: bool
    reasons: tuple[AbstentionReason, ...]
    rationale: str | None


def _bin_index_for_score(score: float, bin_count: int) -> int:
    """Same bin-index convention as ``app.training.calibration``/
    ``app.evaluation.metrics``'s private ``_calibration_bins``."""
    return min(int(score * bin_count), bin_count - 1)


def _rationale(reasons: tuple[AbstentionReason, ...]) -> str | None:
    if not reasons:
        return None
    return "abstained: " + ", ".join(reason.value for reason in reasons)


def evaluate_abstention(
    *,
    score: float,
    threshold: float,
    calibration_bins: list[CalibrationBin] | None,
    feature_vector: FeatureVector,
    preprocessing_spec: PreprocessingSpec,
    config: AbstentionConfig,
) -> AbstentionAssessment:
    """Evaluates all five bounded abstention checks for one scored case.

    ``calibration_bins`` should be the fitted model's post-calibration
    bins when the calibration gate passed, or ``None`` when it did not
    (the calibration-bin-support check is skipped in that case -- there
    are no fitted bins to check support against).
    """
    schema_mismatch = set(feature_vector.values) != set(preprocessing_spec.feature_order)
    if schema_mismatch:
        mismatch_reasons: tuple[AbstentionReason, ...] = (AbstentionReason.SCHEMA_MISMATCH,)
        return AbstentionAssessment(
            should_abstain=True, reasons=mismatch_reasons, rationale=_rationale(mismatch_reasons)
        )

    reasons_list: list[AbstentionReason] = []

    if abs(score - threshold) < config.margin_epsilon:
        reasons_list.append(AbstentionReason.THRESHOLD_MARGIN)

    if calibration_bins is not None:
        bin_index = _bin_index_for_score(score, len(calibration_bins))
        if calibration_bins[bin_index].count < config.min_calibration_bin_support:
            reasons_list.append(AbstentionReason.CALIBRATION_BIN_SUPPORT)

    missingness = feature_vector.missingness
    if missingness:
        missing_fraction = sum(1 for is_missing in missingness.values() if is_missing) / len(
            missingness
        )
        if missing_fraction > config.max_missing_feature_fraction:
            reasons_list.append(AbstentionReason.INSUFFICIENT_EVIDENCE)

    for name in preprocessing_spec.feature_order:
        stat = preprocessing_spec.stats[name]
        raw = (
            stat.missing_fill_value
            if feature_vector.missingness.get(name, False)
            else feature_vector.values[name]
        )
        lower_bound = stat.train_min - config.ood_iqr_multiplier * stat.train_iqr
        upper_bound = stat.train_max + config.ood_iqr_multiplier * stat.train_iqr
        if raw < lower_bound or raw > upper_bound:
            reasons_list.append(AbstentionReason.OUT_OF_DISTRIBUTION)
            break

    reasons = tuple(reasons_list)
    return AbstentionAssessment(
        should_abstain=bool(reasons), reasons=reasons, rationale=_rationale(reasons)
    )
