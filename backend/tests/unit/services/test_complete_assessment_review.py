"""Unit/service-level tests for ``app.services.reviews.CompleteAssessmentReview``'s
Task 8B (ADR-0016 D6/D7) ``reviewed_packet_id`` validation: the fail-closed
repository-missing check, the ownership-mismatch check, and the guarantee
that neither a ``HumanReview`` row nor an audit event is ever persisted
unless both checks pass. All in-memory only -- no PostgreSQL dependency.

Uses a minimal, hand-rolled ``HumanReviewPacketRepository`` test double
(mirroring ``tests/unit/retrieval/test_interfaces.py``'s ``_StubEvidenceChunks``
precedent) rather than the real ``InMemoryHumanReviewPacketRepository``,
whose ``add()`` requires a full evidence-chunk/evidence-bundle/explanation
ownership chain that is irrelevant to what these tests are actually
exercising (``CompleteAssessmentReview`` only ever calls ``.get()``).
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.adapters.memory import InMemoryRepositoryBundle, build_in_memory_repository_bundle
from app.clock import FixedClock
from app.repositories.errors import (
    RecordNotFoundError,
    ReviewedPacketOwnershipError,
    ReviewedPacketRepositoryUnavailableError,
    TerminalReviewConflictError,
)
from app.schemas.audit import AuditEvent
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.schemas.enums import ReviewStatus
from app.schemas.review import HumanReview
from app.services.commands import CompleteAssessmentReviewCommand
from app.services.reviews import CompleteAssessmentReview
from tests.unit.schemas.factories import make_assessment, make_human_review_packet

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)


class _StubHumanReviewPackets:
    """Minimal ``HumanReviewPacketRepository`` test double: only ``.get()``
    is ever called by ``CompleteAssessmentReview``. Every other Protocol
    method raises if unexpectedly invoked, so a test would fail loudly
    rather than silently succeed via unintended behaviour."""

    def __init__(self, packets: dict[UUID, HumanReviewPacket]) -> None:
        self._packets = packets

    async def add(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
    ) -> None:
        raise NotImplementedError("not exercised by CompleteAssessmentReview")

    async def get(
        self, packet_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        try:
            packet = self._packets[packet_id]
        except KeyError:
            raise RecordNotFoundError(f"HumanReviewPacket {packet_id} not found.") from None
        return packet, [], [], []

    async def get_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        raise NotImplementedError("not exercised by CompleteAssessmentReview")


async def _seed_assessment(bundle: InMemoryRepositoryBundle) -> UUID:
    assessment = make_assessment()
    await bundle.assessments.add(assessment)
    return assessment.assessment_id


async def test_complete_review_with_no_reviewed_packet_id_is_unaffected() -> None:
    """Regression (item 3): existing behaviour with no packet id supplied
    is byte-for-byte unchanged -- no HumanReviewPacketRepository need even
    be injected."""
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    assessment_id = await _seed_assessment(bundle)
    service = CompleteAssessmentReview(bundle.assessments, bundle.reviews, bundle.audit, clock)

    result = await service.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=assessment_id,
            reviewer_id="analyst-1",
            decision=ReviewStatus.APPROVED,
            rationale="Reviewed against the available evidence.",
        )
    )

    assert result.review.reviewed_packet_id is None
    stored = await bundle.reviews.list_for_assessment(assessment_id)
    assert len(stored) == 1
    assert stored[0].reviewed_packet_id is None


async def test_valid_reviewed_packet_id_reaches_constructed_human_review() -> None:
    """Item 4: a valid, same-assessment packet id is accepted and reaches
    the persisted HumanReview."""
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    assessment_id = await _seed_assessment(bundle)
    packet = make_human_review_packet(assessment_id=assessment_id)
    packets = _StubHumanReviewPackets({packet.packet_id: packet})
    service = CompleteAssessmentReview(
        bundle.assessments, bundle.reviews, bundle.audit, clock, packets
    )

    result = await service.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=assessment_id,
            reviewer_id="analyst-1",
            decision=ReviewStatus.APPROVED,
            rationale="Reviewed against the available evidence.",
            reviewed_packet_id=packet.packet_id,
        )
    )

    assert result.review.reviewed_packet_id == packet.packet_id
    stored = await bundle.reviews.list_for_assessment(assessment_id)
    assert stored[0].reviewed_packet_id == packet.packet_id
    audit_events = await bundle.audit.list_for_subject(assessment_id)
    disposition_events = [e for e in audit_events if "review_id" in e.details]
    assert disposition_events[0].details["reviewed_packet_id"] == str(packet.packet_id)


async def test_reviewed_packet_id_for_a_packet_with_no_assessment_link_is_accepted() -> None:
    """A packet whose own ``assessment_id`` is ``None`` (no ownership
    conflict is possible) is accepted -- the ownership check only rejects
    a *disagreement*, never a packet that simply doesn't record a linkage."""
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    assessment_id = await _seed_assessment(bundle)
    packet = make_human_review_packet(assessment_id=None)
    packets = _StubHumanReviewPackets({packet.packet_id: packet})
    service = CompleteAssessmentReview(
        bundle.assessments, bundle.reviews, bundle.audit, clock, packets
    )

    result = await service.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=assessment_id,
            reviewer_id="analyst-1",
            decision=ReviewStatus.APPROVED,
            rationale="Reviewed against the available evidence.",
            reviewed_packet_id=packet.packet_id,
        )
    )
    assert result.review.reviewed_packet_id == packet.packet_id


