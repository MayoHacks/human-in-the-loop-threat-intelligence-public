"""Phase 6 analyst read routes (ADR-0014, Task 6E).

``GET``-only: no route in this module creates, updates, or deletes an
``AnalystOutput``/``GenerationAttempt``/``VerificationResult`` -- narrative
generation is CLI-only (``backend/scripts/generate_analyst_narrative.py``),
never triggered via HTTP (ADR-0014's API/CLI boundary; D-API-CLI). No route
here ever mutates ``AnalystRepositoryBundle`` state.
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import (
    GetAnalystOutputServiceDep,
    GetVerificationResultServiceDep,
    ListGenerationAttemptsServiceDep,
)
from app.api.v1.mappers.analyst import (
    analyst_output_to_response,
    generation_attempt_to_response,
    verification_result_to_response,
)
from app.api.v1.schemas.analyst import (
    AnalystOutputResponse,
    GenerationAttemptResponse,
    VerificationResultResponse,
)

router = APIRouter(tags=["analyst"])


@router.get(
    "/analyst/outputs/{output_id}",
    response_model=AnalystOutputResponse,
    status_code=status.HTTP_200_OK,
)
async def get_analyst_output(
    output_id: UUID, service: GetAnalystOutputServiceDep
) -> AnalystOutputResponse:
    output = await service.execute(output_id)
    return analyst_output_to_response(output)


@router.get(
    "/analyst/verification-results/{verification_id}",
    response_model=VerificationResultResponse,
    status_code=status.HTTP_200_OK,
)
async def get_verification_result(
    verification_id: UUID, service: GetVerificationResultServiceDep
) -> VerificationResultResponse:
    verification_result = await service.execute(verification_id)
    return verification_result_to_response(verification_result)


@router.get(
    "/analyst/packets/{packet_id}/generation-attempts",
    response_model=list[GenerationAttemptResponse],
    status_code=status.HTTP_200_OK,
)
async def list_generation_attempts(
    packet_id: UUID, service: ListGenerationAttemptsServiceDep
) -> list[GenerationAttemptResponse]:
    attempts = await service.execute(packet_id)
    return [generation_attempt_to_response(attempt) for attempt in attempts]
