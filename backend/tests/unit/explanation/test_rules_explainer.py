"""Hand-pinned deterministic-rules explanation tests (ADR-0013, Task 5A-4A,
plan section H/S). Every expected value is asserted against
``compute_rule_explanation``'s real output -- never against a second call
to the same function (see
``tests/fixtures/explanation/rules_explanation_fixtures.py``'s own
hand-pinned constants)."""

from collections.abc import Callable

import pytest

from app.explanation.rules_explainer import UnrecognizedRuleFactorError, compute_rule_explanation
from app.schemas.assessment import Assessment
from tests.fixtures.explanation.rules_explanation_fixtures import (
    EXPECTED_ADVERSARIAL_FIXTURE_COMPONENTS,
    EXPECTED_CATEGORY_ONLY_FIXTURE_COMPONENTS,
    EXPECTED_FRIENDLY_FIXTURE_COMPONENTS,
    build_adversarial_affiliation_assessment,
    build_category_only_assessment,
    build_friendly_affiliation_assessment,
    build_unrecognized_factor_assessment,
)

_ExpectedComponent = tuple[str, bool, float, int]


@pytest.mark.parametrize(
    ("build_assessment", "expected_components"),
    [
        (build_adversarial_affiliation_assessment, EXPECTED_ADVERSARIAL_FIXTURE_COMPONENTS),
        (build_friendly_affiliation_assessment, EXPECTED_FRIENDLY_FIXTURE_COMPONENTS),
        (build_category_only_assessment, EXPECTED_CATEGORY_ONLY_FIXTURE_COMPONENTS),
    ],
)
def test_compute_rule_explanation_matches_hand_pinned_components(
    build_assessment: Callable[[], Assessment],
    expected_components: tuple[_ExpectedComponent, ...],
) -> None:
    assessment = build_assessment()
    explanation = compute_rule_explanation(assessment)

    assert len(explanation.components) == 5
    pairs = zip(explanation.components, expected_components, strict=True)
    for component, expected in pairs:
        expected_rule_id, expected_triggered, expected_contribution, expected_order = expected
        assert component.rule_id.value == expected_rule_id
        assert component.triggered is expected_triggered
        assert component.contribution == pytest.approx(expected_contribution)
        assert component.stable_order == expected_order
        assert component.rule_version == assessment.model_version


def test_triggered_component_supporting_evidence_ids_preserved() -> None:
    assessment = build_adversarial_affiliation_assessment()
    explanation = compute_rule_explanation(assessment)

    corroboration = explanation.components[3]
    assert corroboration.rule_id.value == "corroboration_bonus"
    assert len(corroboration.supporting_evidence_ids) == 1

    contradiction = explanation.components[4]
    assert contradiction.rule_id.value == "contradiction_penalty"
    assert len(contradiction.supporting_evidence_ids) == 1


def test_not_triggered_component_has_empty_supporting_evidence_ids() -> None:
    assessment = build_category_only_assessment()
    explanation = compute_rule_explanation(assessment)
    for component in explanation.components[1:]:
        assert component.triggered is False
        assert component.supporting_evidence_ids == ()
        assert component.contribution == 0.0


def test_unrecognized_rule_factor_raises_typed_error() -> None:
    with pytest.raises(UnrecognizedRuleFactorError):
        compute_rule_explanation(build_unrecognized_factor_assessment())


def test_ruleset_id_and_version_populated() -> None:
    assessment = build_adversarial_affiliation_assessment()
    explanation = compute_rule_explanation(assessment)
    assert explanation.ruleset_id
    assert explanation.ruleset_version == assessment.model_version


def test_uncertainty_band_from_assessment_uncertainty_bounds() -> None:
    assessment = build_adversarial_affiliation_assessment()
    explanation = compute_rule_explanation(assessment)
    assert explanation.uncertainty_lower == assessment.uncertainty.lower_bound
    assert explanation.uncertainty_upper == assessment.uncertainty.upper_bound


def test_review_status_rationale_restates_review_status() -> None:
    assessment = build_adversarial_affiliation_assessment()
    explanation = compute_rule_explanation(assessment)
    assert assessment.review_status.value in explanation.review_status_rationale


def test_no_causal_language_in_generated_and_reused_text() -> None:
    from app.schemas.content_safety import BANNED_OPERATIONAL_SUBSTRINGS

    assessment = build_adversarial_affiliation_assessment()
    explanation = compute_rule_explanation(assessment)

    texts = [explanation.review_status_rationale] + [
        component.description for component in explanation.components
    ]
    for text in texts:
        lowered = text.lower()
        for banned in BANNED_OPERATIONAL_SUBSTRINGS:
            assert banned not in lowered, f"banned substring {banned!r} found in {text!r}"
