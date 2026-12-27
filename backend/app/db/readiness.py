"""Shared Postgres connectivity probe (Phase 13 Task 13B; ADR-0020 D4).

Extracted, unchanged in body, from the private, route-module-local
``_check_postgres_connectivity`` previously defined in
``backend/app/api/v1/routes/readiness.py`` (Phase 12 Task 12D; ADR-0019
D10-D13). Both ``GET /ready`` and the ``get_system_readiness`` MCP tool
(``app.mcp.server``) import and call this one function -- there is now
exactly one implementation, not two kept in parity by convention.

Sibling to ``app.db.engine`` (which already owns
``build_async_engine``/``build_session_factory``): this module is equally
thin and equally ignorant of its caller. It never parses ``DATABASE_URL``
itself and never builds a second engine -- the caller supplies an
already-built ``session_factory`` (via ``app.db.engine.build_session_factory``).

Deliberately raises naturally on any failure -- connection acquisition
(``__aenter__``), statement execution, or session release (``__aexit__``)
-- and never catches anything itself. Sanitizing whatever it raises into a
bounded, generic response is each caller's own responsibility, never this
helper's (ADR-0020 D4: "the MCP wrapper must implement its own exception
sanitization and must not rely on, or inherit from, the HTTP route's
existing behavior").

Never reads, counts, or inspects any governed domain table (``assessments``,
``human_reviews``, ``audit_events``, or any other) -- exactly one static,
parameterless ``SELECT 1``-shaped statement, no mutation, no retry, no
second engine, no ``DATABASE_URL`` parsing.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def check_postgres_connectivity(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Runs exactly one static, parameterless connectivity probe against
    ``session_factory``.

    Deliberately raises naturally on any failure -- connection acquisition
    (``__aenter__``), statement execution, or session release
    (``__aexit__``) -- and never catches anything itself. Sanitizing
    whatever it raises into a bounded, generic response is the caller's
    responsibility, not this helper's.
    """
    async with session_factory() as session:
        await session.execute(text("SELECT 1"))
