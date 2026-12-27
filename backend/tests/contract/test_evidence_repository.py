from datetime import timedelta
from uuid import uuid4

import pytest

from app.adapters.memory import InMemoryRepositoryBundle
from app.repositories.errors import DuplicateIdentifierError
from tests.unit.schemas.factories import SAMPLE_TIME, make_evidence_item


async def test_add_then_list_for_event_round_trips(bundle: InMemoryRepositoryBundle) -> None:
    event_id = uuid4()
    item = make_evidence_item(observed_event_id=event_id)
    await bundle.evidence.add(item)

    fetched = await bundle.evidence.list_for_event(event_id)

    assert fetched == [item]


async def test_list_for_event_returns_empty_list_when_no_matches(
    bundle: InMemoryRepositoryBundle,
) -> None:
    assert await bundle.evidence.list_for_event(uuid4()) == []


async def test_add_duplicate_raises_duplicate_identifier(
    bundle: InMemoryRepositoryBundle,
) -> None:
    item = make_evidence_item()
    await bundle.evidence.add(item)

    with pytest.raises(DuplicateIdentifierError):
        await bundle.evidence.add(make_evidence_item(evidence_id=item.evidence_id))


async def test_list_for_event_orders_by_collected_at_then_evidence_id(
    bundle: InMemoryRepositoryBundle,
) -> None:
    event_id = uuid4()
    early = make_evidence_item(observed_event_id=event_id, collected_at=SAMPLE_TIME)
    middle = make_evidence_item(
        observed_event_id=event_id, collected_at=SAMPLE_TIME + timedelta(days=1)
    )
    late = make_evidence_item(
        observed_event_id=event_id, collected_at=SAMPLE_TIME + timedelta(days=2)
    )

    # Insert deliberately out of order.
    await bundle.evidence.add(late)
    await bundle.evidence.add(early)
    await bundle.evidence.add(middle)

    fetched = await bundle.evidence.list_for_event(event_id)

    assert [item.evidence_id for item in fetched] == [
        early.evidence_id,
        middle.evidence_id,
        late.evidence_id,
    ]


async def test_list_for_event_returns_copies_isolated_from_the_store(
    bundle: InMemoryRepositoryBundle,
) -> None:
    event_id = uuid4()
    item = make_evidence_item(observed_event_id=event_id)
    await bundle.evidence.add(item)

    fetched = await bundle.evidence.list_for_event(event_id)
    fetched.append(make_evidence_item(observed_event_id=event_id))
    fetched[0].provenance.transformation_chain.append("tampered")

    refetched = await bundle.evidence.list_for_event(event_id)
    assert len(refetched) == 1
    assert refetched[0].provenance.transformation_chain == item.provenance.transformation_chain
