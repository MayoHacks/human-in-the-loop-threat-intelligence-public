"""Isolation guarantees at the bundle level, distinct from the
per-repository returned-object isolation tests: a bundle must never share
storage with another bundle, and every ``bundle`` fixture instance must
start empty regardless of what earlier tests wrote."""

from collections.abc import Callable

import pytest

from app.adapters.memory import InMemoryRepositoryBundle
from app.repositories.errors import RecordNotFoundError
from tests.unit.schemas.factories import make_audit_event, make_observed_event


async def test_fresh_bundles_do_not_share_observed_event_storage(
    bundle_factory: Callable[[], InMemoryRepositoryBundle],
) -> None:
    first = bundle_factory()
    second = bundle_factory()

    event = make_observed_event()
    await first.observed_events.add(event)

    with pytest.raises(RecordNotFoundError):
        await second.observed_events.get(event.event_id)

    # The write did land -- isolation is bundle-to-bundle, not a shared
    # store that silently drops writes.
    assert (await first.observed_events.get(event.event_id)) == event


async def test_fresh_bundles_do_not_share_audit_storage(
    bundle_factory: Callable[[], InMemoryRepositoryBundle],
) -> None:
    first = bundle_factory()
    second = bundle_factory()

    await first.audit.append(make_audit_event())

    assert await first.audit.list_all() != []
    assert await second.audit.list_all() == []


async def test_bundle_fixture_starts_empty_for_every_test(
    bundle: InMemoryRepositoryBundle,
) -> None:
    """Sanity check on the ``bundle`` fixture itself: no test should ever
    see data left over from another test's writes."""
    assert await bundle.audit.list_all() == []
    assert await bundle.assessments.list() == []
