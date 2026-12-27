from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import AuditAction
from app.schemas.provenance import Provenance
from app.schemas.validators import SafeText, UtcDatetime


class AuditEvent(BaseModel):
    """An append-only record of a state-changing action taken against a
    domain entity. No update/delete path exists at the application layer:
    corrections are made by appending a new AuditEvent, never by mutating
    an existing one.

    ``actor_type`` and ``actor`` are deliberately separate: ``actor_type``
    names the kind of actor (e.g. "human_reviewer", "scoring_engine",
    "synthetic_data_generator") while ``actor`` is that actor's specific
    identifier (e.g. a reviewer id or engine name). ``previous_state`` and
    ``new_state`` are free-text, since the domain has no single enum that
    spans every stage of the assessment lifecycle."""

    model_config = ConfigDict(frozen=True)

    event_id: UUID = Field(default_factory=uuid4)
    action: AuditAction
    occurred_at: UtcDatetime
    actor: str
    actor_type: str
    subject_type: str
    subject_id: UUID
    previous_state: str | None = None
    new_state: str | None = None
    reason: SafeText | None = None
    ruleset_version: str | None = None
    details: dict[str, str] = Field(default_factory=dict)
    is_synthetic: Literal[True] = True
    provenance: Provenance | None = None
