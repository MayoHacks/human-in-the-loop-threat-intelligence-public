"""Readiness route (Phase 12 Task 12D; ADR-0019 D10-D13).

Deliberately top-level (``/ready``, not ``/api/v1/ready``) and outside API
versioning -- wired directly onto the app by ``app.api.app.create_app``,
mirroring ``app.api.v1.routes.health``'s own precedent, not through
``app.api.v1.router``.

``GET /health`` (``app.api.v1.routes.health``) reports only process
liveness -- it never depends on any request-scoped state. This route is
different and complementary: it reports whether the application's
already-required local dependency layer is currently usable (ADR-0019
D10). In the in-memory repository-backend configuration there is no
external dependency to check, so this route is unconditionally ready. In
the PostgreSQL-backed configuration (``REPOSITORY_BACKEND=postgres``), it
performs a minimal, pure connectivity probe against the same
``app.state.db_session_factory`` that ``app.api.v1.deps.get_repository_bundle``
and its siblings already reuse -- never a second engine, never a fresh read
of ``DATABASE_URL``, never an import of ``app.config`` (ADR-0019 D11).

This is never a signal of business-state, ``HumanReview``, assessment,
model-approval, training, or operational/mission readiness of any kind
(ADR-0019 D10) -- it only answers "is the process's already-configured
local dependency layer reachable right now."

The connectivity probe never reads, counts, or inspects any governed
domain table (``human_reviews``, ``audit_events``, or any other) -- it is
exactly one static, parameterless ``SELECT 1``-shaped statement (ADR-0011
D11/D12). On any failure -- connection acquisition, statement execution,
or session release (``__aexit__``) -- this route returns a bounded,
generic ``503`` body only: no DSN, host, username, password, raw SQL text,
raw driver exception, or stack trace is ever included (ADR-0019 D12). This
deliberately bypasses ``app.api.v1.errors``'s registered ``code``/
``message``/``details`` envelope entirely -- a plain status object,
mirroring ``/health``'s own precedent -- so no new public error code is
introduced.

Phase 13 Task 13B (ADR-0020 D4): the connectivity probe itself was
extracted, unchanged in body, into ``app.db.readiness.check_postgres_connectivity``
-- a shared infrastructure primitive also used by the ``get_system_readiness``
MCP tool (``app.mcp.server``). This route still owns its own bounded
exception-sanitization boundary below; the extraction changes nothing about
this route's HTTP behavior.
"""

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse

from app.db.readiness import check_postgres_connectivity

router = APIRouter(tags=["readiness"])


@router.get("/ready")
async def readiness_check(request: Request) -> JSONResponse:
    """Reports application dependency readiness (ADR-0019 D10-D13).

    Memory-mode (``app.state.db_session_factory`` absent): always ready,
    with zero database interaction. PostgreSQL-mode: reuses the existing
    session factory for one pure connectivity probe. The entire
    ``async with ...: await ...execute(...)`` block in
    ``check_postgres_connectivity`` -- including implicit session close --
    is inside this ``except Exception`` boundary, since a broken connection
    can just as easily raise on release as on acquisition or execution.

    ``except Exception`` (never ``except BaseException``) so a
    cooperative-cancellation signal such as ``asyncio.CancelledError`` is
    never swallowed. Whatever exception is caught is completely discarded
    -- never stringified, logged, or included in the response body in any
    form -- so a failure can never leak connection details (ADR-0019 D12).
    """
    session_factory = getattr(request.app.state, "db_session_factory", None)
    if session_factory is not None:
        try:
            await check_postgres_connectivity(session_factory)
        except Exception:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"status": "not_ready"},
            )
    return JSONResponse(status_code=status.HTTP_200_OK, content={"status": "ready"})
