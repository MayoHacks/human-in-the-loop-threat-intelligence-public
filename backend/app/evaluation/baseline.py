"""Adapter exposing the existing deterministic rule-based scorer as a
``Predictor`` (ADR-0011).

``RuleBasedPredictorAdapter`` constructor-injects a ``RiskModel``
(``app.scoring.interfaces.RiskModel``) rather than importing
``app.scoring.rules.compute_assessment`` directly, so it stays reusable if
a future real provider also implements ``RiskModel`` (ADR-0003 provider-
abstraction pattern) -- swapping the injected model swaps the predictor's
behavior without touching this adapter.
"""

from app.evaluation.predictor import PredictionOutcome, PredictionResult, PredictorInput
from app.scoring.interfaces import RiskModel


class RuleBasedPredictorAdapter:
    """Wraps a ``RiskModel`` so it can be evaluated through the
    label-blind ``Predictor`` contract.

    The deterministic ruleset always produces a definite risk score, so
    this adapter never abstains: it reports ``POSITIVE`` when
    ``assessment.risk_score`` meets or exceeds ``decision_threshold`` and
    ``NEGATIVE`` otherwise.

    ``predictor_version`` is intentionally *not* a hand-maintained class
    constant. Each ``PredictionResult`` returned by ``predict`` sets its
    own ``predictor_version`` from that call's ``assessment.model_version``
    -- the ruleset version that actually produced that prediction -- so the
    reported version always tracks the ruleset in effect for the injected
    ``RiskModel`` at call time and never goes stale if the ruleset changes.
    The class-level ``predictor_version`` attribute below exists only so
    this adapter structurally satisfies the ``Predictor`` protocol (which
    declares a ``predictor_version`` attribute); it is a placeholder never
    read by ``predict()`` and never surfaces in any ``PredictionResult``.
    """

    predictor_name: str = "rule-based-baseline"
    predictor_version: str = "unset"

    def __init__(self, risk_model: RiskModel, *, decision_threshold: float = 0.5) -> None:
        self._risk_model = risk_model
        self._decision_threshold = decision_threshold

    def predict(self, input: PredictorInput) -> PredictionResult:
        assessment = self._risk_model.assess(
            input.event, input.evidence, input.entities, generated_at=input.generated_at
        )
        outcome = (
            PredictionOutcome.POSITIVE
            if assessment.risk_score >= self._decision_threshold
            else PredictionOutcome.NEGATIVE
        )
        return PredictionResult(
            scenario_id=input.scenario_id,
            predictor_name=self.predictor_name,
            predictor_version=assessment.model_version,
            score=assessment.risk_score,
            outcome=outcome,
            tier=assessment.risk_tier,
            rationale=assessment.narrative,
        )
