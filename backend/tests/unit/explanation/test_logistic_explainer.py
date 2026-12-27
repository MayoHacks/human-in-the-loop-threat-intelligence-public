"""Hand-pinned logistic-regression explanation tests (ADR-0013, Task 5A-4A,
plan section H/S). Every expected value is asserted via ``pytest.approx``
against ``TrainedModelPredictorAdapter.explain(...)``'s real output --
**never** against a second call to ``compute_explanation`` itself (see
``tests/fixtures/explanation/logistic_explanation_fixtures.py``'s own
module docstring for the independent by-hand computation)."""

import pytest

from app.explanation.logistic_explainer import compute_explanation
from app.schemas.enums import ExplanationWarning
from app.training.predictor_adapter import TrainedModelPredictorAdapter
from tests.fixtures.explanation.logistic_explanation_fixtures import (
    EXPECTED_CALIBRATED_PROBABILITY,
    EXPECTED_CONTRIBUTION_A,
    EXPECTED_CONTRIBUTION_B,
    EXPECTED_FEATURE_A_PREPROCESSED,
    EXPECTED_FEATURE_B_PREPROCESSED,
    EXPECTED_LOGIT,
    EXPECTED_RAW_PROBABILITY,
    FEATURE_A_RAW,
    FEATURE_B_RAW,
    build_calibrated_model,
    build_fixture_predictor_input,
    build_uncalibrated_model,
)


def test_uncalibrated_fixture_matches_hand_pinned_values() -> None:
    adapter = TrainedModelPredictorAdapter(build_uncalibrated_model())
    detail = adapter.explain(build_fixture_predictor_input())
    explanation = compute_explanation(detail)

    assert explanation.feature_contributions[0].feature_name == "feature_a"
    assert explanation.feature_contributions[0].raw_value == pytest.approx(FEATURE_A_RAW)
    assert explanation.feature_contributions[0].preprocessed_value == pytest.approx(
        EXPECTED_FEATURE_A_PREPROCESSED
    )
    assert explanation.feature_contributions[0].contribution == pytest.approx(
        EXPECTED_CONTRIBUTION_A
    )

    assert explanation.feature_contributions[1].feature_name == "feature_b"
    assert explanation.feature_contributions[1].raw_value == pytest.approx(FEATURE_B_RAW)
    assert explanation.feature_contributions[1].preprocessed_value == pytest.approx(
        EXPECTED_FEATURE_B_PREPROCESSED
    )
    assert explanation.feature_contributions[1].contribution == pytest.approx(
        EXPECTED_CONTRIBUTION_B
    )

    assert explanation.logit == pytest.approx(EXPECTED_LOGIT)
    assert explanation.raw_probability == pytest.approx(EXPECTED_RAW_PROBABILITY)
    assert explanation.calibrated_probability == pytest.approx(EXPECTED_RAW_PROBABILITY)
    assert explanation.calibration_present is False
    assert ExplanationWarning.LOW_CALIBRATION_SUPPORT in explanation.warnings
    assert explanation.calibration_support_note is not None


def test_calibrated_fixture_matches_hand_pinned_calibrated_probability() -> None:
    """Proves calibration is represented and reapplied, not recomputed --
    the fixture's own fixed a/b are used verbatim."""
    adapter = TrainedModelPredictorAdapter(build_calibrated_model())
    detail = adapter.explain(build_fixture_predictor_input())
    explanation = compute_explanation(detail)

    assert explanation.raw_probability == pytest.approx(EXPECTED_RAW_PROBABILITY)
    assert explanation.calibrated_probability == pytest.approx(EXPECTED_CALIBRATED_PROBABILITY)
    assert explanation.calibration_present is True
    assert ExplanationWarning.LOW_CALIBRATION_SUPPORT not in explanation.warnings
    assert explanation.calibration_support_note is None


def test_feature_ordering_matches_model_preprocessing_feature_order() -> None:
    model = build_uncalibrated_model()
    adapter = TrainedModelPredictorAdapter(model)
    detail = adapter.explain(build_fixture_predictor_input())
    explanation = compute_explanation(detail)

    positions = [value.feature_position for value in explanation.feature_contributions]
    assert positions == [0, 1]
    names = [value.feature_name for value in explanation.feature_contributions]
    assert names == list(model.preprocessing.feature_order)


def test_uncertainty_band_is_finite_and_ordered() -> None:
    adapter = TrainedModelPredictorAdapter(build_uncalibrated_model())
    detail = adapter.explain(build_fixture_predictor_input())
    explanation = compute_explanation(detail)

    assert explanation.uncertainty_lower <= explanation.uncertainty_upper
    assert 0.0 <= explanation.uncertainty_lower <= 1.0
    assert 0.0 <= explanation.uncertainty_upper <= 1.0


def test_non_abstaining_source_produces_non_abstaining_explanation() -> None:
    adapter = TrainedModelPredictorAdapter(build_uncalibrated_model())
    detail = adapter.explain(build_fixture_predictor_input())
    explanation = compute_explanation(detail)

    assert explanation.should_abstain is False
    assert explanation.abstention_reason_codes == ()
    assert explanation.abstention_rationale is None
    assert ExplanationWarning.MODEL_ABSTAINED not in explanation.warnings


def test_no_causal_language_in_generated_sentences() -> None:
    """Schema-level NonActionableText already enforces this at construction
    time (a separate, dedicated test); this is the lint-style scan applied
    to real generated text, extended for Task 5A-4A (plan section S)."""
    from app.schemas.content_safety import BANNED_OPERATIONAL_SUBSTRINGS

    adapter = TrainedModelPredictorAdapter(build_uncalibrated_model())
    detail = adapter.explain(build_fixture_predictor_input())
    explanation = compute_explanation(detail)

    texts = list(explanation.feature_contribution_sentences)
    if explanation.calibration_support_note is not None:
        texts.append(explanation.calibration_support_note)
    if explanation.abstention_rationale is not None:
        texts.append(explanation.abstention_rationale)

    for text in texts:
        lowered = text.lower()
        for banned in BANNED_OPERATIONAL_SUBSTRINGS:
            assert banned not in lowered, f"banned substring {banned!r} found in {text!r}"
