"""Mapper from a stored ``AuditEvent`` to its response DTO."""

from app.api.v1.mappers.common import provenance_to_response
from app.api.v1.schemas.audit import AuditEventResponse
from app.schemas.audit import AuditEvent


def audit_event_to_response(event: AuditEvent) -> AuditEventResponse:
    provenance = provenance_to_response(event.provenance) if event.provenance is not None else None
    return AuditEventResponse(
        event_id=event.event_id,
        action=event.action,
        occurred_at=event.occurred_at,
        actor=event.actor,
        actor_type=event.actor_type,
        subject_type=event.subject_type,
        subject_id=event.subject_id,
        previous_state=event.previous_state,
        new_state=event.new_state,
        reason=event.reason,
        ruleset_version=event.ruleset_version,
        details=dict(event.details),
        is_synthetic=event.is_synthetic,
        provenance=provenance,
    )
