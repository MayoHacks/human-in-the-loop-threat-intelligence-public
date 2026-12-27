"""Test-only ``Predictor`` implementations (ADR-0011).

``AbstainingPredictor`` is the only way to exercise the full-abstention
path through ``BenchmarkRunner``/``compute_metrics``, since the shipped
``RuleBasedPredictorAdapter`` never abstains.
"""

from app.evaluation.predictor import PredictionOutcome, PredictionResult, PredictorInput


class AbstainingPredictor:
    """A ``Predictor`` that always abstains, regardless of input."""

    predictor_name: str = "abstaining-test-predictor"
    predictor_version: str = "abstain-1"

    def predict(self, input: PredictorInput) -> PredictionResult:
        return PredictionResult(
            scenario_id=input.scenario_id,
            predictor_name=self.predictor_name,
            predictor_version=self.predictor_version,
            score=None,
            outcome=PredictionOutcome.ABSTAIN,
            tier=None,
            rationale=None,
        )
