"""Shared fixtures for the application-service test suite (Phase 3A).

Every test gets a freshly constructed ``InMemoryRepositoryBundle``, a fresh
``FixedClock``, and a fresh set of service instances built on top of them --
nothing here is a module-level singleton, so no two tests (and no two
service instances within one test) can observe each other's writes or
share mutable clock state.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.adapters.memory import InMemoryRepositoryBundle, build_in_memory_repository_bundle
from app.api.app import create_app
from app.clock import FixedClock
from app.schemas.scenario import Scenario
from app.scoring.rules import RuleBasedRiskModel
from app.services.assessments import CreateAssessmentFromEvent, GetAssessment, ListAssessments
from app.services.audit import GetAssessmentAuditHistory
from app.services.commands import (
    IngestEvidenceItemCommand,
    IngestObservedEventCommand,
    IngestSyntheticEntityCommand,
)
from app.services.ingestion import IngestEvidenceItem, IngestObservedEvent, IngestSyntheticEntity
from app.services.reviews import (
    CompleteAssessmentReview,
    ListAssessmentReviews,
    StartAssessmentReview,
    SubmitAssessmentForReview,
)

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass
class Services:
    """One instance of every application service, wired to a single
    ``InMemoryRepositoryBundle`` and a single ``FixedClock``. A plain
    dataclass, not frozen -- tests never reassign its fields, they only
    call through to the services it holds."""

    bundle: InMemoryRepositoryBundle
    clock: FixedClock

    ingest_event: IngestObservedEvent
    ingest_evidence: IngestEvidenceItem
    ingest_entity: IngestSyntheticEntity

    create_assessment: CreateAssessmentFromEvent
    get_assessment: GetAssessment
    list_assessments: ListAssessments

    submit_for_review: SubmitAssessmentForReview
    start_review: StartAssessmentReview
    complete_review: CompleteAssessmentReview
    list_reviews: ListAssessmentReviews

    get_audit_history: GetAssessmentAuditHistory


@pytest.fixture
def bundle() -> InMemoryRepositoryBundle:
    """A freshly constructed, isolated in-memory repository bundle."""
    return build_in_memory_repository_bundle()


@pytest.fixture
def clock() -> FixedClock:
    """A deterministic clock starting at a fixed instant. Tests that need a
    later timestamp call ``clock.advance(...)`` explicitly."""
    return FixedClock(start=START_TIME)


def _build_services(bundle: InMemoryRepositoryBundle, clock: FixedClock) -> Services:
    """Wires one full set of application services to one ``bundle``/``clock``
    pair. Called by both the single-instance ``services`` fixture and the
    ``services_factory`` fixture, so both build services the same way."""
    risk_model = RuleBasedRiskModel()
    return Services(
        bundle=bundle,
        clock=clock,
        ingest_event=IngestObservedEvent(bundle.observed_events),
        ingest_evidence=IngestEvidenceItem(bundle.evidence),
        ingest_entity=IngestSyntheticEntity(bundle.entities),
        create_assessment=CreateAssessmentFromEvent(
            bundle.observed_events,
            bundle.evidence,
            bundle.entities,
            bundle.assessments,
            bundle.audit,
            risk_model,
            clock,
        ),
        get_assessment=GetAssessment(bundle.assessments),
        list_assessments=ListAssessments(bundle.assessments),
        submit_for_review=SubmitAssessmentForReview(bundle.assessments, bundle.audit, clock),
        start_review=StartAssessmentReview(bundle.assessments, bundle.audit, clock),
        complete_review=CompleteAssessmentReview(
            bundle.assessments, bundle.reviews, bundle.audit, clock
        ),
        list_reviews=ListAssessmentReviews(bundle.reviews),
        get_audit_history=GetAssessmentAuditHistory(bundle.audit),
    )


@pytest.fixture
def services(bundle: InMemoryRepositoryBundle, clock: FixedClock) -> Services:
    """A full set of application services wired to one ``bundle``/``clock``
    pair, isolated from every other test's fixture instance."""
    return _build_services(bundle, clock)