async def test_nonexistent_reviewed_packet_id_raises_record_not_found() -> None:
    """Item 5."""
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    assessment_id = await _seed_assessment(bundle)
    packets = _StubHumanReviewPackets({})
    service = CompleteAssessmentReview(
        bundle.assessments, bundle.reviews, bundle.audit, clock, packets
    )
    missing_packet_id = uuid4()

    with pytest.raises(RecordNotFoundError):
        await service.execute(
            CompleteAssessmentReviewCommand(
                assessment_id=assessment_id,
                reviewer_id="analyst-1",
                decision=ReviewStatus.APPROVED,
                rationale="Reviewed against the available evidence.",
                reviewed_packet_id=missing_packet_id,
            )
        )

    # Item 8/9: no HumanReview persisted, no audit event appended.
    assert await bundle.reviews.list_for_assessment(assessment_id) == []
    assert await bundle.audit.list_for_subject(assessment_id) == []


async def test_reviewed_packet_id_ownership_mismatch_raises_and_persists_nothing() -> None:
    """Item 6, plus item 8/9's no-side-effect guarantee for this branch."""
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    assessment_id = await _seed_assessment(bundle)
    other_assessment_id = uuid4()
    packet = make_human_review_packet(assessment_id=other_assessment_id)
    packets = _StubHumanReviewPackets({packet.packet_id: packet})
    service = CompleteAssessmentReview(
        bundle.assessments, bundle.reviews, bundle.audit, clock, packets
    )

    with pytest.raises(ReviewedPacketOwnershipError):
        await service.execute(
            CompleteAssessmentReviewCommand(
                assessment_id=assessment_id,
                reviewer_id="analyst-1",
                decision=ReviewStatus.APPROVED,
                rationale="Reviewed against the available evidence.",
                reviewed_packet_id=packet.packet_id,
            )
        )

    assert await bundle.reviews.list_for_assessment(assessment_id) == []
    assert await bundle.audit.list_for_subject(assessment_id) == []


