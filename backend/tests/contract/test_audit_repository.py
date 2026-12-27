from datetime import timedelta
from uuid import uuid4

import pytest

from app.adapters.memory import InMemoryRepositoryBundle
from app.repositories.errors import DuplicateIdentifierError
from app.repositories.interfaces import AuditRepository
from tests.unit.schemas.factories import SAMPLE_TIME, make_audit_event


async def test_append_then_list_for_subject_round_trips(
    bundle: InMemoryRepositoryBundle,
) -> None:
    subject_id = uuid4()
    event = make_audit_event(subject_id=subject_id)
    await bundle.audit.append(event)

    fetched = await bundle.audit.list_for_subject(subject_id)

    assert fetched == [event]


async def test_list_for_subject_returns_empty_list_when_no_matches(
    bundle: InMemoryRepositoryBundle,
) -> None:
    assert await bundle.audit.list_for_subject(uuid4()) == []


async def test_append_duplicate_raises_duplicate_identifier(
    bundle: InMemoryRepositoryBundle,
) -> None:
    event = make_audit_event()
    await bundle.audit.append(event)

    with pytest.raises(DuplicateIdentifierError):
        await bundle.audit.append(make_audit_event(event_id=event.event_id))


async def test_list_all_and_list_for_subject_order_by_occurred_at_then_event_id(
    bundle: InMemoryRepositoryBundle,
) -> None:
    subject_id = uuid4()
    early = make_audit_event(subject_id=subject_id, occurred_at=SAMPLE_TIME)
    middle = make_audit_event(subject_id=subject_id, occurred_at=SAMPLE_TIME + timedelta(days=1))
    late = make_audit_event(subject_id=subject_id, occurred_at=SAMPLE_TIME + timedelta(days=2))

    # Insert deliberately out of order.
    await bundle.audit.append(late)
    await bundle.audit.append(early)
    await bundle.audit.append(middle)

    expected_ids = [early.event_id, middle.event_id, late.event_id]
    assert [e.event_id for e in await bundle.audit.list_for_subject(subject_id)] == expected_ids
    assert [e.event_id for e in await bundle.audit.list_all()] == expected_ids


async def test_appending_never_mutates_a_prior_event(bundle: InMemoryRepositoryBundle) -> None:
    """Append-only in practice: a second append leaves the first event's
    stored fields exactly as they were, rather than being overwritten."""
    subject_id = uuid4()
    first = make_audit_event(subject_id=subject_id, occurred_at=SAMPLE_TIME)
    await bundle.audit.append(first)

    second = make_audit_event(
        subject_id=subject_id, occurred_at=SAMPLE_TIME + timedelta(minutes=1)
    )
    await bundle.audit.append(second)

    fetched = await bundle.audit.list_for_subject(subject_id)
    assert fetched == [first, second]


def test_protocol_exposes_no_update_or_delete_method() -> None:
    """ADR-0004: the interface itself must never grow an update/delete/
    replace path -- corrections are made by appending, not mutating."""
    forbidden_names = {"update", "delete", "remove", "replace", "edit", "set"}
    exposed_names = {name for name in dir(AuditRepository) if not name.startswith("_")}
    assert exposed_names == {"append", "list_for_subject", "list_all"}
    assert not (exposed_names & forbidden_names)


async def test_list_for_subject_returns_a_list_isolated_from_the_store(
    bundle: InMemoryRepositoryBundle,
) -> None:
    subject_id = uuid4()
    event = make_audit_event(subject_id=subject_id, details={"key": "value"})
    await bundle.audit.append(event)

    fetched = await bundle.audit.list_for_subject(subject_id)
    fetched.append(make_audit_event(subject_id=subject_id))
    fetched[0].details["tampered"] = "yes"

    refetched = await bundle.audit.list_for_subject(subject_id)
    assert len(refetched) == 1
    assert refetched[0].details == event.details
