"""Demo-bootstrap behaviour, and the empty-by-default guarantee it must not weaken.

The most important assertions here are the negative ones: a normally
constructed app must contain nothing, and importing the bootstrap module
must not change that. The bootstrap is only ever active when a caller
explicitly asks for it.
"""

import asyncio

import uvicorn
from httpx import ASGITransport, AsyncClient

from app.adapters.memory import build_in_memory_repository_bundle
from app.api.app import create_app
from app.bootstrap.demo import (
    DemoSeedSummary,
    create_demo_app,
    demo_app_factory,
    seed_demo_data,
)
from synthetic_data.generators.scenario_generator import generate_dataset


async def test_default_app_is_empty_and_bootstrap_import_does_not_seed_it() -> None:
    """Importing ``app.bootstrap.demo`` must have no effect on a normal app."""
    app = create_app()
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        listed = await client.get("/api/v1/assessments")

    assert listed.status_code == 200
    assert listed.json() == []


async def test_seed_demo_data_loads_deterministic_source_data() -> None:
    repositories = build_in_memory_repository_bundle()

    summary = await seed_demo_data(repositories, seed=42, scenario_count=2)

    assert isinstance(summary, DemoSeedSummary)
    assert summary.seed == 42
    assert summary.scenario_count == 2
    assert summary.entity_count > 0
    assert summary.observed_event_count > 0
    assert summary.evidence_count > 0
    # Generator identity is recorded so a demo instance is traceable to the
    # exact deterministic run that populated it.
    assert summary.generator_name
    assert summary.generator_version
    assert summary.generated_at.utcoffset() is not None


async def test_seed_demo_data_is_deterministic_for_a_given_seed() -> None:
    first_bundle = build_in_memory_repository_bundle()
    second_bundle = build_in_memory_repository_bundle()

    first = await seed_demo_data(first_bundle, seed=7, scenario_count=2)
    second = await seed_demo_data(second_bundle, seed=7, scenario_count=2)

    # Same seed, same generator identity and same record counts.
    assert first == second

    # And the same actual records: every event id from the first run resolves
    # in the second run's independent bundle.
    for event in generate_dataset(seed=7, count=2)[0].observed_events:
        assert (await second_bundle.observed_events.get(event.event_id)).event_id == event.event_id


async def test_seeded_records_carry_synthetic_generator_provenance() -> None:
    """Seeded data passes the same attestation gate as HTTP-ingested data.

    ``seed_demo_data`` routes through the ingestion use cases, which reject
    anything without ``origin_type == SYNTHETIC_GENERATOR`` and populated
    ``generation_metadata`` -- so completing without raising is itself the
    assertion that every seeded record is generator-attributed.
    """
    repositories = build_in_memory_repository_bundle()

    summary = await seed_demo_data(repositories, seed=11, scenario_count=1)

    assert summary.observed_event_count > 0


async def test_create_demo_app_is_populated_while_create_app_is_not() -> None:
    demo_app, summary = await create_demo_app(seed=42, scenario_count=2)

    demo_transport = ASGITransport(app=demo_app, raise_app_exceptions=False)
    async with AsyncClient(transport=demo_transport, base_url="http://testserver") as client:
        # Source data is seeded, but no Assessment is: an assessment must be
        # produced by scoring through the normal API lifecycle.
        assessments = await client.get("/api/v1/assessments")
        assert assessments.status_code == 200
        assert assessments.json() == []

    assert summary.observed_event_count > 0

    plain_app = create_app()
    plain_transport = ASGITransport(app=plain_app, raise_app_exceptions=False)
    async with AsyncClient(transport=plain_transport, base_url="http://testserver") as client:
        listed = await client.get("/api/v1/assessments")
        assert listed.json() == []


async def test_demo_app_source_data_is_usable_end_to_end() -> None:
    """A seeded event can be scored through the ordinary API path."""
    demo_app, _ = await create_demo_app(seed=42, scenario_count=1)
    transport = ASGITransport(app=demo_app, raise_app_exceptions=False)

    # The bootstrap is deterministic, so regenerating with the same seed
    # yields the very event ids the demo app was seeded with.
    event_id = generate_dataset(seed=42, count=1)[0].observed_events[0].event_id

    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        created = await client.post("/api/v1/assessments", json={"source_event_id": str(event_id)})

    assert created.status_code == 201
    assert created.json()["review_status"] == "pending"
    assert created.json()["human_approved"] is False


# --- demo_app_factory: the sync entry point for ``uvicorn --factory`` ---------
# Uvicorn calls its factory from inside its own running event loop, where a bare
# ``asyncio.run`` raises ``RuntimeError``. These tests pin that the factory works
# both with and without a running loop, and through uvicorn's real call path.


async def _event_id_is_scorable(app: object, seed: int) -> bool:
    event_id = generate_dataset(seed=seed, count=1)[0].observed_events[0].event_id
    transport = ASGITransport(app=app, raise_app_exceptions=False)  # type: ignore[arg-type]
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        created = await client.post("/api/v1/assessments", json={"source_event_id": str(event_id)})
    return created.status_code == 201


def test_demo_app_factory_works_without_a_running_loop() -> None:
    app = demo_app_factory(seed=42, scenario_count=1)

    assert asyncio.run(_event_id_is_scorable(app, seed=42))


async def test_demo_app_factory_works_inside_a_running_loop() -> None:
    # The pytest-asyncio loop is running here, as uvicorn's is when it loads a factory.
    app = demo_app_factory(seed=42, scenario_count=1)

    assert await _event_id_is_scorable(app, seed=42)


async def test_uvicorn_factory_loading_calls_the_demo_factory_inside_its_loop() -> None:
    config = uvicorn.Config("app.bootstrap.demo:demo_app_factory", factory=True)

    config.load()  # what ``uvicorn --factory`` does, from within the running loop

    assert config.loaded_app is not None
