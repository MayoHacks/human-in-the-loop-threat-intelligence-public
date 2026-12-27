from typing import Literal, Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import EventCategory, SourceFormat
from app.schemas.provenance import Provenance
from app.schemas.validators import SafeText, UtcDatetime


class SourceRecord(BaseModel):
    """A raw, pre-validation record as it would arrive from an ingestion
    source. Phase 1's generator is the only producer of these; a future
    ingestion module (Phase 2+) will validate and normalize them into
    ObservedEvent records."""

    model_config = ConfigDict(frozen=True)

    record_id: UUID = Field(default_factory=uuid4)
    source_format: SourceFormat
    collected_at: UtcDatetime
    raw_content: SafeText
    entity_ids: list[UUID] = Field(default_factory=list)
    is_synthetic: Literal[True] = True
    provenance: Provenance


class ObservedEvent(BaseModel):
    """A validated, normalized event derived from a SourceRecord."""

    model_config = ConfigDict(frozen=True)

    event_id: UUID = Field(default_factory=uuid4)
    category: EventCategory
    occurred_at: UtcDatetime
    observed_at: UtcDatetime
    entity_ids: list[UUID] = Field(default_factory=list)
    source_record_id: UUID | None = None
    summary: SafeText
    is_synthetic: Literal[True] = True
    provenance: Provenance

    @model_validator(mode="after")
    def _check_observed_not_before_occurred(self) -> Self:
        if self.observed_at < self.occurred_at:
            raise ValueError("observed_at must not be before occurred_at")
        return self
