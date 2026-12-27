"""Round-trip tests for the audit-event mapper."""

from app.api.v1.mappers.audit import audit_event_to_response
from app.api.v1.schemas.audit import AuditEventResponse
from app.schemas.enums import AuditAction
from app.schemas.provenance import Provenance
from tests.unit.schemas.factories import make_audit_event, make_generator_provenance


def test_audit_event_to_response_exposes_exactly_intended_fields() -> None:
    event = make_audit_event(
        action=AuditAction.APPROVED,
        reason="Consistent with the available evidence.",
        ruleset_version="0.1.0",
        details={"key": "value"},
    )

    response = audit_event_to_response(event)

    assert isinstance(response, AuditEventResponse)
    assert set(type(response).model_fields) == {
        "event_id",
        "action",
        "occurred_at",
        "actor",
        "actor_type",
        "subject_type",
        "subject_id",
        "previous_state",
        "new_state",
        "reason",
        "ruleset_version",
        "details",
        "is_synthetic",
        "provenance",
    }
    assert response.event_id == event.event_id
    assert response.action == event.action
    assert response.occurred_at == event.occurred_at
    assert response.actor == event.actor
    assert response.actor_type == event.actor_type
    assert response.subject_type == event.subject_type
    assert response.subject_id == event.subject_id
    assert response.previous_state == event.previous_state
    assert response.new_state == event.new_state
    assert response.reason == event.reason
    assert response.ruleset_version == event.ruleset_version
    assert response.details == dict(event.details)
    assert response.is_synthetic == event.is_synthetic


def test_audit_event_to_response_with_no_provenance_maps_to_none() -> None:
    event = make_audit_event()
    assert event.provenance is None

    response = audit_event_to_response(event)

    assert response.provenance is None


def test_audit_event_to_response_maps_provenance_to_response_dto() -> None:
    provenance = make_generator_provenance()
    event = make_audit_event(provenance=provenance)

    response = audit_event_to_response(event)

    assert response.provenance is not None
    assert not isinstance(response.provenance, Provenance)
    assert response.provenance.source_system == provenance.source_system
    assert response.provenance.is_synthetic == provenance.is_synthetic
