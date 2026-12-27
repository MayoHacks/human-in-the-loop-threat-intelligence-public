from typing import Any
from uuid import uuid4

import pytest

from app.review.errors import InvalidAssessmentRevisionError
from app.review.workflow import submit_review
from app.schemas.assessment import Assessment
from app.schemas.enums import ReviewStatus, RiskTier
from tests.unit.schemas.factories import SAMPLE_TIME, make_assessment


def _revise(original: Assessment, **overrides: Any) -> Assessment:
    defaults: dict[str, Any] = {
        "subject_entity_ids": original.subject_entity_ids,
        "evidence_ids": original.evidence_ids,
        "risk_score": original.risk_score,
        "risk_tier": original.risk_tier,
        "confidence": original.confidence,
        "uncertainty": original.uncertainty,
        "narrative": "Reviewer-revised narrative.",
        "generated_at": SAMPLE_TIME,
        "model_version": f"{original.model_version}+human-revised",
        "provenance": original.provenance,
    }
    defaults.update(overrides)
    return make_assessment(**defaults)


def test_modification_preserves_original_assessment_object() -> None:
    original = make_assessment(risk_score=0.4, risk_tier=RiskTier.MODERATE)
    revised = _revise(original, risk_score=0.9, risk_tier=RiskTier.CRITICAL)

    review = submit_review(
        original,
        [],
        reviewer_id="analyst-1",
        decision=ReviewStatus.MODIFIED,
        rationale="Adjusted risk score upward based on additional context.",
        reviewed_at=SAMPLE_TIME,
        revised_assessment=revised,
    )

    assert original.risk_score == 0.4
    assert original.risk_tier == RiskTier.MODERATE
    assert review.revised_assessment is not None
    assert review.revised_assessment.risk_score == 0.9
    assert review.revised_assessment.assessment_id != original.assessment_id


def test_modification_rejects_changed_evidence_ids() -> None:
    original = make_assessment()
    tampered = _revise(original, evidence_ids=[uuid4()])
    with pytest.raises(InvalidAssessmentRevisionError):
        submit_review(
            original,
            [],
            reviewer_id="analyst-1",
            decision=ReviewStatus.MODIFIED,
            rationale="Adjusted.",
            reviewed_at=SAMPLE_TIME,
            revised_assessment=tampered,
        )


def test_modification_rejects_changed_subject_entity_ids() -> None:
    original = make_assessment()
    tampered = _revise(original, subject_entity_ids=[uuid4()])
    with pytest.raises(InvalidAssessmentRevisionError):
        submit_review(
            original,
            [],
            reviewer_id="analyst-1",
            decision=ReviewStatus.MODIFIED,
            rationale="Adjusted.",
            reviewed_at=SAMPLE_TIME,
            revised_assessment=tampered,
        )


def test_modification_rejects_reused_assessment_id() -> None:
    original = make_assessment()
    same_id = _revise(original, assessment_id=original.assessment_id)
    with pytest.raises(InvalidAssessmentRevisionError):
        submit_review(
            original,
            [],
            reviewer_id="analyst-1",
            decision=ReviewStatus.MODIFIED,
            rationale="Adjusted.",
            reviewed_at=SAMPLE_TIME,
            revised_assessment=same_id,
        )


def test_revised_assessment_can_chain_provenance_back_to_original() -> None:
    original = make_assessment()
    chained_provenance = original.provenance.model_copy(
        update={
            "transformation_chain": [
                *original.provenance.transformation_chain,
                "human-revised-by:analyst-1",
            ]
        }
    )
    revised = _revise(original, provenance=chained_provenance)

    review = submit_review(
        original,
        [],
        reviewer_id="analyst-1",
        decision=ReviewStatus.MODIFIED,
        rationale="Adjusted after review.",
        reviewed_at=SAMPLE_TIME,
        revised_assessment=revised,
    )

    assert review.revised_assessment is not None
    assert "human-revised-by:analyst-1" in review.revised_assessment.provenance.transformation_chain
    assert review.revised_assessment.provenance.source_system == original.provenance.source_system
