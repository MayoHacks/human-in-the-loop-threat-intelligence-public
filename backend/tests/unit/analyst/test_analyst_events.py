"""Unit tests for the Phase 6 Task 6E named audit-event wrappers (ADR-0014
D12).
"""

from app.audit.analyst_events import (
    analyst_generation_attempt_failed_event,
    analyst_generation_attempt_succeeded_event,
    analyst_verification_recorded_event,
)
from app.schemas.analyst import AttemptStatus, FailureCategory, VerificationStatus
from app.schemas.enums import AuditAction
from tests.fixtures.analyst.packet_fixtures import FIXTURE_PACKET_ID, make_provenance
from tests.fixtures.analyst.persistence_fixtures import (
    make_generation_attempt,
    make_valid_verification_result,
)


def test_succeeded_event_carries_only_identifiers_and_metadata() -> None:
    attempt = make_generation_attempt()
    event = analyst_generation_attempt_succeeded_event(
        attempt=attempt, actor="analyst-agent", provenance=make_provenance()
    )
    assert event.action is AuditAction.ANALYST_GENERATION_ATTEMPT_SUCCEEDED
    assert event.subject_id == attempt.attempt_id
    assert event.details["provider_id"] == attempt.provider_id
    assert "diagnostic_excerpt" not in event.details
    assert "failure_detail" not in event.details
    assert "text" not in str(event.details).lower()


def test_failed_event_carries_failure_category_never_failure_detail() -> None:
    attempt = make_generation_attempt(
        status=AttemptStatus.FAILED,
        failure_category=FailureCategory.PROVIDER_TIMEOUT,
        failure_detail="provider call timed out after 123ms.",
        provider_model_id=None,
        prompt_id=None,
        prompt_version=None,
        analyst_output_id=None,
        verification_id=None,
    )
    event = analyst_generation_attempt_failed_event(
        attempt=attempt, actor="analyst-agent", provenance=make_provenance()
    )
    assert event.action is AuditAction.ANALYST_GENERATION_ATTEMPT_FAILED
    assert event.details["failure_category"] == FailureCategory.PROVIDER_TIMEOUT.value
    assert "failure_detail" not in event.details
    assert "123ms" not in str(event.details)
    assert "123ms" not in (event.reason or "")


def test_verification_event_carries_overall_status() -> None:
    verification = make_valid_verification_result()
    event = analyst_verification_recorded_event(
        verification=verification,
        human_review_packet_id=FIXTURE_PACKET_ID,
        actor="analyst-agent",
        provenance=make_provenance(),
    )
    assert event.action is AuditAction.ANALYST_VERIFICATION_RECORDED
    assert event.details["overall_status"] == verification.overall_status.value
    assert verification.overall_status is VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES
