from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import CorroborationStatus, EvidenceReliability, EvidenceType
from app.schemas.provenance import Provenance
from app.schemas.validators import SafeText, UtcDatetime


class EvidenceItem(BaseModel):
    """A discrete piece of supporting or contradicting evidence for an
    observed event. Kept separate from Assessment, which only ever
    references evidence by id -- never embeds it -- so conclusions and
    evidence stay independently queryable and auditable."""

    model_config = ConfigDict(frozen=True)

    evidence_id: UUID = Field(default_factory=uuid4)
    evidence_type: EvidenceType
    reliability: EvidenceReliability
    corroboration_status: CorroborationStatus
    observed_event_id: UUID | None = None
    source_record_id: UUID | None = None
    content: SafeText
    collected_at: UtcDatetime
    is_synthetic: Literal[True] = True
    provenance: Provenance
