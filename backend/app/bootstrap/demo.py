"""Explicitly enabled, local-demonstration-only data bootstrap (Phase 3A).

This module exists so a developer can explore a running API without having
to hand-craft ingestion payloads. It is **disabled by default and never
runs during normal application startup** -- ``app.api.app.create_app()``
does not import or call anything here, and there is deliberately no seed
HTTP endpoint anywhere in Phase 3A (authentication and production-grade
environment controls are deferred, so an administrative endpoint would be
unauthenticated).

Everything seeded here comes from the Phase 1 deterministic generator
(``synthetic_data.generators.scenario_generator.generate_dataset``), so:

* every record is synthetic by construction rather than by assertion --
  the generator is the only producer, exactly as in Phase 2;
* every record already carries ``origin_type == SYNTHETIC_GENERATOR`` with
  a populated ``generation_metadata`` (generator name, version, seed,
  generation timestamp), so it satisfies the ingestion attestation gate in
  ``app.services.ingestion`` on its own terms;
* the same ``seed`` always produces the same data.

Only *source* data is seeded: entities, observed events, and evidence. No
``Assessment`` is created, because an assessment must be produced by
scoring through the normal API lifecycle, and no ``HumanReview`` is created,
because a review may only ever originate from a human acting through the
review workflow.

Phase 3B note: this seeds an in-process, in-memory repository bundle held by
one application instance. It deliberately does NOT reach into another
process's state. When Phase 3B introduces a database, the equivalent
capability becomes an explicit database-seeding command; the normal API
contract does not change either way.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime

from fastapi import FastAPI

from app.adapters.memory import build_in_memory_repository_bundle
from app.api.app import create_app
from app.clock import Clock
from app.repositories.bundle import RepositoryBundle
from app.services.commands import (
    IngestEvidenceItemCommand,
    IngestObservedEventCommand,
    IngestSyntheticEntityCommand,
)
from app.services.ingestion import (
    IngestEvidenceItem,
    IngestObservedEvent,
    IngestSyntheticEntity,
)
from synthetic_data.generators.scenario_generator import generate_dataset

DEFAULT_DEMO_SEED = 42
DEFAULT_DEMO_SCENARIO_COUNT = 3


@dataclass(frozen=True)
class DemoSeedSummary:
    """What a demo bootstrap run actually loaded.

    Records the generator identity, seed, and generation timestamp so a
    demonstration instance can always be traced back to the exact
    deterministic run that produced its contents.
    """

    generator_name: str
    generator_version: str
    seed: int
    generated_at: datetime
    scenario_count: int
    entity_count: int
    observed_event_count: int
    evidence_count: int


async def seed_demo_data(
    repositories: RepositoryBundle,
    *,
    seed: int = DEFAULT_DEMO_SEED,
    scenario_count: int = DEFAULT_DEMO_SCENARIO_COUNT,
) -> DemoSeedSummary:
    """Loads deterministic synthetic source data into ``repositories``.

    Routed through the same ingestion use cases the API uses, so the
    synthetic-data attestation gate applies to seeded records exactly as it
    does to records submitted over HTTP -- the bootstrap gets no privileged
    write path of its own.
    """
    scenarios = generate_dataset(seed=seed, count=scenario_count)

    ingest_entity = IngestSyntheticEntity(repositories.entities)
    ingest_event = IngestObservedEvent(repositories.observed_events)
    ingest_evidence = IngestEvidenceItem(repositories.evidence)

    seen_entity_ids: set[str] = set()
    entity_count = 0
    event_count = 0
    evidence_count = 0

    # Sequential on purpose: mirrors the service layer's own ordering
    # discipline so a Phase 3B transaction boundary can wrap this unchanged.
    for scenario in scenarios:
        for entity in scenario.entities:
            # Entities are shared across scenarios; skip repeats rather than
            # tripping the repository's duplicate-identifier guard.
            if str(entity.entity_id) in seen_entity_ids:
                continue
            seen_entity_ids.add(str(entity.entity_id))
            await ingest_entity.execute(IngestSyntheticEntityCommand(entity=entity))
            entity_count += 1

        for event in scenario.observed_events:
            await ingest_event.execute(IngestObservedEventCommand(event=event))
            event_count += 1

        for item in scenario.evidence_items:
            await ingest_evidence.execute(IngestEvidenceItemCommand(item=item))
            evidence_count += 1

    first = scenarios[0]
    metadata = first.observed_events[0].provenance.generation_metadata
    if metadata is None:  # pragma: no cover - generator always populates this
        raise ValueError(
            "Demo bootstrap expected generator provenance with generation_metadata; "
            "the synthetic generator did not supply it."
        )

    return DemoSeedSummary(
        generator_name=metadata.generator_name,
        generator_version=metadata.generator_version,
        seed=seed,
        generated_at=metadata.generated_at,
        scenario_count=len(scenarios),
        entity_count=entity_count,
        observed_event_count=event_count,
        evidence_count=evidence_count,
    )


async def create_demo_app(
    *,
    seed: int = DEFAULT_DEMO_SEED,
    scenario_count: int = DEFAULT_DEMO_SCENARIO_COUNT,
    clock: Clock | None = None,
) -> tuple[FastAPI, DemoSeedSummary]:
    """Builds a FastAPI app pre-loaded with deterministic demo source data.

    **Local demonstration only.** Calling this is the explicit opt-in --
    ``create_app()`` remains empty-by-default and is what any non-demo
    caller should use. Returns the summary alongside the app so the caller
    can display exactly which generator run populated it.

    Async because seeding goes through the async ingestion use cases. Sync
    callers (a script, ``uvicorn --factory``) should use
    ``demo_app_factory`` below rather than wrapping this themselves.
    """
    repositories = build_in_memory_repository_bundle()
    summary = await seed_demo_data(repositories, seed=seed, scenario_count=scenario_count)
    app = create_app(repositories=repositories, clock=clock)
    return app, summary


def demo_app_factory(
    *,
    seed: int = DEFAULT_DEMO_SEED,
    scenario_count: int = DEFAULT_DEMO_SCENARIO_COUNT,
) -> FastAPI:
    """Sync wrapper over ``create_demo_app`` for script / ``uvicorn --factory`` use.

    Safe to call whether or not an event loop is already running in the
    calling thread. ``uvicorn --factory`` calls its factory from inside its own
    running loop (``uvicorn.config.Config.load``), where ``asyncio.run`` would
    raise ``RuntimeError``; in that case the seeding runs on a short-lived
    worker thread with its own loop. Seeding touches only in-process,
    in-memory repositories, so no state is bound to the worker's loop. The seed
    summary is discarded here because ``uvicorn --factory`` can only consume a
    bare app; a script that wants the summary should await
    ``create_demo_app``.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        app, _summary = asyncio.run(create_demo_app(seed=seed, scenario_count=scenario_count))
        return app

    with ThreadPoolExecutor(max_workers=1) as executor:
        app, _summary = executor.submit(
            asyncio.run, create_demo_app(seed=seed, scenario_count=scenario_count)
        ).result()
    return app
