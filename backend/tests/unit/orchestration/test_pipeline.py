"""Unit-level tests for ``app.orchestration.pipeline`` (no unit-level test
file existed for this module before Task 8B; only integration coverage
did).

Focuses narrowly on ``review_assessment()``'s ``reviewed_packet_id``
threading (Task 8B, ADR-0016 D6/D7): the value must reach both the
constructed ``HumanReview`` (via ``review.workflow.submit_review``) and
the emitted audit event's ``details`` (via ``app.audit.service``'s four
disposition wrappers), for every terminal decision, in the same call.
"""

from uuid import uuid4

import pytest

from app.orchestration.pipeline import review_assessment
from app.schemas.enums import ReviewStatus
from tests.unit.schemas.factories import SAMPLE_TIME, make_assessment


@pytest.mark.parametrize(
    ("decision", "escalation_reason"),
    [
        (ReviewStatus.APPROVED, None),
        (ReviewStatus.REJECTED, None),
        (ReviewStatus.ESCALATED, "Needs senior review."),
    ],
)
def test_review_assessment_threads_reviewed_packet_id_into_review_and_audit_event(
    decision: ReviewStatus, escalation_reason: str | None
) -> None:
    assessment = make_assessment()
    packet_id = uuid4()

    result = review_assessment(
        assessment,
        [],
        reviewer_id="analyst-1",
        decision=decision,
        rationale="Reviewed against the available evidence.",
        reviewed_at=SAMPLE_TIME,
        escalation_reason=escalation_reason,
        reviewed_packet_id=packet_id,
    )

    assert result.review.reviewed_packet_id == packet_id
    assert result.audit_event.details["reviewed_packet_id"] == str(packet_id)
    # review_id is always present alongside it -- reviewed_packet_id is
    # additive, never a replacement for the existing key.
    assert result.audit_event.details["review_id"] == str(result.review.review_id)


def test_review_assessment_without_reviewed_packet_id_is_unaffected() -> None:
    """Regression: omitting the new keyword produces byte-for-byte the same
    behaviour as before Task 8B -- no ``reviewed_packet_id`` key at all in
    ``details``."""
    assessment = make_assessment()
    result = review_assessment(
        assessment,
        [],
        reviewer_id="analyst-1",
        decision=ReviewStatus.APPROVED,
        rationale="Reviewed against the available evidence.",
        reviewed_at=SAMPLE_TIME,
    )
    assert result.review.reviewed_packet_id is None
    assert "reviewed_packet_id" not in result.audit_event.details
    assert result.audit_event.details == {"review_id": str(result.review.review_id)}
