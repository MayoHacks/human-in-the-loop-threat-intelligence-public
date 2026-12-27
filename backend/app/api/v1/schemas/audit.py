"""Audit-trail API v1 DTOs.

Read-only: there is no request DTO here because no Phase 3A endpoint
creates an ``AuditEvent`` directly -- every audit append is a side effect of
an ingestion, assessment-creation, or review use case in ``app.services``
(see that package's docstring), never a caller-initiated write of its own.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.api.v1.schemas.common import ProvenanceResponse
from app.schemas.enums import AuditAction


class AuditEventResponse(BaseModel):
    """Response-side mirror of a stored ``AuditEvent``."""

    model_config = ConfigDict(frozen=True)

    event_id: UUID
    action: AuditAction
    occurred_at: datetime
    actor: str
    actor_type: str
    subject_type: str
    subject_id: UUID
    previous_state: str | None
    new_state: str | None
    reason: str | None
    ruleset_version: str | None
    details: dict[str, str]
    is_synthetic: bool
    provenance: ProvenanceResponse | None
