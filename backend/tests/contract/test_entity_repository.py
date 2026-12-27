from uuid import uuid4

import pytest

from app.adapters.memory import InMemoryRepositoryBundle
from app.repositories.errors import DuplicateIdentifierError, RecordNotFoundError
from tests.unit.schemas.factories import make_entity


async def test_add_then_get_round_trips(bundle: InMemoryRepositoryBundle) -> None:
    entity = make_entity()
    await bundle.entities.add(entity)

    fetched = await bundle.entities.get(entity.entity_id)

    assert fetched == entity


async def test_get_missing_raises_record_not_found(bundle: InMemoryRepositoryBundle) -> None:
    with pytest.raises(RecordNotFoundError):
        await bundle.entities.get(uuid4())


async def test_add_duplicate_raises_duplicate_identifier(
    bundle: InMemoryRepositoryBundle,
) -> None:
    entity = make_entity()
    await bundle.entities.add(entity)

    with pytest.raises(DuplicateIdentifierError):
        await bundle.entities.add(make_entity(entity_id=entity.entity_id))


async def test_list_by_ids_returns_entities_in_requested_order(
    bundle: InMemoryRepositoryBundle,
) -> None:
    first = make_entity()
    second = make_entity()
    await bundle.entities.add(first)
    await bundle.entities.add(second)

    fetched = await bundle.entities.list_by_ids([second.entity_id, first.entity_id])

    assert [entity.entity_id for entity in fetched] == [second.entity_id, first.entity_id]


async def test_list_by_ids_skips_missing_ids_without_raising(
    bundle: InMemoryRepositoryBundle,
) -> None:
    # An unresolvable entity reference is a documented information gap in an
    # otherwise valid assessment, not an error -- app.scoring.rules drops it
    # and _information_gaps reports it. Raising here would fail the whole
    # request and destroy that behaviour.
    entity = make_entity()
    await bundle.entities.add(entity)

    fetched = await bundle.entities.list_by_ids([entity.entity_id, uuid4()])

    assert [found.entity_id for found in fetched] == [entity.entity_id]


async def test_get_returns_a_copy_isolated_from_the_store(
    bundle: InMemoryRepositoryBundle,
) -> None:
    entity = make_entity(attributes={"role": "logistics"})
    await bundle.entities.add(entity)

    fetched = await bundle.entities.get(entity.entity_id)
    fetched.attributes["tampered"] = "yes"
    fetched.provenance.transformation_chain.append("tampered")

    refetched = await bundle.entities.get(entity.entity_id)
    assert refetched.attributes == entity.attributes
    assert refetched.provenance.transformation_chain == entity.provenance.transformation_chain
