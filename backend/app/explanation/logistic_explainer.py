"""Pure, no-I/O logistic-regression explanation computation (ADR-0013, Task
5A-4A, plan section H).

``compute_explanation(detail: LogisticContributionDetail) ->
LogisticExplanation`` computes each per-feature contribution
(``preprocessed_value * coefficient``), the reconstructed logit
(``intercept + sum(contributions)``), and reports the raw (uncalibrated)
probability, calibrated probability, decision threshold, uncertainty band,
and abstention status/reason verbatim from ``LogisticContributionDetail`` --
**never recomputed differently**. Calibration is never refit here; when
``calibration_present`` is ``False`` a fixed calibration-support limitation
note/warning is attached.

Zero imports from ``app.services`` or ``app.training``'s I/O-facing
modules -- importing only the plain ``LogisticContributionDetail`` dataclass
is not an I/O boundary violation (mirrors how ``app.evaluation.metrics``
imports plain dataclasses from ``app.evaluation.predictor`` without
importing any service).

Every generated sentence is built exclusively from a fixed, checked-in
template with only numeric-value/feature-name substitution -- never free
text -- and validated by ``NonActionableText`` at ``LogisticExplanation``
construction time (schema-level enforcement, not test-only; see
``app.schemas.validators``).
"""

from app.schemas.enums import ExplanationWarning
from app.schemas.explanation import LogisticExplanation, LogisticFeatureContributionValue
from app.training.predictor_adapter import LogisticContributionDetail

_CALIBRATION_SUPPORT_NOTE = (
    "This model has no fitted probability calibration; the reported probability reflects "
    "the raw, uncalibrated model score without a calibration adjustment."
)


def _contribution_sentence(*, feature_name: str, coefficient: float, contribution: float) -> str:
    """Fixed template, numeric/feature-name substitution only -- strictly
    correlational wording ("contributed positively/negatively to the
    score"), never "caused"/"because of"."""
    direction = "positively" if contribution >= 0.0 else "negatively"
    return (
        f"Feature '{feature_name}' contributed {direction} to the logistic-regression score "
        f"(coefficient={coefficient:.6f}, contribution={contribution:.6f})."
    )


def _abstention_restatement_sentence(reason_codes: tuple[str, ...]) -> str:
    """Fixed template restating the source ``AbstentionAssessment`` --
    never overrides or reinterprets it, only restates the reason codes
    already computed by ``app.training.abstention.evaluate_abstention``."""
    joined = ", ".join(reason_codes)
    return (
        "This prediction abstains from a definitive verdict because the following bounded "
        f"check(s) triggered: {joined}."
    )


def _bin_index_for_score(score: float, bin_count: int) -> int:
    """Identical bin-index convention to
    ``app.training.abstention._bin_index_for_score`` -- reimplemented here
    (this package imports zero I/O-facing ``app.training`` modules beyond
    the plain ``LogisticContributionDetail`` dataclass) rather than
    importing that module's private helper."""
    return min(int(score * bin_count), bin_count - 1)


def _uncertainty_band(detail: LogisticContributionDetail) -> tuple[float, float]:
    """The logistic model's own uncertainty band: the fitted post-
    calibration bin (``[bin_lower, bin_upper)``) containing the calibrated
    probability, when fitted calibration bins exist -- the only fitted
    dispersion information Phase 4B's trained model carries for a single
    scored case. When no calibration is fitted (``calibration_bins is
    None``), there is no fitted dispersion information available, so the
    band degenerates to a single point at the calibrated probability
    (never a fabricated wide/narrow range)."""
    bins = detail.calibration_bins
    if not bins:
        return detail.calibrated_probability, detail.calibrated_probability
    index = _bin_index_for_score(detail.calibrated_probability, len(bins))
    return bins[index].bin_lower, bins[index].bin_upper


def compute_explanation(detail: LogisticContributionDetail) -> LogisticExplanation:
    """Pure function over an already-computed ``LogisticContributionDetail``
    -- see module docstring."""
    feature_contributions = []
    sentences = []
    for position, name in enumerate(detail.ordered_feature_names):
        coefficient = detail.coefficients[position]
        preprocessed_value = detail.ordered_preprocessed_feature_values[position]
        contribution = coefficient * preprocessed_value
        feature_contributions.append(
            LogisticFeatureContributionValue(
                feature_position=position,
                feature_name=name,
                feature_set_version=detail.feature_set_version,
                raw_value=detail.ordered_raw_feature_values[position],
                preprocessed_value=preprocessed_value,
                coefficient=coefficient,
                contribution=contribution,
            )
        )
        sentences.append(
            _contribution_sentence(
                feature_name=name, coefficient=coefficient, contribution=contribution
            )
        )

    logit = detail.intercept + sum(value.contribution for value in feature_contributions)

    calibration_support_note = (
        None if detail.calibration_present else _CALIBRATION_SUPPORT_NOTE
    )

    abstention_assessment = detail.abstention_assessment
    reason_codes = tuple(reason.value for reason in abstention_assessment.reasons)
    abstention_rationale = (
        _abstention_restatement_sentence(reason_codes)
        if abstention_assessment.should_abstain
        else None
    )

    warnings: list[ExplanationWarning] = []
    if not detail.calibration_present:
        warnings.append(ExplanationWarning.LOW_CALIBRATION_SUPPORT)
    if abstention_assessment.should_abstain:
        warnings.append(ExplanationWarning.MODEL_ABSTAINED)

    uncertainty_lower, uncertainty_upper = _uncertainty_band(detail)

    return LogisticExplanation(
        model_version=detail.predictor_version,
        feature_set_version=detail.feature_set_version,
        feature_contributions=tuple(feature_contributions),
        feature_contribution_sentences=tuple(sentences),
        calibration_support_note=calibration_support_note,
        intercept=detail.intercept,
        logit=logit,
        raw_probability=detail.raw_probability,
        calibrated_probability=detail.calibrated_probability,
        threshold=detail.threshold,
        calibration_present=detail.calibration_present,
        uncertainty_lower=uncertainty_lower,
        uncertainty_upper=uncertainty_upper,
        should_abstain=abstention_assessment.should_abstain,
        abstention_reason_codes=reason_codes,
        abstention_rationale=abstention_rationale,
        warnings=tuple(warnings),
    )
