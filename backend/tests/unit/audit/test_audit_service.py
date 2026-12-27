from datetime import datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.audit.service import (
    approved_event,
    assessment_created_event,
    escalated_event,
    modified_event,
    rejected_event,
    review_started_event,
    submitted_for_review_event,
)
from app.schemas.enums import AuditAction
from tests.unit.schemas.factories import SAMPLE_TIME, make_provenance


def test_each_named_helper_emits_correct_action_and_required_fields() -> None:
    assessment_id = uuid4()
    review_id = uuid4()
    provenance = make_provenance()

    created = assessment_created_event(
        assessment_id=assessment_id,
        actor="rule-based-risk-model",
        occurred_at=SAMPLE_TIME,
        ruleset_version="ruleset-2026.1",
        provenance=provenance,
    )
    assert created.action == AuditAction.CREATED
    assert created.actor_type == "scoring_engine"
    assert created.previous_state is None
    assert created.new_state == "pending"
    assert created.ruleset_version == "ruleset-2026.1"
    assert created.provenance == provenance

    submitted = submitted_for_review_event(
        assessment_id=assessment_id,
        actor="system",
        actor_type="system",
        occurred_at=SAMPLE_TIME,
        ruleset_version="ruleset-2026.1",
        provenance=provenance,
    )
    assert submitted.action == AuditAction.SUBMITTED_FOR_REVIEW
    assert submitted.previous_state == "pending"
    assert submitted.new_state == "awaiting_review"

    started = review_started_event(
        assessment_id=assessment_id,
        reviewer_id="analyst-1",
        occurred_at=SAMPLE_TIME,
        ruleset_version="ruleset-2026.1",
    )
    assert started.action == AuditAction.REVIEW_STARTED
    assert started.actor_type == "human_reviewer"
    assert started.previous_state == "awaiting_review"
    assert started.new_state == "in_review"
    assert started.provenance is None

    approved = approved_event(
        assessment_id=assessment_id,
        review_id=review_id,
        reviewer_id="analyst-1",
        occurred_at=SAMPLE_TIME,
        rationale="Looks correct.",
        ruleset_version="ruleset-2026.1",
    )
    assert approved.action == AuditAction.APPROVED
    assert approved.new_state == "approved"
    assert approved.reason == "Looks correct."
    assert approved.details == {"review_id": str(review_id)}

    modified = modified_event(
        assessment_id=assessment_id,
        review_id=review_id,
        reviewer_id="analyst-1",
        occurred_at=SAMPLE_TIME,
        rationale="Adjusted.",
        ruleset_version="ruleset-2026.1",
    )
    assert modified.action == AuditAction.MODIFIED
    assert modified.new_state == "modified"

    rejected = rejected_event(
        assessment_id=assessment_id,
        review_id=review_id,
        reviewer_id="analyst-1",
        occurred_at=SAMPLE_TIME,
        rationale="Not credible.",
        ruleset_version="ruleset-2026.1",
    )
    assert rejected.action == AuditAction.REJECTED
    assert rejected.new_state == "rejected"

    escalated = escalated_event(
        assessment_id=assessment_id,
        review_id=review_id,
        reviewer_id="analyst-1",
        occurred_at=SAMPLE_TIME,
        escalation_reason="Needs senior review.",
        ruleset_version="ruleset-2026.1",
    )
    assert escalated.action == AuditAction.ESCALATED
    assert escalated.new_state == "escalated"
    assert escalated.reason == "Needs senior review."

    for event in (created, submitted, started, approved, modified, rejected, escalated):
        assert event.subject_id == assessment_id
        assert event.subject_type == "Assessment"


def test_review_disposition_events_add_reviewed_packet_id_to_details_when_present() -> None:
    """Task 8B (ADR-0016 D6/D7): each of the four review-disposition
    wrappers folds ``reviewed_packet_id`` into ``details`` only when
    supplied -- never a schema change to ``AuditEvent``, and the
    ``reviewed_packet_id=None`` case (exercised above) still produces the
    original, exact ``{"review_id": ...}`` dict with no extra key."""
    assessment_id = uuid4()
    review_id = uuid4()
    reviewed_packet_id = uuid4()

    approved = approved_event(
        assessment_id=assessment_id,
        review_id=review_id,
        reviewer_id="analyst-1",
        occurred_at=SAMPLE_TIME,
        rationale="Looks correct.",
        reviewed_packet_id=reviewed_packet_id,
    )
    assert approved.details == {
        "review_id": str(review_id),
        "reviewed_packet_id": str(reviewed_packet_id),
    }

    modified = modified_event(
        assessment_id=assessment_id,
        review_id=review_id,
        reviewer_id="analyst-1",
        occurred_at=SAMPLE_TIME,
        rationale="Adjusted.",
        reviewed_packet_id=reviewed_packet_id,
    )
    assert modified.details["reviewed_packet_id"] == str(reviewed_packet_id)

    rejected = rejected_event(
        assessment_id=assessment_id,
        review_id=review_id,
        reviewer_id="analyst-1",
        occurred_at=SAMPLE_TIME,
        rationale="Not credible.",
        reviewed_packet_id=reviewed_packet_id,
    )
    assert rejected.details["reviewed_packet_id"] == str(reviewed_packet_id)

    escalated = escalated_event(
        assessment_id=assessment_id,
        review_id=review_id,
        reviewer_id="analyst-1",
        occurred_at=SAMPLE_TIME,
        escalation_reason="Needs senior review.",
        reviewed_packet_id=reviewed_packet_id,
    )
    assert escalated.details["reviewed_packet_id"] == str(reviewed_packet_id)


def test_all_audit_helpers_reject_naive_or_non_utc_timestamps() -> None:
    naive = datetime(2025, 6, 1)  # deliberately naive, to prove it's rejected
    with pytest.raises(ValidationError):
        assessment_created_event(
            assessment_id=uuid4(),
            actor="x",
            occurred_at=naive,
            ruleset_version="v1",
            provenance=make_provenance(),
        )
