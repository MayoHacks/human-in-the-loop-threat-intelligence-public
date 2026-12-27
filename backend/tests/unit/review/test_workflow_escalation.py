from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.review.workflow import current_disposition, is_finalized, submit_review
from app.schemas.enums import ReviewStatus
from tests.unit.schemas.factories import SAMPLE_TIME, make_assessment


def test_escalate_requires_escalation_reason() -> None:
    assessment = make_assessment()
    with pytest.raises(ValidationError):
        submit_review(
            assessment,
            [],
            reviewer_id="analyst-1",
            decision=ReviewStatus.ESCALATED,
            rationale="Ambiguous evidence.",
            reviewed_at=SAMPLE_TIME,
        )


def test_escalation_reason_forbidden_for_non_escalated_decisions() -> None:
    assessment = make_assessment()
    with pytest.raises(ValidationError):
        submit_review(
            assessment,
            [],
            reviewer_id="analyst-1",
            decision=ReviewStatus.APPROVED,
            rationale="Looks fine.",
            reviewed_at=SAMPLE_TIME,
            escalation_reason="Not applicable.",
        )


def test_escalated_review_is_not_finalized_and_allows_second_reviewer() -> None:
    assessment = make_assessment()
    escalation = submit_review(
        assessment,
        [],
        reviewer_id="analyst-1",
        decision=ReviewStatus.ESCALATED,
        rationale="Needs a second opinion.",
        reviewed_at=SAMPLE_TIME,
        escalation_reason="Conflicting signals require senior review.",
    )
    assert not is_finalized([escalation])
    assert current_disposition([escalation]) == ReviewStatus.ESCALATED

    resolved = submit_review(
        assessment,
        [escalation],
        reviewer_id="analyst-2",
        decision=ReviewStatus.REJECTED,
        rationale="On senior review, the risk is overstated.",
        reviewed_at=SAMPLE_TIME + timedelta(minutes=10),
    )
    assert is_finalized([escalation, resolved])
