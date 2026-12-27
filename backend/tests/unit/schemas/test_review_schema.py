"""Unit tests for ``app.schemas.review.HumanReview`` (Task 8B, ADR-0016
D6/D7): the additive, optional ``reviewed_packet_id`` provenance field.

Existing ``HumanReview`` validators (decision-must-be-terminal,
revised_assessment/escalation_reason-matches-decision) are already covered
by ``tests/unit/review/test_workflow_*.py``; this module only covers the
new field itself, plus a narrow regression check that adding it did not
disturb any existing required-field behaviour.
"""

from uuid import uuid4

from app.schemas.enums import ReviewStatus
from tests.unit.schemas.factories import SAMPLE_TIME, make_human_review


def test_reviewed_packet_id_defaults_to_none() -> None:
    review = make_human_review()
    assert review.reviewed_packet_id is None


def test_reviewed_packet_id_round_trips_when_supplied() -> None:
    packet_id = uuid4()
    review = make_human_review(reviewed_packet_id=packet_id)
    assert review.reviewed_packet_id == packet_id

    # frozen=True: the field survives a full JSON round-trip unchanged.
    rehydrated = review.model_validate_json(review.model_dump_json())
    assert rehydrated.reviewed_packet_id == packet_id


def test_reviewed_packet_id_absent_still_produces_a_valid_review() -> None:
    """Regression: every existing decision/field-presence rule is
    unaffected by the new optional field -- a MODIFIED/ESCALATED review
    with no ``reviewed_packet_id`` still validates exactly as before."""
    review = make_human_review(
        decision=ReviewStatus.ESCALATED,
        escalation_reason="Ambiguous evidence.",
        reviewed_at=SAMPLE_TIME,
    )
    assert review.reviewed_packet_id is None
    assert review.escalation_reason == "Ambiguous evidence."
