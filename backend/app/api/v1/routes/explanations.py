"""Phase 5A explanation-packet read routes (ADR-0013, Task 5A-5).

Read-only: no route in this module creates, updates, or deletes an
``ExplanationPacket`` -- packets are produced out-of-band (CLI/script) by
``ExplainTrustedPrediction``/``ExplainDeterministicAssessment``, never via
HTTP (decision W.5). No free-text query parameter exists anywhere in this
module.
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import GetExplanationPacketServiceDep
from app.api.v1.mappers.explanations import explanation_packet_to_response
from app.api.v1.schemas.explanations import ExplanationPacketResponse

router = APIRouter(tags=["explanations"])


@router.get(
    "/explanations/{explanation_id}",
    response_model=ExplanationPacketResponse,
    status_code=status.HTTP_200_OK,
)
async def get_explanation_packet(
    explanation_id: UUID, service: GetExplanationPacketServiceDep
) -> ExplanationPacketResponse:
    packet, feature_contributions, rule_components = await service.execute(explanation_id)
    return explanation_packet_to_response(packet, feature_contributions, rule_components)
