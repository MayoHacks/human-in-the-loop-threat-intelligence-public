from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas import Assessment, EvidenceItem, RiskTier
from app.schemas.assessment import risk_tier_for_score
from tests.unit.schemas.factories import make_assessment, make_confidence, make_uncertainty


def test_confidence_score_out_of_range_raises() -> None:
    with pytest.raises(ValidationError):
        make_confidence(score=1.5)
    with pytest.raises(ValidationError):
        make_confidence(score=-0.1)


def test_confidence_score_boundaries_succeed() -> None:
    assert make_confidence(score=0.0).score == 0.0
    assert make_confidence(score=1.0).score == 1.0


def test_uncertainty_bound_out_of_range_raises() -> None:
    with pytest.raises(ValidationError):
        make_uncertainty(lower_bound=-0.1)
    with pytest.raises(ValidationError):
        make_uncertainty(upper_bound=1.1)


def test_uncertainty_lower_exceeds_upper_raises() -> None:
    with pytest.raises(ValidationError):
        make_uncertainty(lower_bound=0.8, upper_bound=0.2)


def test_uncertainty_bounds_in_order_succeeds() -> None:
    uncertainty = make_uncertainty(lower_bound=0.2, upper_bound=0.8)
    assert uncertainty.lower_bound is not None
    assert uncertainty.upper_bound is not None
    assert uncertainty.lower_bound <= uncertainty.upper_bound


@pytest.mark.parametrize(
    ("score", "expected_tier"),
    [
        (0.0, RiskTier.LOW),
        (0.24, RiskTier.LOW),
        (0.25, RiskTier.MODERATE),
        (0.49, RiskTier.MODERATE),
        (0.5, RiskTier.HIGH),
        (0.74, RiskTier.HIGH),
        (0.75, RiskTier.CRITICAL),
        (1.0, RiskTier.CRITICAL),
    ],
)
def test_risk_tier_for_score_bands(score: float, expected_tier: RiskTier) -> None:
    assert risk_tier_for_score(score) == expected_tier


def test_assessment_rejects_mismatched_risk_tier() -> None:
    with pytest.raises(ValidationError):
        make_assessment(risk_score=0.1, risk_tier=RiskTier.CRITICAL)


def test_assessment_accepts_matching_risk_tier() -> None:
    assessment = make_assessment(risk_score=0.1, risk_tier=RiskTier.LOW)
    assert assessment.risk_tier == RiskTier.LOW


def test_assessment_defaults_to_pending_review_and_not_human_approved() -> None:
    assessment = make_assessment()
    assert assessment.review_status.value == "pending"
    assert assessment.human_approved is False


def test_assessment_has_no_embedded_evidence_item_field() -> None:
    for field_info in Assessment.model_fields.values():
        assert field_info.annotation is not EvidenceItem


def test_assessment_evidence_ids_are_references_only() -> None:
    evidence_id = uuid4()
    assessment = make_assessment(evidence_ids=[evidence_id])
    assert assessment.evidence_ids == [evidence_id]
