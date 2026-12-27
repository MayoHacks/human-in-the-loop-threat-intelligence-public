"""The trained logistic-regression ``Predictor`` implementation (ADR-0012).

``TrainedModelPredictorAdapter`` is constructed directly from already-fitted
plain data (coefficients, a ``PreprocessingSpec``, optional calibration
parameters, a threshold, an ``AbstentionConfig``) -- never from a
serialized artifact. Loading a persisted artifact and reconstructing this
adapter from it is a later, persistence-layer task's responsibility
(ADR-0012 Section L); this module only defines what the adapter computes
once it already has its fitted parameters in hand.

Satisfies ``app.evaluation.predictor.Predictor`` exactly, unmodified --
the existing ``BenchmarkRunner``/``metrics.py`` score this adapter with
zero changes, mirroring ``RuleBasedPredictorAdapter``'s role for the
deterministic baseline.
"""

from dataclasses import dataclass

from app.evaluation.metrics import CalibrationBin
from app.evaluation.predictor import PredictionOutcome, PredictionResult, PredictorInput
from app.training._math import dot, sigmoid
from app.training.abstention import AbstentionAssessment, evaluate_abstention
from app.training.calibration import SigmoidCalibrationParams, apply_calibration
from app.training.contract import AbstentionConfig
from app.training.preprocessing import (
    IncompatibleFeatureSchemaError,
    PreprocessingSpec,
    apply_preprocessing,
)


class TrainedLogisticRegressionModel:
    """Plain, in-memory bundle of a fitted logistic-regression model's
    parameters -- everything ``TrainedModelPredictorAdapter`` needs to
    score a case. Deliberately not a Pydantic model: this object is never
    serialized directly (the artifact format, a separate concern, is
    plain JSON built from these same fields by a later task)."""

    def __init__(
        self,
        *,
        coef: tuple[float, ...],
        intercept: float,
        preprocessing: PreprocessingSpec,
        calibration: SigmoidCalibrationParams | None,
        calibration_bins: list[CalibrationBin] | None,
        threshold: float,
        abstention_config: AbstentionConfig,
        algorithm_version: str,
        decision_policy_version: str,
    ) -> None:
        self.coef = coef
        self.intercept = intercept
        self.preprocessing = preprocessing
        self.calibration = calibration
        self.calibration_bins = calibration_bins
        self.threshold = threshold
        self.abstention_config = abstention_config
        self.algorithm_version = algorithm_version
        self.decision_policy_version = decision_policy_version


@dataclass(frozen=True)
class LogisticContributionDetail:
    """The full intermediate detail ``predict()`` computes but discards,
    returned by ``TrainedModelPredictorAdapter.explain()`` (ADR-0013, Task
    5A-4A, plan section H's Blocker-2 resolution).

    Plain (non-Pydantic, non-serialized, in-memory-only) dataclass -- this
    is never persisted directly; ``app.explanation.logistic_explainer
    .compute_explanation`` is the pure function that turns this into a
    persistable ``LogisticExplanation``.
    """

    ordered_feature_names: tuple[str, ...]
    ordered_raw_feature_values: tuple[float, ...]
    ordered_preprocessed_feature_values: tuple[float, ...]
    coefficients: tuple[float, ...]
    intercept: float
    raw_probability: float
    calibrated_probability: float
    threshold: float
    abstention_assessment: AbstentionAssessment
    outcome: PredictionOutcome
    predictor_version: str
    calibration_present: bool
    feature_set_version: str
    calibration_bins: list[CalibrationBin] | None


