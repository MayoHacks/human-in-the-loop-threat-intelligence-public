"""Mappers between review-lifecycle API v1 DTOs and domain records /
commands."""

from app.api.v1.mappers.assessments import (
    assessment_to_detail_response,
    revised_assessment_request_to_domain,
)
from app.api.v1.schemas.reviews import (
    CompleteReviewRequest,
    HumanReviewResponse,
    StartReviewRequest,
    SubmitForReviewRequest,
)
from app.schemas.review import HumanReview
from app.services.commands import (
    CompleteAssessmentReviewCommand,
    StartAssessmentReviewCommand,
    SubmitAssessmentForReviewCommand,
)


def submit_for_review_request_to_command(
    request: SubmitForReviewRequest,
) -> SubmitAssessmentForReviewCommand:
    return SubmitAssessmentForReviewCommand(
        assessment_id=request.assessment_id,
        submitted_by=request.submitted_by,
        actor_type=request.actor_type,
    )


def start_review_request_to_command(request: StartReviewRequest) -> StartAssessmentReviewCommand:
    return StartAssessmentReviewCommand(
        assessment_id=request.assessment_id,
        reviewer_id=request.reviewer_id,
    )


def complete_review_request_to_command(
    request: CompleteReviewRequest,
) -> CompleteAssessmentReviewCommand:
    revised_assessment = (
        revised_assessment_request_to_domain(request.revised_assessment)
        if request.revised_assessment is not None
        else None
    )
    return CompleteAssessmentReviewCommand(
        assessment_id=request.assessment_id,
        reviewer_id=request.reviewer_id,
        decision=request.decision,
        rationale=request.rationale,
        revised_assessment=revised_assessment,
        escalation_reason=request.escalation_reason,
        reviewed_packet_id=request.reviewed_packet_id,
    )


def human_review_to_response(review: HumanReview) -> HumanReviewResponse:
    revised_assessment = (
        assessment_to_detail_response(review.revised_assessment)
        if review.revised_assessment is not None
        else None
    )
    return HumanReviewResponse(
        review_id=review.review_id,
        assessment_id=review.assessment_id,
        reviewer_id=review.reviewer_id,
        decision=review.decision,
        rationale=review.rationale,
        reviewed_at=review.reviewed_at,
        revised_assessment=revised_assessment,
        escalation_reason=review.escalation_reason,
        is_synthetic=review.is_synthetic,
        reviewed_packet_id=review.reviewed_packet_id,
    )
