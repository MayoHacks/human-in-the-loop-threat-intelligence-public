"""FastAPI application factory (Phase 3A/3B; ADR-0009; Phase 10 Task 10B,
ADR-0018).

Phase 3A is a local-development interface only: it is meant to be bound to
loopback and carries no authentication. ADR-0009's "Authentication" section
records the absence of authentication as an explicit, accepted residual
risk, bounded specifically by the Phase 3A API being local-development
only -- do not add an authentication bypass to this module without first
revisiting that ADR.

As of Phase 10 Task 10B, this module also installs a narrow,
non-wildcard, local-development-only CORS allow-list for the browser-based
operator dashboard (ADR-0018 D9): exactly ``http://127.0.0.1:5173`` and
``http://localhost:5173``, two explicitly named request headers (``Accept``,
``Content-Type``), and ``allow_credentials=False`` -- see the
``_DASHBOARD_*`` constants below, hard-coded rather than settings/env-driven
so a stray environment variable can never silently widen the policy. Task
10E.2 (dated ADR-0018 D9 amendment) widened the allowed methods from
``GET``-only to ``GET, POST`` -- exactly one verb, for the one
already-existing ``POST /api/v1/assessments/{assessment_id}/reviews``
route; see the comment directly above ``_DASHBOARD_ALLOWED_METHODS`` below
for the full scope of that widening. This is no longer "no CORS policy";
do not widen this allow-list (origins, methods, headers, or credentials)
further without first revisiting ADR-0018.

Phase 12 Task 12C (ADR-0019 D4, D6-D8) adds ``_CorrelationIdMiddleware``,
registered after ``CORSMiddleware`` below so it becomes the outer layer:
every response carries an ``X-Request-ID`` header (echoing a valid caller-
supplied value, or a freshly generated UUID4 otherwise), and
``app.observability.context.get_correlation_id()`` returns that same value
for the duration of the request. See that class's own docstring for the
empirically-verified Starlette behavior this design depends on. This adds
no field to any response body, no domain-model field, and no CORS
widening.

This factory builds an application in one of two repository backends:

- **In-memory** (the default): if ``repositories`` is passed explicitly, it
  is stored as-is; otherwise -- when neither ``repositories`` nor
  ``session_factory`` is given, and ``REPOSITORY_BACKEND`` is unset or
  ``"memory"`` -- a fresh, empty ``InMemoryRepositoryBundle`` is built and
  stored on ``app.state.repositories``. There is no seeding step: the
  returned app's repositories are exactly as populated (or as empty) as
  whatever bundle ends up stored there. Two apps built by two separate
  ``create_app()`` calls in this mode never share repository state, which
  is what makes per-test isolation possible.
- **PostgreSQL**: if ``session_factory`` is passed explicitly, or if it is
  omitted but ``app.config.get_repository_backend()`` returns
  ``"postgres"`` (in which case one is built from
  ``app.config.get_database_url()``), it is stored on
  ``app.state.db_session_factory`` instead, and no in-memory bundle is
  built at all. ``app.api.v1.deps.get_repository_bundle`` opens one
  ``PostgresUnitOfWork`` (one real transaction) per HTTP request from that
  session factory. Selecting this mode purely from the environment
  requires ``REPOSITORY_BACKEND=postgres`` to be set on purpose -- it is
  never inferred merely from ``DATABASE_URL`` being present -- and a
  missing/invalid ``DATABASE_URL`` in that case fails loudly here, at
  app-construction time, rather than on the first request.

A parallel, additive Phase 4A evaluation-repository wiring follows the same
backend split: in the in-memory branch, ``evaluation_repositories`` (or a
freshly built ``InMemoryEvaluationRepositoryBundle`` if omitted) is stored
on ``app.state.evaluation_repositories``. In the PostgreSQL branch, no
``app.state.evaluation_repositories`` is ever set -- instead,
``app.api.v1.deps.get_evaluation_repository_bundle`` reuses the exact same
``app.state.db_session_factory`` this factory already built, opening one
``EvaluationPostgresUnitOfWork`` per request from it. No second engine or
session factory is ever constructed for evaluation reads.

A second, additive Phase 4B training-repository wiring follows the exact
same pattern: in the in-memory branch, ``training_repositories`` (or a
freshly built ``InMemoryTrainingRepositoryBundle`` if omitted) is stored on
``app.state.training_repositories``. In the PostgreSQL branch,
``app.api.v1.deps.get_training_repository_bundle`` reuses the same
``app.state.db_session_factory``, opening one ``TrainingPostgresUnitOfWork``
per request. Every route that reads this bundle
(``app.api.v1.routes.training_runs``/``models``) is read-only -- no HTTP
route in this application ever starts a training run, evaluates a model, or
mutates its lifecycle; those stay CLI-only (``backend/scripts/``, ADR-0012
Section T). No route ever writes an artifact; the one route that reads one
(the bounded trusted-inference endpoint) does so only through
``app.state.artifact_store``.

A third, additive Phase 5A retrieval-repository wiring (ADR-0013, Task
5A-5) follows the exact same pattern: in the in-memory branch,
``retrieval_repositories`` (or a freshly built
``InMemoryRetrievalRepositoryBundle`` if omitted) is stored on
``app.state.retrieval_repositories``. In the PostgreSQL branch,
``app.api.v1.deps.get_retrieval_repository_bundle`` reuses the same
``app.state.db_session_factory``, opening one ``RetrievalPostgresUnitOfWork``
per request. Every route that reads this bundle
(``app.api.v1.routes.{evidence,evidence_bundles,explanations,review_packets,
retrieval_evaluation}``) is read-only -- no HTTP route in this application
ever triggers retrieval, builds an evidence bundle, generates an
explanation, builds a review packet, or runs a retrieval-evaluation
benchmark; those stay CLI-only (``backend/scripts/``, decision W.5).

A fourth, additive Phase 6 analyst-repository wiring (ADR-0014, Task 6E)
follows the exact same pattern: in the in-memory branch,
``analyst_repositories`` (or a freshly built ``InMemoryAnalystRepositoryBundle``
if omitted) is stored on ``app.state.analyst_repositories``. In the
PostgreSQL branch, ``app.api.v1.deps.get_analyst_repository_bundle`` reuses
the same ``app.state.db_session_factory``, opening one
``AnalystPostgresUnitOfWork`` per request. Every route that reads this
bundle (``app.api.v1.routes.analyst``) is read-only -- no HTTP route in this
application ever triggers analyst-narrative generation or mutates
``AnalystRepositoryBundle`` state; that stays CLI-only
(``backend/scripts/generate_analyst_narrative.py``, ADR-0014's API/CLI
boundary).

**Artifact store wiring is a third, independent axis** from repository
backend selection: ``app.state.artifact_store`` is always set (in both the
in-memory and PostgreSQL repository-backend branches) -- to the
caller-supplied ``artifact_store``, or else to a fresh
``FilesystemArtifactStore`` rooted at ``app.config.get_artifact_root()``.
It is never an ``InMemoryArtifactStore`` by default: that adapter is
wired in only when a caller (a test) explicitly passes one. There is no
module-global mutable artifact store anywhere -- each ``create_app()`` call
builds its own.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import Lifespan

from app.adapters.filesystem_artifact_store import build_filesystem_artifact_store
from app.adapters.memory import InMemoryRepositoryBundle, build_in_memory_repository_bundle
from app.adapters.memory_analyst import (
    InMemoryAnalystRepositoryBundle,
    build_in_memory_analyst_repository_bundle,
)
from app.adapters.memory_evaluation import (
    InMemoryEvaluationRepositoryBundle,
    build_in_memory_evaluation_repository_bundle,
)
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
    build_in_memory_retrieval_repository_bundle,
)
from app.adapters.memory_training import (
    InMemoryTrainingRepositoryBundle,
    build_in_memory_training_repository_bundle,
)
from app.api.cors_policy import (
    DASHBOARD_ALLOWED_HEADERS,
    DASHBOARD_ALLOWED_METHODS,
    DASHBOARD_ORIGINS,
)
from app.api.local_host import LocalHostMiddleware
from app.api.v1.errors import register_exception_handlers
from app.api.v1.router import router as v1_router
from app.api.v1.routes.health import router as health_router
from app.api.v1.routes.network_scan import default_peer_reader
from app.api.v1.routes.readiness import router as readiness_router
from app.clock import Clock, SystemClock
from app.config import get_artifact_root, get_database_url, get_repository_backend
from app.db.engine import build_async_engine, build_session_factory
from app.netobs.reader import current_mode
from app.netscan.guards import ScanToken
from app.netscan.wiring import build_scan_manager
from app.observability import configure_logging, get_logger, log_event
from app.observability.context import (
    _reset_correlation_id,
    _set_correlation_id,
    generate_correlation_id,
    is_valid_correlation_id,
)
from app.repositories.artifact_store import ArtifactStore
from app.scoring.interfaces import RiskModel
from app.scoring.rules import RuleBasedRiskModel

# ADR-0018 D9 (Phase 10 Task 10B), amended for Task 10E.1-10E.2 (dated note
# under D9 in docs/adr/0018-...md): the narrow, non-wildcard, local-
# development-only CORS allow-list for the browser-based operator
# dashboard. Fixed architectural constants, not settings/env-driven --
# origins, methods, and headers must never vary by environment or a stray
# environment variable could silently widen this policy (consistent with
# this project's explicit-only-selection convention; ``REPOSITORY_BACKEND``
# is never inferred either). Do not widen any of these four values without
# first revisiting ADR-0018.
_DASHBOARD_ORIGINS = list(DASHBOARD_ORIGINS)
# Tasks 10B-10D were 100% read-only. Task 10E.2 widens this by exactly one
# verb, ``POST``, intended for exactly one already-existing, already-
# unauthenticated route: ``POST /api/v1/assessments/{assessment_id}/reviews``
# (the HumanReview-completion endpoint). This widening is a CORS *method*
# allowance only -- it does not add a new route, does not change
# ``allow_credentials`` (still ``False`` below), does not add authentication,
# and does not by itself restrict which routes a browser may target with
# POST (CORS enforces origin/method/header shape, never a specific path) --
# concretely, this same widening also lets a preflight succeed for the two
# other pre-existing, already-unauthenticated review-lifecycle POST routes
# (``.../submit``, ``.../reviews/start``), even though Task 10E never
# intends to call either from the browser. The exact-one-route restriction
# is enforced by the frontend's own approved-mutation API-client/
# architecture-boundary design (Task 10E.3+), not by this backend CORS
# configuration. No other mutating verb
# (PUT/PATCH/DELETE) is added.
# Phase 18 (ADR-0018 amendment 2026-11-24, 18H) later added exactly one more route that uses
# POST: ``POST /api/v1/network/imports/{import_id}/reports`` (local reports). The CORS lists
# did not change for it; its mode, content-type, and size checks run in the route itself,
# before the body is read.
_DASHBOARD_ALLOWED_METHODS = list(DASHBOARD_ALLOWED_METHODS)
# ``Content-Type`` was already forward-provisioned here for this. Never ``*``.
# ADR-0018 amendment (Phase 19, 19D): one more header, the scan token (``X-Scan-Token``).
_DASHBOARD_ALLOWED_HEADERS = list(DASHBOARD_ALLOWED_HEADERS)

# Phase 12 Task 12C (ADR-0019 D6, D7): the one canonical inbound/outbound
# header name for request correlation. Additive only -- never added to
# ``_DASHBOARD_ALLOWED_HEADERS`` above (ADR-0019 D8: no CORS widening) and
# never exposed via CORS's ``expose_headers`` (not configured anywhere in
# this module), since a same-origin dashboard response header is visible to
# the browser by default without needing to be CORS-exposed, and this
# header carries no cross-origin-sensitive information regardless.
_CORRELATION_ID_HEADER = "X-Request-ID"


class _CorrelationIdMiddleware(BaseHTTPMiddleware):
    """Resolves one correlation id per HTTP request (Phase 12 Task 12C;
    ADR-0019 D4, D6, D7) and makes it available to
    ``app.observability.context.get_correlation_id()`` (and therefore to
    ``JsonFormatter``) for the duration of that request only.

    **Duplicate-header behavior, empirically verified against the
    installed Starlette version (1.3.1) before writing this class** (per
    this task's explicit instruction to verify rather than assume):
    ``starlette.datastructures.Headers`` stores headers as an ordered list
    of raw ``(name, value)`` pairs. Its ``Mapping``-derived ``.get()``
    (used by ``request.headers.get(...)``) returns only the *first*
    matching value and silently discards any duplicate -- it never raises
    and never signals that a second value existed. Only ``.getlist(...)``
    returns every value for a repeated header name. Confirmed directly: a
    request sent with two ``X-Request-ID`` headers has
    ``request.headers.get("x-request-id") == "first-value"`` while
    ``request.headers.getlist("x-request-id") == ["first-value",
    "second-value"]``. Consequently this class deliberately uses
    ``getlist(...)`` (never bare ``.get(...)``) so a duplicate header is
    actually detected and treated as invalid (ADR-0019 D6), rather than
    silently accepting whichever value ``.get()`` happened to return.

    **Middleware ordering, empirically verified against the installed
    Starlette version:** a throwaway two-probe ASGI app confirmed that
    Starlette's middleware stack follows documented last-added-is-outermost
    semantics -- the middleware added *after* ``CORSMiddleware`` via
    ``app.add_middleware(...)`` in ``create_app()`` below runs its
    pre-``call_next`` logic before ``CORSMiddleware`` sees the request, and
    its post-``call_next`` logic after ``CORSMiddleware`` has already
    finished with the response. Registering this class after
    ``CORSMiddleware`` therefore makes it the outer layer, so the
    correlation id is set before CORS (or any other inner middleware/route)
    runs, and the ``X-Request-ID`` response header is attached last -- it
    is never itself subject to CORS header-exposure rules on a same-origin
    response, and this ordering has no effect on the CORS policy itself
    (``_DASHBOARD_*`` above is completely unmodified by this class).

    Uses ``BaseHTTPMiddleware`` -- matching how ``CORSMiddleware`` is
    already installed in this exact file -- because the concurrency
    behavior it depends on (a ``ContextVar`` set in ``dispatch()`` staying
    correctly isolated per-request even when multiple requests are
    in-flight concurrently) was directly verified against the installed
    Starlette version via a throwaway two-concurrent-request diagnostic and
    found to work correctly; no evidence of the historical
    ``BaseHTTPMiddleware``/contextvars propagation issue was found in this
    version, so no fallback to a raw ASGI middleware was needed.
    """

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        candidate_values = request.headers.getlist(_CORRELATION_ID_HEADER)
        if len(candidate_values) == 1 and is_valid_correlation_id(candidate_values[0]):
            resolved_id = candidate_values[0]
        else:
            # Covers: header absent (empty list), present-but-invalid, and
            # duplicate (more than one value) -- every one of these cases
            # falls back to a freshly generated, safe server-side id rather
            # than trusting or echoing whatever was supplied (ADR-0019 D6).
            resolved_id = generate_correlation_id()

        token = _set_correlation_id(resolved_id)
        try:
            response = await call_next(request)
        finally:
            # Guaranteed to run even if call_next raises, so the context
            # value set above never leaks into whatever runs next on this
            # same asyncio task/context (e.g. a later request reusing a
            # pooled context, or a test's own subsequent assertions).
            _reset_correlation_id(token)
        response.headers[_CORRELATION_ID_HEADER] = resolved_id
        return response


def _build_lifespan(owned_engine: AsyncEngine | None) -> Lifespan[FastAPI]:
    """Builds a FastAPI ``lifespan`` that disposes ``owned_engine`` on
    shutdown, if one was passed.

    ``owned_engine`` is only ever the engine ``create_app`` itself
    constructed (the ``REPOSITORY_BACKEND=postgres`` env-driven branch) --
    never an engine backing a caller-supplied ``session_factory``, whose
    lifetime belongs to that caller, not to this app instance.

    Phase 12 Task 12B (ADR-0019): logs ``application.started`` at the top
    of the ``try:`` block (before ``yield``) and ``application.stopped`` in
    the ``finally:`` block, unconditionally and before
    ``owned_engine.dispose()`` runs. The ``application.stopped`` log call
    never wraps ``dispose()`` itself and never sees whatever exception
    ``dispose()`` might raise -- if it raises, ``application.stopped`` has
    already been logged and the exception then propagates completely
    unchanged from this function's pre-12B behavior.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            log_event(get_logger("api"), "application.started", component="api")
            yield
        finally:
            log_event(get_logger("api"), "application.stopped", component="api")
            # ADR-0032 D7: the shutdown hook stops a running Nmap and waits for the job to finish.
            scan_manager = getattr(getattr(app, "state", None), "scan_manager", None)
            if scan_manager is not None:
                await asyncio.to_thread(scan_manager.shutdown)
            if owned_engine is not None:
                await owned_engine.dispose()

    return lifespan


def create_app(
    *,
    repositories: InMemoryRepositoryBundle | None = None,
    evaluation_repositories: InMemoryEvaluationRepositoryBundle | None = None,
    training_repositories: InMemoryTrainingRepositoryBundle | None = None,
    retrieval_repositories: InMemoryRetrievalRepositoryBundle | None = None,
    analyst_repositories: InMemoryAnalystRepositoryBundle | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    artifact_store: ArtifactStore | None = None,
    clock: Clock | None = None,
    risk_model: RiskModel | None = None,
) -> FastAPI:
    """Builds one independent FastAPI application instance.

    See the module docstring for the full in-memory vs. PostgreSQL backend
    selection rules. At most one of ``app.state.repositories`` and
    ``app.state.db_session_factory`` is ever set by this function -- never
    both -- so ``app.api.v1.deps.get_repository_bundle`` can tell which
    backend is active from ``app.state`` alone.

    Backend selection happens before the ``FastAPI`` instance is
    constructed so the env-driven PostgreSQL branch's own engine (never one
    backing a caller-supplied ``session_factory``) can be wired into a
    shutdown ``lifespan`` hook that disposes it -- see ``_build_lifespan``.

    Phase 12 Task 12B (ADR-0019): calls ``configure_logging()`` once here --
    idempotent, so every ``create_app()`` call (including in tests) is safe.
    """
    configure_logging()
    # ADR-0018 amendment (18E) / ADR-0030 D8: an unknown or reserved discovery mode fails startup
    # here, never per request. The default (unset) is ``off``.
    current_mode()
    owned_engine: AsyncEngine | None = None
    resolved_repositories = repositories
    resolved_evaluation_repositories = evaluation_repositories
    resolved_training_repositories = training_repositories
    resolved_retrieval_repositories = retrieval_repositories
    resolved_analyst_repositories = analyst_repositories
    resolved_session_factory = session_factory

    if repositories is not None or session_factory is not None:
        pass
    elif get_repository_backend() == "postgres":
        owned_engine = build_async_engine(get_database_url())
        resolved_session_factory = build_session_factory(owned_engine)
    else:
        resolved_repositories = build_in_memory_repository_bundle()

    app = FastAPI(
        title="Human-in-the-Loop Threat Intelligence API",
        version="0.1.0",
        lifespan=_build_lifespan(owned_engine),
    )

    if resolved_repositories is not None:
        app.state.repositories = resolved_repositories
        app.state.evaluation_repositories = (
            resolved_evaluation_repositories
            if resolved_evaluation_repositories is not None
            else build_in_memory_evaluation_repository_bundle()
        )
        app.state.training_repositories = (
            resolved_training_repositories
            if resolved_training_repositories is not None
            else build_in_memory_training_repository_bundle()
        )
        app.state.retrieval_repositories = (
            resolved_retrieval_repositories
            if resolved_retrieval_repositories is not None
            else build_in_memory_retrieval_repository_bundle(reviews=resolved_repositories.reviews)
        )
        app.state.analyst_repositories = (
            resolved_analyst_repositories
            if resolved_analyst_repositories is not None
            else build_in_memory_analyst_repository_bundle()
        )
    else:
        app.state.db_session_factory = resolved_session_factory

    app.state.artifact_store = (
        artifact_store
        if artifact_store is not None
        else build_filesystem_artifact_store(get_artifact_root())
    )

    app.state.clock = clock if clock is not None else SystemClock()
    # ADR-0032 D3, D7, D9 (Phase 19, 19D): the scan job registry lives here, one per application,
    # never in a module global, and only when the mode is ``active`` at startup; the per-session
    # token is new for every application instance; the peer reader is a seam for tests.
    app.state.scan_manager = build_scan_manager(app.state.clock)
    app.state.scan_token = ScanToken()
    app.state.scan_peer_reader = default_peer_reader
    app.state.risk_model = risk_model if risk_model is not None else RuleBasedRiskModel()

    # ADR-0018 D9 (Phase 10 Task 10B): narrow, non-wildcard, local-
    # development-only CORS allow-list for the browser-based operator
    # dashboard. See the ``_DASHBOARD_*`` module-level constants above.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_DASHBOARD_ORIGINS,
        allow_methods=_DASHBOARD_ALLOWED_METHODS,
        allow_headers=_DASHBOARD_ALLOWED_HEADERS,
        allow_credentials=False,
    )
    # Outside CORS, so a request addressed to another host is refused before anything else
    # sees it: CORS does not stop a page whose own name was re-pointed at this machine.
    app.add_middleware(LocalHostMiddleware)
    # Phase 12 Task 12C (ADR-0019): registered *after* CORSMiddleware so it
    # becomes the outer layer per Starlette's last-added-is-outermost
    # semantics (empirically verified -- see _CorrelationIdMiddleware's own
    # docstring for the full finding). Never modifies CORS configuration.
    app.add_middleware(_CorrelationIdMiddleware)

    app.include_router(health_router)
    app.include_router(readiness_router)
    app.include_router(v1_router)

    register_exception_handlers(app)

    return app
