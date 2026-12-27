"""Phase 5A human-review-packet read routes (ADR-0013, Task 5A-5).

Read-only: no route in this module creates, updates, or deletes a
``HumanReviewPacket`` -- packets are produced out-of-band (CLI/script) by
``BuildHumanReviewPacket``, never via HTTP (decision W.5). This module never
mutates Phase 2 review state -- it is a strict read of an already-built,
already-persisted aggregate. No free-text query parameter exists anywhere in
this module.
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import GetHumanReviewPacketServiceDep
from app.api.v1.mappers.review_packets import human_review_packet_to_response
from app.api.v1.schemas.review_packets import HumanReviewPacketResponse

router = APIRouter(tags=["review-packets"])


@router.get(
    "/review-packets/{packet_id}",
    response_model=HumanReviewPacketResponse,
    status_code=status.HTTP_200_OK,
)
async def get_review_packet(
    packet_id: UUID, service: GetHumanReviewPacketServiceDep
) -> HumanReviewPacketResponse:
    packet, claims, citations, links, analyst_composition, availability = await service.execute(
        packet_id
    )
    current_human_review = (
        await service.get_current_review(packet.assessment_id)
        if packet.assessment_id is not None
        else None
    )
    return human_review_packet_to_response(
        packet, claims, citations, links, analyst_composition, availability, current_human_review
    )


@router.get(
    "/assessments/{assessment_id}/review-packet",
    response_model=HumanReviewPacketResponse,
    status_code=status.HTTP_200_OK,
)
async def get_review_packet_for_assessment(
    assessment_id: UUID, service: GetHumanReviewPacketServiceDep
) -> HumanReviewPacketResponse:
    """Task 10D.1 (ADR-0018 D17's stop-and-propose contingency): the
    assessment-keyed discovery bridge -- resolves the same
    ``HumanReviewPacketResponse`` as ``get_review_packet`` above, but from
    an ``assessment_id`` rather than a ``packet_id``, exposing the
    already-existing ``HumanReviewPacketRepository.get_for_assessment``
    capability (latest ``created_at`` for this assessment, ties broken by
    ``packet_id`` ascending). Colocated with ``get_review_packet`` rather
    than ``app.api.v1.routes.assessments`` -- mirrors
    ``app.api.v1.routes.audit``'s existing precedent of a
    ``/assessments/{assessment_id}/...`` path living in its owning
    aggregate's route module (audit-events in ``audit.py``, not
    ``assessments.py``). ``assessment_id`` is known directly from the path
    here, so ``current_human_review`` is always resolved -- unlike
    ``get_review_packet`` above, which must first check
    ``packet.assessment_id is not None`` for the ``LOGISTIC_REGRESSION``-
    kind packets that carry no assessment linkage at all."""
    packet, claims, citations, links, analyst_composition, availability = (
        await service.execute_for_assessment(assessment_id)
    )
    current_human_review = await service.get_current_review(assessment_id)
    return human_review_packet_to_response(
        packet, claims, citations, links, analyst_composition, availability, current_human_review
    )
