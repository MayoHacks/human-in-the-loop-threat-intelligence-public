from datetime import datetime
from uuid import UUID

from app.audit.service import review_started_event
from app.review.errors import (
    AssessmentAlreadyFinalizedError,
    InvalidAssessmentRevisionError,
    NonMonotonicReviewTimestampError,
)
from app.schemas.assessment import Assessment
from app.schemas.audit import AuditEvent
from app.schemas.enums import ReviewStatus
from app.schemas.review import HumanReview

_TERMINAL_DECISIONS = (ReviewStatus.APPROVED, ReviewStatus.MODIFIED, ReviewStatus.REJECTED)


def current_disposition(prior_reviews: list[HumanReview]) -> ReviewStatus:
    """The disposition of the latest review, or PENDING if none exist yet."""
    if not prior_reviews:
        return ReviewStatus.PENDING
    return max(prior_reviews, key=lambda review: review.reviewed_at).decision


def is_finalized(prior_reviews: list[HumanReview]) -> bool:
    """True iff the latest disposition is terminal.

    ESCALATED is deliberately excluded -- it is the only disposition that
    opens a new review round, per the requirement that escalation is the
    sanctioned path to "a new review version".
    """
    return current_disposition(prior_reviews) in _TERMINAL_DECISIONS


def start_review(
    assessment_id: UUID,
    reviewer_id: str,
    occurred_at: datetime,
    *,
    ruleset_version: str | None = None,
) -> AuditEvent:
    """Mark that a reviewer has begun reviewing an assessment.

    No HumanReview exists yet at this point (the disposition is unknown),
    so this only produces the REVIEW_STARTED audit event.
    """
    return review_started_event(
        assessment_id=assessment_id,
        reviewer_id=reviewer_id,
        occurred_at=occurred_at,
        ruleset_version=ruleset_version,
    )


def submit_review(
    assessment: Assessment,
    prior_reviews: list[HumanReview],
    *,
    reviewer_id: str,
    decision: ReviewStatus,
    rationale: str,
    reviewed_at: datetime,
    revised_assessment: Assessment | None = None,
    escalation_reason: str | None = None,
    reviewed_packet_id: UUID | None = None,
) -> HumanReview:
    """Validate the requested transition and construct the resulting HumanReview.

    Field-presence requirements per disposition (``revised_assessment``
    required for MODIFIED, ``escalation_reason`` required for ESCALATED) are
    enforced by HumanReview's own validators. This function enforces the
    transition-level rules that need the review history and the original
    Assessment, which a schema validator alone can't see.
    """
    if is_finalized(prior_reviews):
        raise AssessmentAlreadyFinalizedError(
            f"Assessment {assessment.assessment_id} already has a finalized disposition "
            f"({current_disposition(prior_reviews).value}); no further review is permitted."
        )

    if prior_reviews:
        latest_reviewed_at = max(review.reviewed_at for review in prior_reviews)
        if reviewed_at <= latest_reviewed_at:
            raise NonMonotonicReviewTimestampError(
                f"reviewed_at {reviewed_at.isoformat()} must be strictly after the latest "
                f"existing review at {latest_reviewed_at.isoformat()}."
            )

    if decision == ReviewStatus.MODIFIED and revised_assessment is not None:
        if revised_assessment.assessment_id == assessment.assessment_id:
            raise InvalidAssessmentRevisionError(
                "revised_assessment must have a new assessment_id, distinct from the "
                "original assessment being reviewed."
            )
        if revised_assessment.evidence_ids != assessment.evidence_ids:
            raise InvalidAssessmentRevisionError(
                "revised_assessment must not change evidence_ids from the original assessment."
            )
        if revised_assessment.subject_entity_ids != assessment.subject_entity_ids:
            raise InvalidAssessmentRevisionError(
                "revised_assessment must not change subject_entity_ids from the original "
                "assessment."
            )

    return HumanReview(
        assessment_id=assessment.assessment_id,
        reviewer_id=reviewer_id,
        decision=decision,
        rationale=rationale,
        reviewed_at=reviewed_at,
        revised_assessment=revised_assessment,
        escalation_reason=escalation_reason,
        reviewed_packet_id=reviewed_packet_id,
    )