@pytest.fixture
def services_factory() -> Callable[[], Services]:
    """Returns a callable that builds a brand-new ``Services`` instance
    (fresh bundle, fresh clock starting at ``START_TIME``) on every call --
    for tests that need two or more independent instances in the same test,
    e.g. to prove a property holds across separate repository storage
    rather than merely within one shared bundle."""

    def _factory() -> Services:
        return _build_services(build_in_memory_repository_bundle(), FixedClock(start=START_TIME))

    return _factory


async def _ingest_scenario(services: Services, scenario: Scenario) -> None:
    """Ingests every entity, evidence item, and observed event of a
    generator ``Scenario`` through the ingestion services. All three carry
    ``SYNTHETIC_GENERATOR`` provenance with populated ``generation_metadata``
    (see ``synthetic_data.generators.scenario_generator._make_provenance``),
    so they pass the ingestion gate unchanged."""
    for entity in scenario.entities:
        await services.ingest_entity.execute(IngestSyntheticEntityCommand(entity=entity))
    for item in scenario.evidence_items:
        await services.ingest_evidence.execute(IngestEvidenceItemCommand(item=item))
    for event in scenario.observed_events:
        await services.ingest_event.execute(IngestObservedEventCommand(event=event))


@pytest.fixture
def ingest_scenario() -> Callable[[Services, Scenario], Awaitable[None]]:
    """Returns the ``_ingest_scenario`` helper, exposed as a fixture so
    tests can request it alongside ``services`` without importing it
    directly."""
    return _ingest_scenario


# --- HTTP-level fixtures ---------------------------------------------------
#
# These build a real ``FastAPI`` app via ``app.api.app.create_app`` and talk
# to it in-process over ``httpx.ASGITransport`` -- no bound port, no
# ``uvicorn`` process. Each fixture call constructs its own fresh app (and
# therefore a fresh ``InMemoryRepositoryBundle``) and its own fresh
# ``FixedClock`` starting at ``START_TIME``, mirroring the isolation the
# service-level ``services``/``services_factory`` fixtures above provide.


def _build_api_app(clock: FixedClock | None = None) -> tuple[FastAPI, FixedClock]:
    app_clock = clock if clock is not None else FixedClock(start=START_TIME)
    app = create_app(
        repositories=build_in_memory_repository_bundle(),
        clock=app_clock,
        risk_model=RuleBasedRiskModel(),
    )
    return app, app_clock


@pytest.fixture
def api_clock() -> FixedClock:
    """A deterministic clock, isolated from any other fixture's clock, for
    tests that need to advance time between HTTP calls."""
    return FixedClock(start=START_TIME)


@pytest.fixture
def api_app(api_clock: FixedClock) -> FastAPI:
    """A freshly constructed ``FastAPI`` app wired to its own isolated
    ``InMemoryRepositoryBundle`` and to ``api_clock``."""
    app, _ = _build_api_app(api_clock)
    return app


@pytest.fixture
async def api_client(api_app: FastAPI) -> AsyncIterator[AsyncClient]:
    """An ``httpx.AsyncClient`` bound to ``api_app`` in-process via
    ``ASGITransport`` -- no port is ever bound.

    ``raise_app_exceptions=False`` mirrors real HTTP behaviour: Starlette's
    ``ServerErrorMiddleware`` sends the mapped error response and only
    *then* re-raises the original exception (so a real ASGI server can log
    it) -- by default ``ASGITransport`` propagates that re-raised exception
    to the caller instead of returning the response that was already sent
    over the wire. A real client (or ``TestClient``) never sees that
    exception, only the response, so tests must not either."""
    transport = ASGITransport(app=api_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


@pytest.fixture
def api_app_factory() -> Callable[[], tuple[FastAPI, FixedClock]]:
    """Returns a callable that builds a brand-new, independent
    ``(app, clock)`` pair on every call -- each with its own fresh
    ``InMemoryRepositoryBundle`` and its own ``FixedClock`` starting at
    ``START_TIME`` -- for tests that need two or more isolated apps/clients
    in the same test, e.g. to prove that two clients never share repository
    state. A test wraps the returned app in its own ``AsyncClient``:
    ``app, clock = api_app_factory(); async with AsyncClient(
    transport=ASGITransport(app=app, raise_app_exceptions=False),
    base_url="http://testserver") as client: ...`` -- see ``api_client``'s
    docstring above for why ``raise_app_exceptions=False`` is required."""
    return _build_api_app
