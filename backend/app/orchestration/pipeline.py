from datetime import datetime
from uuid import UUID

from app.audit.service import (
    approved_event,
    assessment_created_event,
    escalated_event,
    modified_event,
    rejected_event,
    submitted_for_review_event,
)
from app.orchestration.results import (
    AssessmentCreationResult,
    AuditOnlyResult,
    ReviewDispositionResult,
)
from app.review.workflow import start_review, submit_review
from app.schemas.assessment import Assessment
from app.schemas.entities import SyntheticEntity
from app.schemas.enums import ReviewStatus
from app.schemas.evidence import EvidenceItem
from app.schemas.records import ObservedEvent
from app.schemas.review import HumanReview
from app.scoring.interfaces import RiskModel


def create_assessment(
    event: ObservedEvent,
    evidence: list[EvidenceItem],
    entities: list[SyntheticEntity],
    risk_model: RiskModel,
    *,
    actor: str = "rule-based-risk-model",
    generated_at: datetime,
) -> AssessmentCreationResult:
    """Step 1: score a validated event into a draft, pending-review Assessment."""
    assessment = risk_model.assess(event, evidence, entities, generated_at=generated_at)
    audit_event = assessment_created_event(
        assessment_id=assessment.assessment_id,
        actor=actor,
        occurred_at=generated_at,
        ruleset_version=assessment.model_version,
        provenance=assessment.provenance,
    )
    return AssessmentCreationResult(assessment=assessment, audit_event=audit_event)


def submit_for_review(
    assessment: Assessment,
    *,
    submitted_by: str,
    actor_type: str = "system",
    occurred_at: datetime,
) -> AuditOnlyResult:
    """Step 2: mark a draft Assessment as submitted for human review.

    A distinct call from create_assessment -- an assessment is never
    auto-submitted.
    """
    audit_event = submitted_for_review_event(
        assessment_id=assessment.assessment_id,
        actor=submitted_by,
        actor_type=actor_type,
        occurred_at=occurred_at,
        ruleset_version=assessment.model_version,
        provenance=assessment.provenance,
    )
    return AuditOnlyResult(audit_event=audit_event)


def begin_review(
    assessment: Assessment, *, reviewer_id: str, occurred_at: datetime
) -> AuditOnlyResult:
    """Step 3: a reviewer begins reviewing -- no disposition yet."""
    audit_event = start_review(
        assessment.assessment_id,
        reviewer_id,
        occurred_at,
        ruleset_version=assessment.model_version,
    )
    return AuditOnlyResult(audit_event=audit_event)


def review_assessment(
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
) -> ReviewDispositionResult:
    """Step 4: a reviewer submits a disposition (APPROVED/MODIFIED/REJECTED/ESCALATED).

    Delegates transition validation to review.workflow.submit_review, then
    emits the audit event matching the resulting decision.
    """
    review = submit_review(
        assessment,
        prior_reviews,
        reviewer_id=reviewer_id,
        decision=decision,
        rationale=rationale,
        reviewed_at=reviewed_at,
        revised_assessment=revised_assessment,
        escalation_reason=escalation_reason,
        reviewed_packet_id=reviewed_packet_id,
    )

    if review.decision == ReviewStatus.APPROVED:
        audit_event = approved_event(
            assessment_id=assessment.assessment_id,
            review_id=review.review_id,
            reviewer_id=reviewer_id,
            occurred_at=reviewed_at,
            rationale=review.rationale,
            ruleset_version=assessment.model_version,
            reviewed_packet_id=reviewed_packet_id,
        )
    elif review.decision == ReviewStatus.MODIFIED:
        audit_event = modified_event(
            assessment_id=assessment.assessment_id,
            review_id=review.review_id,
            reviewer_id=reviewer_id,
            occurred_at=reviewed_at,
            rationale=review.rationale,
            ruleset_version=assessment.model_version,
            reviewed_packet_id=reviewed_packet_id,
        )
    elif review.decision == ReviewStatus.REJECTED:
        audit_event = rejected_event(
            assessment_id=assessment.assessment_id,
            review_id=review.review_id,
            reviewer_id=reviewer_id,
            occurred_at=reviewed_at,
            rationale=review.rationale,
            ruleset_version=assessment.model_version,
            reviewed_packet_id=reviewed_packet_id,
        )
    else:
        assert review.decision == ReviewStatus.ESCALATED
        assert review.escalation_reason is not None
        audit_event = escalated_event(
            assessment_id=assessment.assessment_id,
            review_id=review.review_id,
            reviewer_id=reviewer_id,
            occurred_at=reviewed_at,
            escalation_reason=review.escalation_reason,
            ruleset_version=assessment.model_version,
            reviewed_packet_id=reviewed_packet_id,
        )

    return ReviewDispositionResult(review=review, audit_event=audit_event)
