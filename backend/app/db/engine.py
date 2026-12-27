"""Async SQLAlchemy engine/session-factory construction (Phase 3B; ADR-0009).

Deliberately takes only a connection-string argument and returns plain
SQLAlchemy objects -- no environment-variable parsing or app-specific
configuration lives here. That belongs to a later task's ``app.config``,
which reads ``DATABASE_URL``-style settings and calls the functions below;
keeping this module ignorant of *where* the URL comes from lets it be
reused unchanged for the dev database, the test database, and every
per-test Testcontainers database in Phase 3B's integration-test
infrastructure.
"""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def build_async_engine(database_url: str) -> AsyncEngine:
    """Builds an async engine from a ``postgresql+asyncpg://...`` URL.

    Callers own the engine's lifetime and must dispose of it (``await
    engine.dispose()``) when done; this function performs no connection
    pooling configuration beyond SQLAlchemy's defaults.
    """
    return create_async_engine(database_url)


def build_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Builds a session factory bound to ``engine``.

    ``expire_on_commit=False`` because every ``Postgres*Repository`` method
    converts a row to a frozen Pydantic domain object *before* returning it
    (see ``app.adapters.postgres.mappers``) -- the returned object never
    depends on attribute access re-triggering a SQL refresh against an
    expired ORM instance, so there is nothing for session-expiry semantics
    to protect here, and leaving it enabled would only add an unnecessary
    round trip risk after commit.
    """
    return async_sessionmaker(engine, expire_on_commit=False)
