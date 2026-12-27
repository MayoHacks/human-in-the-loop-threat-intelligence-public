"""Observed-event, evidence, and synthetic-entity ingestion routes, plus the
observed-event read route (Phase 3A; ADR-0009).

Every write route here delegates entirely to its matching application
service (``IngestObservedEvent``/``IngestEvidenceItem``/
``IngestSyntheticEntity``), which itself enforces the synthetic-data
attestation gate in ``app.services.ingestion``. No route re-implements or
bypasses that gate. ``GET /events/{event_id}`` depends on the thin
``GetObservedEvent`` read use case (``app.services.assessments``), not on
``ObservedEventRepositoryDep`` directly, so every route in this module
depends on an application service, never a repository.
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import (
    GetObservedEventServiceDep,
    IngestEvidenceItemServiceDep,
    IngestObservedEventServiceDep,
    IngestSyntheticEntityServiceDep,
)
from app.api.v1.mappers.ingestion import (
    evidence_item_request_to_command,
    evidence_item_to_response,
    observed_event_request_to_command,
    observed_event_to_response,
    synthetic_entity_request_to_command,
    synthetic_entity_to_response,
)
from app.api.v1.schemas.ingestion import (
    EvidenceItemResponse,
    IngestEvidenceItemRequest,
    IngestObservedEventRequest,
    IngestSyntheticEntityRequest,
    ObservedEventResponse,
    SyntheticEntityResponse,
)

router = APIRouter(tags=["events"])


@router.post(
    "/events",
    response_model=ObservedEventResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_observed_event(
    request: IngestObservedEventRequest,
    service: IngestObservedEventServiceDep,
) -> ObservedEventResponse:
    command = observed_event_request_to_command(request)
    event = await service.execute(command)
    return observed_event_to_response(event)


@router.get(
    "/events/{event_id}",
    response_model=ObservedEventResponse,
    status_code=status.HTTP_200_OK,
)
async def get_observed_event(
    event_id: UUID,
    service: GetObservedEventServiceDep,
) -> ObservedEventResponse:
    event = await service.execute(event_id)
    return observed_event_to_response(event)


@router.post(
    "/evidence",
    response_model=EvidenceItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_evidence_item(
    request: IngestEvidenceItemRequest,
    service: IngestEvidenceItemServiceDep,
) -> EvidenceItemResponse:
    command = evidence_item_request_to_command(request)
    item = await service.execute(command)
    return evidence_item_to_response(item)


@router.post(
    "/entities",
    response_model=SyntheticEntityResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_synthetic_entity(
    request: IngestSyntheticEntityRequest,
    service: IngestSyntheticEntityServiceDep,
) -> SyntheticEntityResponse:
    command = synthetic_entity_request_to_command(request)
    entity = await service.execute(command)
    return synthetic_entity_to_response(entity)
