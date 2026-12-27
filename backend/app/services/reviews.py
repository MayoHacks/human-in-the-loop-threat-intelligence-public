"""Review-lifecycle use cases (Phase 3A; ADR-0009).

Each use case here loads its state from the injected repositories, delegates
transition validation and audit-event construction to
``app.orchestration.pipeline`` (which in turn delegates to
``app.review.workflow`` and ``app.audit.service``), and persists the result
sequentially. None of the transition rules -- finalized-assessment
rejection, monotonic review timestamps, MODIFIED's evidence/entity
invariants, required-field-per-decision -- are re-implemented here; every
domain error they raise (``app.review.errors.ReviewError`` subclasses, or a
pydantic ``ValidationError`` from ``HumanReview`` itself) propagates
unchanged to the caller.
"""

from uuid import UUID

from app.clock import Clock
from app.orchestration.pipeline import begin_review, review_assessment, submit_for_review
from app.orchestration.results import AuditOnlyResult, ReviewDispositionResult
from app.repositories.errors import (
    ReviewedPacketOwnershipError,
    ReviewedPacketRepositoryUnavailableError,
)
from app.repositories.interfaces import AssessmentRepository, AuditRepository, ReviewRepository
from app.repositories.retrieval_interfaces import HumanReviewPacketRepository
from app.schemas.review import HumanReview
from app.services.commands import (
    CompleteAssessmentReviewCommand,
    StartAssessmentReviewCommand,
    SubmitAssessmentForReviewCommand,
)


class SubmitAssessmentForReview:
    """Marks a stored, draft ``Assessment`` as submitted for human review
    and appends the SUBMITTED_FOR_REVIEW audit event."""

    def __init__(
        self,
        assessments: AssessmentRepository,
        audit: AuditRepository,
        clock: Clock,
    ) -> None:
        self._assessments = assessments
        self._audit = audit
        self._clock = clock

    async def execute(self, command: SubmitAssessmentForReviewCommand) -> AuditOnlyResult:
        assessment = await self._assessments.get(command.assessment_id)
        result = submit_for_review(
            assessment,
            submitted_by=command.submitted_by,
            actor_type=command.actor_type,
            occurred_at=self._clock.now(),
        )
        await self._audit.append(result.audit_event)
        return result


class StartAssessmentReview:
    """Records that a reviewer has begun reviewing a stored ``Assessment``
    and appends the REVIEW_STARTED audit event. No disposition exists yet."""

    def __init__(
        self,
        assessments: AssessmentRepository,
        audit: AuditRepository,
        clock: Clock,
    ) -> None:
        self._assessments = assessments
        self._audit = audit
        self._clock = clock

    async def execute(self, command: StartAssessmentReviewCommand) -> AuditOnlyResult:
        assessment = await self._assessments.get(command.assessment_id)
        result = begin_review(
            assessment,
            reviewer_id=command.reviewer_id,
            occurred_at=self._clock.now(),
        )
        await self._audit.append(result.audit_event)
        return result


class CompleteAssessmentReview:
    """Submits a reviewer's disposition (APPROVED/MODIFIED/REJECTED/
    ESCALATED) for a stored ``Assessment``, stores the resulting
    ``HumanReview``, and appends the matching audit event.

    A MODIFIED disposition's ``revised_assessment`` is stored only inside
    the new ``HumanReview`` record, never as a second ``AssessmentRepository``
    entry -- the original ``Assessment`` is never mutated or replaced, per
    ``docs/architecture.md``'s "original records are never mutated"
    principle.
    """

    def __init__(
        self,
        assessments: AssessmentRepository,
        reviews: ReviewRepository,
        audit: AuditRepository,
        clock: Clock,
        human_review_packets: HumanReviewPacketRepository | None = None,
    ) -> None:
        self._assessments = assessments
        self._reviews = reviews
        self._audit = audit
        self._clock = clock
        self._human_review_packets = human_review_packets

    async def execute(self, command: CompleteAssessmentReviewCommand) -> ReviewDispositionResult:
        assessment = await self._assessments.get(command.assessment_id)
        prior_reviews = await self._reviews.list_for_assessment(command.assessment_id)

        result = review_assessment(
            assessment,
            prior_reviews,
            reviewer_id=command.reviewer_id,
            decision=command.decision,
            rationale=command.rationale,
            reviewed_at=self._clock.now(),
            revised_assessment=command.revised_assessment,
            escalation_reason=command.escalation_reason,
            reviewed_packet_id=command.reviewed_packet_id,
        )

        # Validate the (optional) reviewed_packet_id reference before any
        # write. Fail closed if no HumanReviewPacketRepository was injected
        # (the reference cannot be validated at all), and reject a packet
        # that belongs to a different assessment -- neither check has any
        # side effect if it raises, so no HumanReview row or audit event is
        # ever persisted for a rejected reference.
        if command.reviewed_packet_id is not None:
            if self._human_review_packets is None:
                raise ReviewedPacketRepositoryUnavailableError(
                    f"reviewed_packet_id {command.reviewed_packet_id} was supplied but no "
                    "HumanReviewPacketRepository was injected into CompleteAssessmentReview; "
                    "refusing to persist an unvalidated packet reference."
                )
            packet, _claims, _citations, _links = await self._human_review_packets.get(
                command.reviewed_packet_id
            )
            if packet.assessment_id is not None and packet.assessment_id != command.assessment_id:
                raise ReviewedPacketOwnershipError(
                    f"reviewed_packet_id {command.reviewed_packet_id} belongs to assessment "
                    f"{packet.assessment_id}, not the assessment being reviewed "
                    f"({command.assessment_id})."
                )

        # Sequential, not gathered: Phase 3B must be able to wrap this call
        # sequence in a single transaction without restructuring it.
        await self._reviews.add(result.review)
        await self._audit.append(result.audit_event)

        return result


class ListAssessmentReviews:
    """Lists every stored ``HumanReview`` for one assessment via
    ``ReviewRepository``, in that repository's documented total order."""

    def __init__(self, reviews: ReviewRepository) -> None:
        self._reviews = reviews

    async def execute(self, assessment_id: UUID) -> list[HumanReview]:
        return await self._reviews.list_for_assessment(assessment_id)
