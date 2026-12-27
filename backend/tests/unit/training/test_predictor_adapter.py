from app.evaluation.predictor import PredictionOutcome, PredictorInput
from app.features.feature_set import DEFAULT_FEATURE_SET
from app.training.contract import AbstentionConfig
from app.training.predictor_adapter import (
    TrainedLogisticRegressionModel,
    TrainedModelPredictorAdapter,
)
from app.training.preprocessing import FeatureStat, PreprocessingSpec
from tests.unit.evaluation.factories import make_feature_vector, make_predictor_input

_FEATURE_NAMES = DEFAULT_FEATURE_SET.feature_names

_LENIENT_ABSTENTION_CONFIG = AbstentionConfig(
    margin_epsilon=0.0,
    min_calibration_bin_support=0,
    max_missing_feature_fraction=1.0,
    ood_iqr_multiplier=1000.0,
)


def _wide_spec() -> PreprocessingSpec:
    stats = {
        name: FeatureStat(
            center=0.0,
            scale=1.0,
            is_constant=False,
            missing_fill_value=0.0,
            train_min=-100.0,
            train_max=100.0,
            train_iqr=50.0,
        )
        for name in _FEATURE_NAMES
    }
    return PreprocessingSpec(
        feature_set_version=DEFAULT_FEATURE_SET.version, feature_order=_FEATURE_NAMES, stats=stats
    )


def _model(*, weight_on_first_feature: float, intercept: float) -> TrainedLogisticRegressionModel:
    coef = tuple(weight_on_first_feature if i == 0 else 0.0 for i in range(len(_FEATURE_NAMES)))
    return TrainedLogisticRegressionModel(
        coef=coef,
        intercept=intercept,
        preprocessing=_wide_spec(),
        calibration=None,
        calibration_bins=None,
        threshold=0.5,
        abstention_config=_LENIENT_ABSTENTION_CONFIG,
        algorithm_version="test-logreg-1",
        decision_policy_version="test-policy-1",
    )


def _input_with_first_feature(value: float) -> PredictorInput:
    values = dict.fromkeys(_FEATURE_NAMES, 0.0)
    values[_FEATURE_NAMES[0]] = value
    features = make_feature_vector(values=values)
    return make_predictor_input(features=features)


def test_predict_is_deterministic_for_repeated_calls() -> None:
    adapter = TrainedModelPredictorAdapter(_model(weight_on_first_feature=1.0, intercept=-0.5))
    input_ = _input_with_first_feature(2.0)
    first = adapter.predict(input_)
    second = adapter.predict(input_)
    assert first == second


def test_predict_positive_above_threshold() -> None:
    adapter = TrainedModelPredictorAdapter(_model(weight_on_first_feature=1.0, intercept=-0.5))
    result = adapter.predict(_input_with_first_feature(2.0))
    assert result.outcome is PredictionOutcome.POSITIVE
    assert result.score is not None
    assert result.score >= 0.5


def test_predict_negative_below_threshold() -> None:
    adapter = TrainedModelPredictorAdapter(_model(weight_on_first_feature=1.0, intercept=-0.5))
    result = adapter.predict(_input_with_first_feature(-2.0))
    assert result.outcome is PredictionOutcome.NEGATIVE
    assert result.score is not None
    assert result.score < 0.5


def test_predict_abstains_on_incompatible_feature_schema() -> None:
    adapter = TrainedModelPredictorAdapter(_model(weight_on_first_feature=1.0, intercept=-0.5))
    mismatched_features = make_feature_vector(feature_set_version="not-the-fitted-version")
    input_ = make_predictor_input(features=mismatched_features)

    result = adapter.predict(input_)

    assert result.outcome is PredictionOutcome.ABSTAIN
    assert result.score is None
    assert result.rationale is not None and "schema_mismatch" in result.rationale


def test_predictor_version_tracks_algorithm_version() -> None:
    adapter = TrainedModelPredictorAdapter(_model(weight_on_first_feature=1.0, intercept=-0.5))
    result = adapter.predict(_input_with_first_feature(2.0))
    assert result.predictor_version == "test-logreg-1"
