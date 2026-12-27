"""Mappers between ingestion API v1 DTOs and domain records / commands."""

from typing import Any

from app.api.v1.mappers.common import provenance_request_to_domain, provenance_to_response
from app.api.v1.schemas.ingestion import (
    EvidenceItemResponse,
    IngestEvidenceItemRequest,
    IngestObservedEventRequest,
    IngestSyntheticEntityRequest,
    ObservedEventResponse,
    SyntheticEntityResponse,
)
from app.schemas.entities import SyntheticEntity
from app.schemas.evidence import EvidenceItem
from app.schemas.records import ObservedEvent
from app.services.commands import (
    IngestEvidenceItemCommand,
    IngestObservedEventCommand,
    IngestSyntheticEntityCommand,
)


def observed_event_request_to_domain(request: IngestObservedEventRequest) -> ObservedEvent:
    """Builds a domain ``ObservedEvent`` from a request DTO. Every domain
    validator (``SafeText``, UTC check, ``observed_at >= occurred_at``)
    runs here, since this constructs the real ``ObservedEvent`` model."""
    fields: dict[str, Any] = {
        "category": request.category,
        "occurred_at": request.occurred_at,
        "observed_at": request.observed_at,
        "entity_ids": list(request.entity_ids),
        "source_record_id": request.source_record_id,
        "summary": request.summary,
        "provenance": provenance_request_to_domain(request.provenance),
    }
    if request.event_id is not None:
        fields["event_id"] = request.event_id
    return ObservedEvent(**fields)


def observed_event_request_to_command(
    request: IngestObservedEventRequest,
) -> IngestObservedEventCommand:
    return IngestObservedEventCommand(event=observed_event_request_to_domain(request))


def evidence_item_request_to_domain(request: IngestEvidenceItemRequest) -> EvidenceItem:
    fields: dict[str, Any] = {
        "evidence_type": request.evidence_type,
        "reliability": request.reliability,
        "corroboration_status": request.corroboration_status,
        "observed_event_id": request.observed_event_id,
        "source_record_id": request.source_record_id,
        "content": request.content,
        "collected_at": request.collected_at,
        "provenance": provenance_request_to_domain(request.provenance),
    }
    if request.evidence_id is not None:
        fields["evidence_id"] = request.evidence_id
    return EvidenceItem(**fields)


def evidence_item_request_to_command(
    request: IngestEvidenceItemRequest,
) -> IngestEvidenceItemCommand:
    return IngestEvidenceItemCommand(item=evidence_item_request_to_domain(request))


def synthetic_entity_request_to_domain(request: IngestSyntheticEntityRequest) -> SyntheticEntity:
    fields: dict[str, Any] = {
        "entity_type": request.entity_type,
        "affiliation": request.affiliation,
        "display_name": request.display_name,
        "description": request.description,
        "attributes": dict(request.attributes),
        "provenance": provenance_request_to_domain(request.provenance),
    }
    if request.entity_id is not None:
        fields["entity_id"] = request.entity_id
    return SyntheticEntity(**fields)


def synthetic_entity_request_to_command(
    request: IngestSyntheticEntityRequest,
) -> IngestSyntheticEntityCommand:
    return IngestSyntheticEntityCommand(entity=synthetic_entity_request_to_domain(request))


def observed_event_to_response(event: ObservedEvent) -> ObservedEventResponse:
    return ObservedEventResponse(
        event_id=event.event_id,
        category=event.category,
        occurred_at=event.occurred_at,
        observed_at=event.observed_at,
        entity_ids=list(event.entity_ids),
        source_record_id=event.source_record_id,
        summary=event.summary,
        is_synthetic=event.is_synthetic,
        provenance=provenance_to_response(event.provenance),
    )


def evidence_item_to_response(item: EvidenceItem) -> EvidenceItemResponse:
    return EvidenceItemResponse(
        evidence_id=item.evidence_id,
        evidence_type=item.evidence_type,
        reliability=item.reliability,
        corroboration_status=item.corroboration_status,
        observed_event_id=item.observed_event_id,
        source_record_id=item.source_record_id,
        content=item.content,
        collected_at=item.collected_at,
        is_synthetic=item.is_synthetic,
        provenance=provenance_to_response(item.provenance),
    )


def synthetic_entity_to_response(entity: SyntheticEntity) -> SyntheticEntityResponse:
    return SyntheticEntityResponse(
        entity_id=entity.entity_id,
        entity_type=entity.entity_type,
        affiliation=entity.affiliation,
        display_name=entity.display_name,
        description=entity.description,
        attributes=dict(entity.attributes),
        is_synthetic=entity.is_synthetic,
        provenance=provenance_to_response(entity.provenance),
    )
