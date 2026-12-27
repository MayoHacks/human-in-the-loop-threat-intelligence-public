"""Translates SQLAlchemy exceptions into ``app.repositories.errors`` types
(Phase 3B; ADR-0009).

Every ``Postgres*Repository`` in ``app.adapters.postgres.repositories``
raises only ``app.repositories.errors.RepositoryError`` subclasses -- never
a raw SQLAlchemy/asyncpg exception -- exactly like the in-memory adapter
(``app.adapters.memory``) already does. Only a Postgres *unique-violation*
(SQLSTATE ``23505``, raised when an ``add``/``append`` call reuses an
identifier already present) has a documented Protocol behaviour to map to
(``DuplicateIdentifierError``); every other ``IntegrityError`` -- a foreign
key violation, a NOT NULL violation -- is not covered by any Protocol
docstring and must propagate unchanged rather than being folded into an
invented domain error.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.exc import IntegrityError

from app.repositories.errors import DuplicateIdentifierError

_UNIQUE_VIOLATION_SQLSTATE = "23505"


@asynccontextmanager
async def translate_unique_violation(message: str) -> AsyncIterator[None]:
    """Wraps an ``add``/``append`` statement execution.

    Re-raises a Postgres unique-violation as ``DuplicateIdentifierError(message)``;
    any other ``IntegrityError`` (or any other exception) propagates unchanged.
    """
    try:
        yield
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) == _UNIQUE_VIOLATION_SQLSTATE:
            raise DuplicateIdentifierError(message) from exc
        raise
