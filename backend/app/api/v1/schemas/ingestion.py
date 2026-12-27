"""Ingestion-related API v1 DTOs.

Each request DTO mirrors the fields needed to construct one already-valid
domain record (``ObservedEvent``/``EvidenceItem``/``SyntheticEntity``) --
the matching mapper in ``app.api.v1.mappers.ingestion`` performs the actual
construction, so every domain validator (``SafeText``, UTC checks,
cross-field rules) still runs. The identifier field on each request
(``event_id``/``evidence_id``/``entity_id``) is optional, mirroring the
domain model's own ``default_factory=uuid4``: when omitted, the mapper
lets the domain default apply rather than inventing one itself.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.schemas.common import ProvenanceRequest, ProvenanceResponse
from app.schemas.enums import (
    AffiliationStance,
    CorroborationStatus,
    EntityType,
    EventCategory,
    EvidenceReliability,
    EvidenceType,
)


class IngestObservedEventRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    event_id: UUID | None = None
    category: EventCategory
    occurred_at: datetime
    observed_at: datetime
    entity_ids: list[UUID] = Field(default_factory=list)
    source_record_id: UUID | None = None
    summary: str
    provenance: ProvenanceRequest


class IngestEvidenceItemRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    evidence_id: UUID | None = None
    evidence_type: EvidenceType
    reliability: EvidenceReliability
    corroboration_status: CorroborationStatus
    observed_event_id: UUID | None = None
    source_record_id: UUID | None = None
    content: str
    collected_at: datetime
    provenance: ProvenanceRequest


class IngestSyntheticEntityRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    entity_id: UUID | None = None
    entity_type: EntityType
    affiliation: AffiliationStance
    display_name: str
    description: str | None = None
    attributes: dict[str, str] = Field(default_factory=dict)
    provenance: ProvenanceRequest


class ObservedEventResponse(BaseModel):
    """Response-side mirror of a stored ``ObservedEvent``. ``is_synthetic``
    is exposed as a safety-relevant signal, not an internal detail."""

    model_config = ConfigDict(frozen=True)

    event_id: UUID
    category: EventCategory
    occurred_at: datetime
    observed_at: datetime
    entity_ids: list[UUID]
    source_record_id: UUID | None
    summary: str
    is_synthetic: bool
    provenance: ProvenanceResponse


class EvidenceItemResponse(BaseModel):
    """Response-side mirror of a stored ``EvidenceItem``. ``is_synthetic``
    is exposed as a safety-relevant signal, not an internal detail."""

    model_config = ConfigDict(frozen=True)

    evidence_id: UUID
    evidence_type: EvidenceType
    reliability: EvidenceReliability
    corroboration_status: CorroborationStatus
    observed_event_id: UUID | None
    source_record_id: UUID | None
    content: str
    collected_at: datetime
    is_synthetic: bool
    provenance: ProvenanceResponse


class SyntheticEntityResponse(BaseModel):
    """Response-side mirror of a stored ``SyntheticEntity``. ``is_synthetic``
    is exposed as a safety-relevant signal, not an internal detail."""

    model_config = ConfigDict(frozen=True)

    entity_id: UUID
    entity_type: EntityType
    affiliation: AffiliationStance
    display_name: str
    description: str | None
    attributes: dict[str, str]
    is_synthetic: bool
    provenance: ProvenanceResponse
