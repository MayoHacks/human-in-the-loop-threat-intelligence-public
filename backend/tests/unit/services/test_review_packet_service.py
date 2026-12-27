"""Unit-level tests for ``app.services.review_packet.GetHumanReviewPacket``'s
Task 8B (ADR-0016 D8, corrected) additions:

1. ``execute()``'s return shape is provably, still exactly a 6-tuple --
   the corrected mechanism (``get_current_review``, a wholly new,
   separately-callable method) never widens it. Mirrors the existing
   ``assert len(result) == 6`` precedent in
   ``tests/integration/test_review_packet_analyst_availability.py``.
2. ``get_current_review(assessment_id)``'s four states: no ``reviews``
   injected / injected with none existing / injected with one existing /
   injected with several existing (latest by ``reviewed_at`` wins).

Uses a minimal, hand-rolled ``HumanReviewPacketRepository`` test double
(same precedent as ``tests/unit/services/test_complete_assessment_review
.py``) rather than the real in-memory adapter's ownership-heavy ``add()``,
since these tests only need ``.get()`` to succeed.
"""

from datetime import timedelta
from uuid import UUID, uuid4

from app.adapters.memory import build_in_memory_repository_bundle
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.schemas.enums import ReviewStatus
from app.services.review_packet import GetHumanReviewPacket
from tests.unit.schemas.factories import SAMPLE_TIME, make_human_review, make_human_review_packet


class _StubHumanReviewPackets:
    def __init__(self, packet: HumanReviewPacket) -> None:
        self._packet = packet

    async def add(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
    ) -> None:
        raise NotImplementedError

    async def get(
        self, packet_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        assert packet_id == self._packet.packet_id
        return self._packet, [], [], []

    async def get_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        raise NotImplementedError


async def test_execute_return_shape_is_provably_still_a_six_tuple() -> None:
    packet = make_human_review_packet()
    service = GetHumanReviewPacket(_StubHumanReviewPackets(packet))

    result = await service.execute(packet.packet_id)

    assert len(result) == 6
    assert result[0] == packet
    assert result[1] == []
    assert result[2] == []
    assert result[3] == []
    assert result[4] is None


async def test_get_current_review_returns_none_when_reviews_not_injected() -> None:
    packet = make_human_review_packet()
    service = GetHumanReviewPacket(_StubHumanReviewPackets(packet))

    assert await service.get_current_review(uuid4()) is None


async def test_get_current_review_returns_none_when_no_review_exists() -> None:
    packet = make_human_review_packet()
    bundle = build_in_memory_repository_bundle()
    service = GetHumanReviewPacket(_StubHumanReviewPackets(packet), reviews=bundle.reviews)

    assert await service.get_current_review(uuid4()) is None


async def test_get_current_review_returns_the_one_existing_review() -> None:
    packet = make_human_review_packet()
    bundle = build_in_memory_repository_bundle()
    assessment_id = uuid4()
    review = make_human_review(assessment_id=assessment_id, reviewed_at=SAMPLE_TIME)
    await bundle.reviews.add(review)
    service = GetHumanReviewPacket(_StubHumanReviewPackets(packet), reviews=bundle.reviews)

    current = await service.get_current_review(assessment_id)

    assert current is not None
    assert current.review_id == review.review_id


async def test_get_current_review_latest_by_reviewed_at_wins_when_several_exist() -> None:
    packet = make_human_review_packet()
    bundle = build_in_memory_repository_bundle()
    assessment_id = uuid4()
    earlier = make_human_review(
        assessment_id=assessment_id,
        decision=ReviewStatus.ESCALATED,
        escalation_reason="Needs a second opinion.",
        reviewed_at=SAMPLE_TIME,
    )
    later = make_human_review(
        assessment_id=assessment_id,
        decision=ReviewStatus.APPROVED,
        reviewed_at=SAMPLE_TIME + timedelta(minutes=5),
    )
    await bundle.reviews.add(earlier)
    await bundle.reviews.add(later)
    service = GetHumanReviewPacket(_StubHumanReviewPackets(packet), reviews=bundle.reviews)

    current = await service.get_current_review(assessment_id)

    assert current is not None
    assert current.review_id == later.review_id
    assert current.decision == ReviewStatus.APPROVED
