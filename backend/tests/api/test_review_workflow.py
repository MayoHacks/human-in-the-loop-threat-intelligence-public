"""SubmitAssessmentForReview, StartAssessmentReview, CompleteAssessmentReview,
ListAssessmentReviews: valid and invalid transitions through the service
layer, and that the original Assessment is preserved after a MODIFIED
disposition."""

from datetime import timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.repositories.errors import RecordNotFoundError
from app.review.errors import AssessmentAlreadyFinalizedError
from app.schemas.enums import AuditAction, ReviewStatus
from app.services.commands import (
    CompleteAssessmentReviewCommand,
    StartAssessmentReviewCommand,
    SubmitAssessmentForReviewCommand,
)
from tests.api.conftest import Services
from tests.unit.schemas.factories import make_assessment


async def test_submit_for_review_missing_assessment_raises_record_not_found(
    services: Services,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await services.submit_for_review.execute(
            SubmitAssessmentForReviewCommand(assessment_id=uuid4(), submitted_by="system")
        )


async def test_full_review_flow_approved_stores_review_and_matching_audit_event(
    services: Services,
) -> None:
    assessment = make_assessment()
    await services.bundle.assessments.add(assessment)

    await services.submit_for_review.execute(
        SubmitAssessmentForReviewCommand(
            assessment_id=assessment.assessment_id, submitted_by="system"
        )
    )
    services.clock.advance(timedelta(minutes=1))
    await services.start_review.execute(
        StartAssessmentReviewCommand(
            assessment_id=assessment.assessment_id, reviewer_id="analyst-1"
        )
    )
    services.clock.advance(timedelta(minutes=1))
    result = await services.complete_review.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=assessment.assessment_id,
            reviewer_id="analyst-1",
            decision=ReviewStatus.APPROVED,
            rationale="Consistent with the available evidence.",
        )
    )

    assert result.review.decision == ReviewStatus.APPROVED
    stored_reviews = await services.list_reviews.execute(assessment.assessment_id)
    assert stored_reviews == [result.review]

    audit_events = await services.get_audit_history.execute(assessment.assessment_id)
    assert [e.action for e in audit_events] == [
        AuditAction.SUBMITTED_FOR_REVIEW,
        AuditAction.REVIEW_STARTED,
        AuditAction.APPROVED,
    ]
    assert audit_events[-1].event_id == result.audit_event.event_id


async def test_escalated_disposition_is_not_finalized_and_allows_a_second_review(
    services: Services,
) -> None:
    assessment = make_assessment()
    await services.bundle.assessments.add(assessment)

    escalation = await services.complete_review.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=assessment.assessment_id,
            reviewer_id="analyst-1",
            decision=ReviewStatus.ESCALATED,
            rationale="Needs senior review.",
            escalation_reason="Ambiguous adversarial affiliation.",
        )
    )
    assert escalation.audit_event.action == AuditAction.ESCALATED

    services.clock.advance(timedelta(minutes=1))
    approval = await services.complete_review.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=assessment.assessment_id,
            reviewer_id="analyst-2",
            decision=ReviewStatus.APPROVED,
            rationale="Escalation resolved; approving.",
        )
    )
    assert approval.review.decision == ReviewStatus.APPROVED

    stored_reviews = await services.list_reviews.execute(assessment.assessment_id)
    assert [r.review_id for r in stored_reviews] == [
        escalation.review.review_id,
        approval.review.review_id,
    ]


async def test_completing_review_on_an_already_finalized_assessment_is_rejected(
    services: Services,
) -> None:
    assessment = make_assessment()
    await services.bundle.assessments.add(assessment)

    await services.complete_review.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=assessment.assessment_id,
            reviewer_id="analyst-1",
            decision=ReviewStatus.APPROVED,
            rationale="Consistent with the available evidence.",
        )
    )

    services.clock.advance(timedelta(minutes=1))
    with pytest.raises(AssessmentAlreadyFinalizedError):
        await services.complete_review.execute(
            CompleteAssessmentReviewCommand(
                assessment_id=assessment.assessment_id,
                reviewer_id="analyst-2",
                decision=ReviewStatus.REJECTED,
                rationale="Changed my mind.",
            )
        )


async def test_completing_review_with_empty_rationale_is_rejected(services: Services) -> None:
    assessment = make_assessment()
    await services.bundle.assessments.add(assessment)

    with pytest.raises(ValidationError):
        await services.complete_review.execute(
            CompleteAssessmentReviewCommand(
                assessment_id=assessment.assessment_id,
                reviewer_id="analyst-1",
                decision=ReviewStatus.APPROVED,
                rationale="",
            )
        )


async def test_completing_review_escalated_without_escalation_reason_is_rejected(
    services: Services,
) -> None:
    assessment = make_assessment()
    await services.bundle.assessments.add(assessment)

    with pytest.raises(ValidationError):
        await services.complete_review.execute(
            CompleteAssessmentReviewCommand(
                assessment_id=assessment.assessment_id,
                reviewer_id="analyst-1",
                decision=ReviewStatus.ESCALATED,
                rationale="Needs senior review.",
                escalation_reason=None,
            )
        )


async def test_modified_disposition_preserves_the_original_assessment(
    services: Services,
) -> None:
    original = make_assessment()
    await services.bundle.assessments.add(original)

    revised = make_assessment(
        evidence_ids=original.evidence_ids,
        subject_entity_ids=original.subject_entity_ids,
        narrative="Analyst-clarified narrative.",
    )
    assert revised.assessment_id != original.assessment_id

    result = await services.complete_review.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=original.assessment_id,
            reviewer_id="analyst-1",
            decision=ReviewStatus.MODIFIED,
            rationale="Adjusted narrative for clarity.",
            revised_assessment=revised,
        )
    )

    assert result.audit_event.action == AuditAction.MODIFIED
    assert result.review.revised_assessment == revised

    # The original, stored Assessment is untouched -- MODIFIED never
    # mutates or replaces it, it only carries the revision inside the new
    # HumanReview.
    fetched_original = await services.get_assessment.execute(original.assessment_id)
    assert fetched_original == original
    with pytest.raises(RecordNotFoundError):
        await services.get_assessment.execute(revised.assessment_id)