async def test_reviewed_packet_id_with_no_repository_injected_fails_closed() -> None:
    """Item 7 -- the one test test-auditor named non-negotiable. No
    ``HumanReviewPacketRepository`` was injected into
    ``CompleteAssessmentReview``, so supplying ``reviewed_packet_id`` must
    fail closed rather than silently persisting an unvalidated reference."""
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    assessment_id = await _seed_assessment(bundle)
    service = CompleteAssessmentReview(bundle.assessments, bundle.reviews, bundle.audit, clock)

    with pytest.raises(ReviewedPacketRepositoryUnavailableError):
        await service.execute(
            CompleteAssessmentReviewCommand(
                assessment_id=assessment_id,
                reviewer_id="analyst-1",
                decision=ReviewStatus.APPROVED,
                rationale="Reviewed against the available evidence.",
                reviewed_packet_id=uuid4(),
            )
        )

    # Item 8/9: no HumanReview persisted, no audit event appended.
    assert await bundle.reviews.list_for_assessment(assessment_id) == []
    assert await bundle.audit.list_for_subject(assessment_id) == []


async def test_existing_review_status_transitions_unaffected_by_reviewed_packet_id() -> None:
    """Item 12: a MODIFIED disposition (with its own pre-existing
    ``revised_assessment`` invariants) still behaves exactly as before,
    whether or not a valid ``reviewed_packet_id`` is also supplied."""
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    original = make_assessment()
    await bundle.assessments.add(original)
    revised = make_assessment(
        evidence_ids=original.evidence_ids, subject_entity_ids=original.subject_entity_ids
    )
    packet = make_human_review_packet(assessment_id=original.assessment_id)
    packets = _StubHumanReviewPackets({packet.packet_id: packet})
    service = CompleteAssessmentReview(
        bundle.assessments, bundle.reviews, bundle.audit, clock, packets
    )

    result = await service.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=original.assessment_id,
            reviewer_id="analyst-1",
            decision=ReviewStatus.MODIFIED,
            rationale="Corrected risk tier after reviewing raw evidence.",
            revised_assessment=revised,
            reviewed_packet_id=packet.packet_id,
        )
    )

    assert result.review.decision == ReviewStatus.MODIFIED
    assert result.review.revised_assessment == revised
    assert result.review.reviewed_packet_id == packet.packet_id


# --- Task 9C (ADR-0017 D2) regression: TerminalReviewConflictError must
# never be caught or translated by CompleteAssessmentReview.execute --------


class _FailingReviews:
    """Minimal ``ReviewRepository`` test double: ``add`` always raises
    ``TerminalReviewConflictError``, simulating the Postgres backend's own
    terminal-uniqueness-race translation (ADR-0017 D2) without needing a
    real database. Records how many times ``add`` was actually called."""

    def __init__(self) -> None:
        self.add_calls = 0

    async def add(self, review: HumanReview) -> None:
        self.add_calls += 1
        raise TerminalReviewConflictError(
            "simulated: a concurrent completion committed first."
        )

    async def list_for_assessment(self, assessment_id: UUID) -> list[HumanReview]:
        return []


class _SpyAudit:
    """Minimal ``AuditRepository`` test double recording every ``append``
    call, so a test can assert it was never reached."""

    def __init__(self) -> None:
        self.appended: list[AuditEvent] = []

    async def append(self, event: AuditEvent) -> None:
        self.appended.append(event)

    async def list_for_subject(self, subject_id: UUID) -> list[AuditEvent]:
        return []

    async def list_all(self) -> list[AuditEvent]:
        return []


async def test_terminal_review_conflict_error_propagates_unchanged_from_execute() -> None:
    """Regression guard for ADR-0017 D2's explicit "never touches
    execute()'s own control flow" requirement: a repository-layer
    TerminalReviewConflictError is never caught, re-raised as any other
    type, or allowed to reach the audit-append line."""
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    assessment_id = await _seed_assessment(bundle)
    reviews = _FailingReviews()
    audit = _SpyAudit()
    service = CompleteAssessmentReview(bundle.assessments, reviews, audit, clock)

    with pytest.raises(TerminalReviewConflictError):
        await service.execute(
            CompleteAssessmentReviewCommand(
                assessment_id=assessment_id,
                reviewer_id="analyst-1",
                decision=ReviewStatus.APPROVED,
                rationale="Reviewed against the available evidence.",
            )
        )

    assert reviews.add_calls == 1
    assert audit.appended == []
