from uuid import uuid4

import pytest

from app.adapters.memory import InMemoryRepositoryBundle
from app.repositories.errors import DuplicateIdentifierError, RecordNotFoundError
from tests.unit.schemas.factories import make_observed_event


async def test_add_then_get_round_trips(bundle: InMemoryRepositoryBundle) -> None:
    event = make_observed_event()
    await bundle.observed_events.add(event)

    fetched = await bundle.observed_events.get(event.event_id)

    assert fetched == event


async def test_get_missing_raises_record_not_found(bundle: InMemoryRepositoryBundle) -> None:
    with pytest.raises(RecordNotFoundError):
        await bundle.observed_events.get(uuid4())


async def test_add_duplicate_raises_duplicate_identifier(
    bundle: InMemoryRepositoryBundle,
) -> None:
    event = make_observed_event()
    await bundle.observed_events.add(event)

    with pytest.raises(DuplicateIdentifierError):
        await bundle.observed_events.add(make_observed_event(event_id=event.event_id))


async def test_get_returns_a_copy_isolated_from_the_store(
    bundle: InMemoryRepositoryBundle,
) -> None:
    event = make_observed_event(entity_ids=[uuid4()])
    await bundle.observed_events.add(event)

    fetched = await bundle.observed_events.get(event.event_id)
    fetched.entity_ids.append(uuid4())
    fetched.provenance.transformation_chain.append("tampered")

    refetched = await bundle.observed_events.get(event.event_id)
    assert refetched.entity_ids == event.entity_ids
    assert refetched.provenance.transformation_chain == event.provenance.transformation_chain