class TrainedModelPredictorAdapter:
    """Wraps a ``TrainedLogisticRegressionModel`` so it can be evaluated
    through the label-blind ``Predictor`` contract, exactly like
    ``RuleBasedPredictorAdapter`` wraps a ``RiskModel``.

    Never raises on a malformed/incompatible feature vector: an
    incompatible feature schema is itself one of the five abstention
    checks (``AbstentionReason.SCHEMA_MISMATCH``), so ``predict`` always
    returns a valid ``PredictionResult`` rather than crashing.
    """

    predictor_name: str = "trained-logistic-regression"
    predictor_version: str = "unset"

    def __init__(self, model: TrainedLogisticRegressionModel) -> None:
        self._model = model
        self.predictor_version = model.algorithm_version

    def predict(self, input: PredictorInput) -> PredictionResult:
        model = self._model

        try:
            scaled = apply_preprocessing(model.preprocessing, input.features)
        except IncompatibleFeatureSchemaError:
            return self._abstain(
                input,
                reasons_rationale="abstained: schema_mismatch",
            )

        raw_score = sigmoid(dot(model.coef, scaled) + model.intercept)
        calibrated_score = apply_calibration(raw_score, model.calibration)

        assessment = evaluate_abstention(
            score=calibrated_score,
            threshold=model.threshold,
            calibration_bins=model.calibration_bins,
            feature_vector=input.features,
            preprocessing_spec=model.preprocessing,
            config=model.abstention_config,
        )

        if assessment.should_abstain:
            return PredictionResult(
                scenario_id=input.scenario_id,
                predictor_name=self.predictor_name,
                predictor_version=model.algorithm_version,
                score=None,
                outcome=PredictionOutcome.ABSTAIN,
                tier=None,
                rationale=assessment.rationale,
            )

        outcome = (
            PredictionOutcome.POSITIVE
            if calibrated_score >= model.threshold
            else PredictionOutcome.NEGATIVE
        )
        return PredictionResult(
            scenario_id=input.scenario_id,
            predictor_name=self.predictor_name,
            predictor_version=model.algorithm_version,
            score=calibrated_score,
            outcome=outcome,
            tier=None,
            rationale=None,
        )

    def explain(self, input: PredictorInput) -> LogisticContributionDetail:
        """Returns the full intermediate detail ``predict()`` computes but
        discards -- used exclusively by the explanation-construction
        services (ADR-0013, Task 5A-4A, plan section H). Runs the *exact
        same* ``apply_preprocessing``/``dot``/``sigmoid``/
        ``apply_calibration``/``evaluate_abstention`` calls ``predict()``
        already runs (same code path, called once here, never duplicated or
        reimplemented) -- but never collapses the result into a
        ``PredictionResult``, so the per-feature contribution/intercept/
        raw-probability/full-``AbstentionAssessment`` detail ``predict()``
        discards is preserved.

        Unlike ``predict()``, an incompatible feature schema is **not**
        collapsed into an abstaining ``PredictionResult`` here --
        ``apply_preprocessing``'s ``IncompatibleFeatureSchemaError``
        propagates unchanged: there is no coefficient/preprocessed-value
        pairing to report when preprocessing itself failed, so a typed
        failure (not a degraded object) is the correct contract.

        On the abstention path (``abstention_assessment.should_abstain is
        True``), ``raw_probability``/``calibrated_probability`` remain the
        real computed floats (they are computed before the abstention check
        runs, exactly as in ``predict()``) -- never fabricated to ``None``
        the way ``PredictionResult.score`` collapses on that path.

        ``predict()``, the ``Predictor`` protocol conformance, and every
        existing caller are unchanged byte-for-byte; this method is purely
        additive.
        """
        model = self._model

        scaled = apply_preprocessing(model.preprocessing, input.features)
        raw_values = tuple(
            model.preprocessing.stats[name].missing_fill_value
            if input.features.missingness.get(name, False)
            else input.features.values[name]
            for name in model.preprocessing.feature_order
        )

        raw_score = sigmoid(dot(model.coef, scaled) + model.intercept)
        calibrated_score = apply_calibration(raw_score, model.calibration)

        assessment = evaluate_abstention(
            score=calibrated_score,
            threshold=model.threshold,
            calibration_bins=model.calibration_bins,
            feature_vector=input.features,
            preprocessing_spec=model.preprocessing,
            config=model.abstention_config,
        )

        if assessment.should_abstain:
            outcome = PredictionOutcome.ABSTAIN
        else:
            outcome = (
                PredictionOutcome.POSITIVE
                if calibrated_score >= model.threshold
                else PredictionOutcome.NEGATIVE
            )

        return LogisticContributionDetail(
            ordered_feature_names=tuple(model.preprocessing.feature_order),
            ordered_raw_feature_values=raw_values,
            ordered_preprocessed_feature_values=tuple(scaled),
            coefficients=tuple(model.coef),
            intercept=model.intercept,
            raw_probability=raw_score,
            calibrated_probability=calibrated_score,
            threshold=model.threshold,
            abstention_assessment=assessment,
            outcome=outcome,
            predictor_version=model.algorithm_version,
            calibration_present=model.calibration is not None,
            feature_set_version=model.preprocessing.feature_set_version,
            calibration_bins=model.calibration_bins,
        )

    def _abstain(self, input: PredictorInput, *, reasons_rationale: str) -> PredictionResult:
        return PredictionResult(
            scenario_id=input.scenario_id,
            predictor_name=self.predictor_name,
            predictor_version=self._model.algorithm_version,
            score=None,
            outcome=PredictionOutcome.ABSTAIN,
            tier=None,
            rationale=reasons_rationale,
        )
