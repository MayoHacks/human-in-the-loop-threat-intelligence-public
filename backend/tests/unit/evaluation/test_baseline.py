from app.evaluation.baseline import RuleBasedPredictorAdapter
from app.evaluation.predictor import PredictionOutcome
from app.scoring.rules import RuleBasedRiskModel
from app.scoring.ruleset import DEFAULT_RULESET
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.unit.evaluation.factories import make_predictor_input_from_scenario


def test_rule_based_predictor_never_abstains() -> None:
    scenarios = generate_dataset(seed=71, count=60)
    predictor = RuleBasedPredictorAdapter(RuleBasedRiskModel())
    for scenario in scenarios:
        predictor_input = make_predictor_input_from_scenario(scenario)
        result = predictor.predict(predictor_input)
        assert result.outcome is not PredictionOutcome.ABSTAIN
        assert result.score is not None
        assert 0.0 <= result.score <= 1.0


def test_rule_based_predictor_version_tracks_the_injected_ruleset_not_a_constant() -> None:
    custom_ruleset = DEFAULT_RULESET.model_copy(update={"version": "ruleset-test-baseline-9.9"})
    predictor = RuleBasedPredictorAdapter(RuleBasedRiskModel(custom_ruleset))

    scenario = generate_dataset(seed=72, count=1)[0]
    predictor_input = make_predictor_input_from_scenario(scenario)
    result = predictor.predict(predictor_input)

    assert result.predictor_version == "ruleset-test-baseline-9.9"
    # The class-level placeholder ("unset") must never leak into an actual
    # PredictionResult -- see RuleBasedPredictorAdapter's own docstring.
    assert result.predictor_version != predictor.predictor_version


def test_rule_based_predictor_version_matches_actual_assessment_model_version() -> None:
    predictor = RuleBasedPredictorAdapter(RuleBasedRiskModel())
    risk_model = RuleBasedRiskModel()

    scenario = generate_dataset(seed=73, count=1)[0]
    predictor_input = make_predictor_input_from_scenario(scenario)
    result = predictor.predict(predictor_input)

    direct_assessment = risk_model.assess(
        predictor_input.event,
        predictor_input.evidence,
        predictor_input.entities,
        generated_at=predictor_input.generated_at,
    )
    assert result.predictor_version == direct_assessment.model_version
    assert result.score == direct_assessment.risk_score
