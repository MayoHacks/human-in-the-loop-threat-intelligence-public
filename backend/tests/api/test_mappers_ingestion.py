"""Round-trip tests for the ingestion mappers."""

from uuid import UUID, uuid4

from app.api.v1.mappers.ingestion import (
    evidence_item_request_to_command,
    evidence_item_request_to_domain,
    observed_event_request_to_command,
    observed_event_request_to_domain,
    observed_event_to_response,
    synthetic_entity_request_to_command,
    synthetic_entity_request_to_domain,
)
from app.api.v1.schemas.common import ProvenanceRequest
from app.api.v1.schemas.ingestion import (
    IngestEvidenceItemRequest,
    IngestObservedEventRequest,
    IngestSyntheticEntityRequest,
    ObservedEventResponse,
)
from app.schemas.enums import (
    AffiliationStance,
    CorroborationStatus,
    EntityType,
    EventCategory,
    EvidenceReliability,
    EvidenceType,
)
from app.schemas.records import ObservedEvent
from app.services.commands import (
    IngestEvidenceItemCommand,
    IngestObservedEventCommand,
    IngestSyntheticEntityCommand,
)
from tests.unit.schemas.factories import (
    SAMPLE_TIME,
    make_entity,
    make_evidence_item,
    make_observed_event,
)


def _provenance_request() -> ProvenanceRequest:
    return ProvenanceRequest(
        source_system="test-fixture",
        source_id="fixture-1",
        retrieved_or_ingested_at=SAMPLE_TIME,
    )


def test_observed_event_request_to_domain_produces_equal_valued_record() -> None:
    event_id = uuid4()
    request = IngestObservedEventRequest(
        event_id=event_id,
        category=EventCategory.FORCE_PROTECTION_ANOMALY,
        occurred_at=SAMPLE_TIME,
        observed_at=SAMPLE_TIME,
        summary="Fixture event summary.",
        provenance=_provenance_request(),
    )

    domain = observed_event_request_to_domain(request)

    expected = make_observed_event(
        event_id=event_id,
        category=EventCategory.FORCE_PROTECTION_ANOMALY,
        occurred_at=SAMPLE_TIME,
        observed_at=SAMPLE_TIME,
        summary="Fixture event summary.",
    )
    assert domain == expected


def test_observed_event_request_without_id_lets_domain_default_apply() -> None:
    request = IngestObservedEventRequest(
        category=EventCategory.FORCE_PROTECTION_ANOMALY,
        occurred_at=SAMPLE_TIME,
        observed_at=SAMPLE_TIME,
        summary="Fixture event summary.",
        provenance=_provenance_request(),
    )

    domain = observed_event_request_to_domain(request)

    assert isinstance(domain.event_id, UUID)


def test_observed_event_request_to_command_wraps_domain_event() -> None:
    request = IngestObservedEventRequest(
        category=EventCategory.FORCE_PROTECTION_ANOMALY,
        occurred_at=SAMPLE_TIME,
        observed_at=SAMPLE_TIME,
        summary="Fixture event summary.",
        provenance=_provenance_request(),
    )

    command = observed_event_request_to_command(request)

    assert isinstance(command, IngestObservedEventCommand)
    assert isinstance(command.event, ObservedEvent)


def test_evidence_item_request_to_domain_produces_equal_valued_record() -> None:
    evidence_id = uuid4()
    request = IngestEvidenceItemRequest(
        evidence_id=evidence_id,
        evidence_type=EvidenceType.DIRECT_OBSERVATION,
        reliability=EvidenceReliability.MEDIUM,
        corroboration_status=CorroborationStatus.UNCORROBORATED,
        content="Fixture evidence content.",
        collected_at=SAMPLE_TIME,
        provenance=_provenance_request(),
    )

    domain = evidence_item_request_to_domain(request)

    expected = make_evidence_item(evidence_id=evidence_id)
    assert domain == expected


def test_evidence_item_request_to_command_wraps_domain_item() -> None:
    request = IngestEvidenceItemRequest(
        evidence_type=EvidenceType.DIRECT_OBSERVATION,
        reliability=EvidenceReliability.MEDIUM,
        corroboration_status=CorroborationStatus.UNCORROBORATED,
        content="Fixture evidence content.",
        collected_at=SAMPLE_TIME,
        provenance=_provenance_request(),
    )

    command = evidence_item_request_to_command(request)

    assert isinstance(command, IngestEvidenceItemCommand)


def test_synthetic_entity_request_to_domain_produces_equal_valued_record() -> None:
    entity_id = uuid4()
    request = IngestSyntheticEntityRequest(
        entity_id=entity_id,
        entity_type=EntityType.ORGANIZATION,
        affiliation=AffiliationStance.NEUTRAL,
        display_name="Meridian Logistics Corp",
        provenance=_provenance_request(),
    )

    domain = synthetic_entity_request_to_domain(request)

    expected = make_entity(entity_id=entity_id)
    assert domain == expected


def test_synthetic_entity_request_to_command_wraps_domain_entity() -> None:
    request = IngestSyntheticEntityRequest(
        entity_type=EntityType.ORGANIZATION,
        affiliation=AffiliationStance.NEUTRAL,
        display_name="Meridian Logistics Corp",
        provenance=_provenance_request(),
    )

    command = synthetic_entity_request_to_command(request)

    assert isinstance(command, IngestSyntheticEntityCommand)


def test_observed_event_to_response_exposes_exactly_intended_fields() -> None:
    event = make_observed_event()

    response = observed_event_to_response(event)

    assert isinstance(response, ObservedEventResponse)
    assert set(type(response).model_fields) == {
        "event_id",
        "category",
        "occurred_at",
        "observed_at",
        "entity_ids",
        "source_record_id",
        "summary",
        "is_synthetic",
        "provenance",
    }
    assert response.event_id == event.event_id
    assert response.category == event.category
    assert response.summary == event.summary
    assert response.is_synthetic == event.is_synthetic
    assert not isinstance(response.provenance, type(event.provenance))
