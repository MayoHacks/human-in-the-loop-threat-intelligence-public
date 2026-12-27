from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.errors import DomainError
from app.review.errors import (
    AssessmentAlreadyFinalizedError,
    InvalidAssessmentRevisionError,
    NonMonotonicReviewTimestampError,
    ReviewError,
)
from app.review.workflow import current_disposition, is_finalized, submit_review
from app.schemas.enums import ReviewStatus
from tests.unit.schemas.factories import SAMPLE_TIME, make_assessment


@pytest.mark.parametrize(
    ("decision", "kwargs"),
    [
        (ReviewStatus.APPROVED, {}),
        (ReviewStatus.REJECTED, {}),
        (ReviewStatus.ESCALATED, {"escalation_reason": "Requires senior analyst review."}),
    ],
)
def test_valid_dispositions_from_pending(decision: ReviewStatus, kwargs: dict[str, Any]) -> None:
    assessment = make_assessment()
    review = submit_review(
        assessment,
        [],
        reviewer_id="analyst-1",
        decision=decision,
        rationale="Reviewed against the available evidence.",
        reviewed_at=SAMPLE_TIME,
        **kwargs,
    )
    assert review.decision == decision
    assert review.assessment_id == assessment.assessment_id


def test_pending_disposition_is_rejected_by_schema() -> None:
    assessment = make_assessment()
    with pytest.raises(ValidationError):
        submit_review(
            assessment,
            [],
            reviewer_id="analyst-1",
            decision=ReviewStatus.PENDING,
            rationale="x",
            reviewed_at=SAMPLE_TIME,
        )


def test_escalated_allows_new_review_round() -> None:
    assessment = make_assessment()
    escalation = submit_review(
        assessment,
        [],
        reviewer_id="analyst-1",
        decision=ReviewStatus.ESCALATED,
        rationale="Needs a second opinion.",
        reviewed_at=SAMPLE_TIME,
        escalation_reason="Ambiguous evidence.",
    )
    assert not is_finalized([escalation])

    follow_up = submit_review(
        assessment,
        [escalation],
        reviewer_id="analyst-2",
        decision=ReviewStatus.APPROVED,
        rationale="Confirmed after second review.",
        reviewed_at=SAMPLE_TIME + timedelta(minutes=5),
    )
    assert current_disposition([escalation, follow_up]) == ReviewStatus.APPROVED


@pytest.mark.parametrize("decision", [ReviewStatus.APPROVED, ReviewStatus.REJECTED])
def test_finalized_disposition_rejects_further_review(decision: ReviewStatus) -> None:
    assessment = make_assessment()
    first = submit_review(
        assessment,
        [],
        reviewer_id="analyst-1",
        decision=decision,
        rationale="Reviewed.",
        reviewed_at=SAMPLE_TIME,
    )
    with pytest.raises(AssessmentAlreadyFinalizedError):
        submit_review(
            assessment,
            [first],
            reviewer_id="analyst-2",
            decision=ReviewStatus.APPROVED,
            rationale="Trying again.",
            reviewed_at=SAMPLE_TIME + timedelta(minutes=1),
        )


def test_non_monotonic_reviewed_at_rejected() -> None:
    assessment = make_assessment()
    escalation = submit_review(
        assessment,
        [],
        reviewer_id="analyst-1",
        decision=ReviewStatus.ESCALATED,
        rationale="Needs review.",
        reviewed_at=SAMPLE_TIME,
        escalation_reason="Ambiguous.",
    )
    with pytest.raises(NonMonotonicReviewTimestampError):
        submit_review(
            assessment,
            [escalation],
            reviewer_id="analyst-2",
            decision=ReviewStatus.APPROVED,
            rationale="Confirmed.",
            reviewed_at=SAMPLE_TIME,
        )


def test_reject_requires_non_empty_rationale() -> None:
    assessment = make_assessment()
    with pytest.raises(ValidationError):
        submit_review(
            assessment,
            [],
            reviewer_id="analyst-1",
            decision=ReviewStatus.REJECTED,
            rationale="",
            reviewed_at=SAMPLE_TIME,
        )


@pytest.mark.parametrize(
    "error_cls",
    [
        AssessmentAlreadyFinalizedError,
        InvalidAssessmentRevisionError,
        NonMonotonicReviewTimestampError,
    ],
)
def test_all_review_errors_subclass_domain_error(error_cls: type[ReviewError]) -> None:
    assert issubclass(error_cls, ReviewError)
    assert issubclass(error_cls, DomainError)


def test_submit_review_threads_reviewed_packet_id_into_constructed_review() -> None:
    """Task 8B (ADR-0016 D6/D7): ``reviewed_packet_id`` is copied through
    verbatim into the constructed ``HumanReview`` -- no lookup, no
    validation, that responsibility stays at the application-service
    layer (``CompleteAssessmentReview``)."""
    assessment = make_assessment()
    packet_id = uuid4()
    review = submit_review(
        assessment,
        [],
        reviewer_id="analyst-1",
        decision=ReviewStatus.APPROVED,
        rationale="Reviewed against the available evidence.",
        reviewed_at=SAMPLE_TIME,
        reviewed_packet_id=packet_id,
    )
    assert review.reviewed_packet_id == packet_id


def test_submit_review_defaults_reviewed_packet_id_to_none() -> None:
    """Regression: omitting the new keyword produces byte-for-byte the
    same behaviour as before Task 8B."""
    assessment = make_assessment()
    review = submit_review(
        assessment,
        [],
        reviewer_id="analyst-1",
        decision=ReviewStatus.APPROVED,
        rationale="Reviewed against the available evidence.",
        reviewed_at=SAMPLE_TIME,
    )
    assert review.reviewed_packet_id is None
