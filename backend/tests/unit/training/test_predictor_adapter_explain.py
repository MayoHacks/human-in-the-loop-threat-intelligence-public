"""``TrainedModelPredictorAdapter.explain()`` tests (ADR-0013, Task 5A-4A,
plan section H's Blocker-2 resolution).

Covers the strengthened explain()/predict() consistency check (a
reconstruction check, not only a scalar comparison), explain()'s explicit
behavior on predict()'s two non-scoring paths (abstention,
schema-incompatible), and predictor_version tracking. Mirrors
``tests/unit/training/test_predictor_adapter.py``'s existing conventions
exactly -- ``predict()`` itself is untouched by this file (its own test
file proves that).
"""

import math

import pytest

from app.evaluation.predictor import PredictionOutcome, PredictorInput
from app.features.feature_set import DEFAULT_FEATURE_SET
from app.training._math import sigmoid
from app.training.calibration import apply_calibration
from app.training.contract import AbstentionConfig
from app.training.predictor_adapter import (
    TrainedLogisticRegressionModel,
    TrainedModelPredictorAdapter,
)
from app.training.preprocessing import (
    FeatureStat,
    IncompatibleFeatureSchemaError,
    PreprocessingSpec,
)
from tests.fixtures.explanation.logistic_explanation_fixtures import (
    build_calibrated_model,
    build_fixture_predictor_input,
    build_uncalibrated_model,
)
from tests.unit.evaluation.factories import make_feature_vector, make_predictor_input

_FEATURE_NAMES = DEFAULT_FEATURE_SET.feature_names

_LENIENT_ABSTENTION_CONFIG = AbstentionConfig(
    margin_epsilon=0.0,
    min_calibration_bin_support=0,
    max_missing_feature_fraction=1.0,
    ood_iqr_multiplier=1000.0,
)

# Deliberately strict: any score triggers the threshold-margin abstention
# check, since margin_epsilon=1.0 is wider than the whole [0, 1] range.
_STRICT_ABSTENTION_CONFIG = AbstentionConfig(
    margin_epsilon=1.0,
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


def _model(
    *, weight_on_first_feature: float, intercept: float, abstention_config: AbstentionConfig
) -> TrainedLogisticRegressionModel:
    coef = tuple(weight_on_first_feature if i == 0 else 0.0 for i in range(len(_FEATURE_NAMES)))
    return TrainedLogisticRegressionModel(
        coef=coef,
        intercept=intercept,
        preprocessing=_wide_spec(),
        calibration=None,
        calibration_bins=None,
        threshold=0.5,
        abstention_config=abstention_config,
        algorithm_version="test-logreg-1",
        decision_policy_version="test-policy-1",
    )


def _input_with_first_feature(value: float) -> PredictorInput:
    values = dict.fromkeys(_FEATURE_NAMES, 0.0)
    values[_FEATURE_NAMES[0]] = value
    features = make_feature_vector(values=values)
    return make_predictor_input(features=features)


def test_explain_reconstructs_intercept_plus_contributions_as_the_logit() -> None:
    for model in (build_uncalibrated_model(), build_calibrated_model()):
        adapter = TrainedModelPredictorAdapter(model)
        detail = adapter.explain(build_fixture_predictor_input())

        assert len(detail.ordered_feature_names) == len(detail.coefficients)
        assert len(detail.ordered_feature_names) == len(detail.ordered_preprocessed_feature_values)
        assert list(detail.ordered_feature_names) == list(model.preprocessing.feature_order)

        reconstructed_logit = detail.intercept + sum(
            coef * value
            for coef, value in zip(
                detail.coefficients, detail.ordered_preprocessed_feature_values, strict=True
            )
        )
        assert reconstructed_logit == pytest.approx(
            math.log(detail.raw_probability / (1 - detail.raw_probability))
        )
        assert sigmoid(reconstructed_logit) == pytest.approx(detail.raw_probability)
        assert apply_calibration(detail.raw_probability, model.calibration) == pytest.approx(
            detail.calibrated_probability
        )


def test_explain_scalar_cross_check_matches_predict_on_non_abstaining_case() -> None:
    model = _model(
        weight_on_first_feature=1.0, intercept=-0.5, abstention_config=_LENIENT_ABSTENTION_CONFIG
    )
    adapter = TrainedModelPredictorAdapter(model)
    input_ = _input_with_first_feature(2.0)

    detail = adapter.explain(input_)
    prediction = adapter.predict(input_)

    assert prediction.outcome is not PredictionOutcome.ABSTAIN
    assert detail.calibrated_probability == pytest.approx(prediction.score)
    assert detail.outcome == prediction.outcome


def test_explain_on_abstaining_input_keeps_real_probabilities_and_full_assessment() -> None:
    model = _model(
        weight_on_first_feature=1.0, intercept=-0.5, abstention_config=_STRICT_ABSTENTION_CONFIG
    )
    adapter = TrainedModelPredictorAdapter(model)
    input_ = _input_with_first_feature(2.0)

    detail = adapter.explain(input_)
    prediction = adapter.predict(input_)

    assert prediction.outcome is PredictionOutcome.ABSTAIN
    assert prediction.score is None

    # explain() never collapses to None the way predict()'s PredictionResult
    # does -- the real computed probabilities and the full
    # AbstentionAssessment (populated reasons) are always returned.
    assert detail.abstention_assessment.should_abstain is True
    assert len(detail.abstention_assessment.reasons) > 0
    assert 0.0 <= detail.raw_probability <= 1.0
    assert 0.0 <= detail.calibrated_probability <= 1.0
    assert detail.outcome is PredictionOutcome.ABSTAIN


def test_explain_raises_typed_error_on_incompatible_feature_schema() -> None:
    model = _model(
        weight_on_first_feature=1.0, intercept=-0.5, abstention_config=_LENIENT_ABSTENTION_CONFIG
    )
    adapter = TrainedModelPredictorAdapter(model)
    mismatched_features = make_feature_vector(feature_set_version="not-the-fitted-version")
    input_ = make_predictor_input(features=mismatched_features)

    # Unlike predict() (which collapses this into an abstaining
    # PredictionResult), explain() raises the same typed error predict()'s
    # own early-abstain branch catches internally -- there is no
    # coefficient/preprocessed-value pairing to report when preprocessing
    # itself failed.
    with pytest.raises(IncompatibleFeatureSchemaError):
        adapter.explain(input_)

    # predict() on the identical input still abstains rather than raising --
    # confirms explain()'s behavior genuinely differs from predict()'s on
    # this path, not merely that explain() happens to also fail.
    prediction = adapter.predict(input_)
    assert prediction.outcome is PredictionOutcome.ABSTAIN


def test_explain_predictor_version_tracks_algorithm_version() -> None:
    model = _model(
        weight_on_first_feature=1.0, intercept=-0.5, abstention_config=_LENIENT_ABSTENTION_CONFIG
    )
    adapter = TrainedModelPredictorAdapter(model)
    detail = adapter.explain(_input_with_first_feature(2.0))
    assert detail.predictor_version == "test-logreg-1"
