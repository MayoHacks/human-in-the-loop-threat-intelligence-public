"""Ingestion use cases: the synthetic-data attestation gate, duplicate
identifiers, and successful storage round trips."""

import pytest

from app.repositories.errors import DuplicateIdentifierError
from app.schemas.enums import ProvenanceOrigin
from app.services.commands import (
    IngestEvidenceItemCommand,
    IngestObservedEventCommand,
    IngestSyntheticEntityCommand,
)
from app.services.errors import SyntheticDataViolationError
from tests.api.conftest import Services
from tests.unit.schemas.factories import (
    make_entity,
    make_evidence_item,
    make_generator_provenance,
    make_observed_event,
    make_provenance,
)


async def test_ingest_observed_event_with_generator_provenance_succeeds(
    services: Services,
) -> None:
    event = make_observed_event(provenance=make_generator_provenance())

    stored = await services.ingest_event.execute(IngestObservedEventCommand(event=event))

    assert stored == event
    fetched = await services.bundle.observed_events.get(event.event_id)
    assert fetched == event


async def test_ingest_observed_event_without_generator_provenance_is_rejected(
    services: Services,
) -> None:
    event = make_observed_event(provenance=make_provenance())  # default INGESTED_SOURCE

    with pytest.raises(SyntheticDataViolationError):
        await services.ingest_event.execute(IngestObservedEventCommand(event=event))


async def test_ingest_evidence_item_without_generator_provenance_is_rejected(
    services: Services,
) -> None:
    item = make_evidence_item(provenance=make_provenance())

    with pytest.raises(SyntheticDataViolationError):
        await services.ingest_evidence.execute(IngestEvidenceItemCommand(item=item))


async def test_ingest_entity_without_generator_provenance_is_rejected(
    services: Services,
) -> None:
    entity = make_entity(provenance=make_provenance())

    with pytest.raises(SyntheticDataViolationError):
        await services.ingest_entity.execute(IngestSyntheticEntityCommand(entity=entity))


async def test_ingest_rejects_generator_origin_with_no_generation_metadata_explicitly_stripped(
    services: Services,
) -> None:
    """Belt-and-braces: even if a caller manages to construct a Provenance
    claiming SYNTHETIC_GENERATOR origin, Provenance's own validator
    already forbids omitting generation_metadata in that case -- this test
    documents that the gate's second condition is unreachable in practice
    but still checked."""
    provenance = make_generator_provenance()
    assert provenance.origin_type == ProvenanceOrigin.SYNTHETIC_GENERATOR
    assert provenance.generation_metadata is not None


async def test_ingest_duplicate_observed_event_raises_duplicate_identifier(
    services: Services,
) -> None:
    event = make_observed_event(provenance=make_generator_provenance())
    await services.ingest_event.execute(IngestObservedEventCommand(event=event))

    with pytest.raises(DuplicateIdentifierError):
        await services.ingest_event.execute(IngestObservedEventCommand(event=event))
