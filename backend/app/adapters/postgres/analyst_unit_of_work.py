"""Request-scoped-equivalent transaction boundary for the Phase 6 Task 6D
Postgres adapters (ADR-0014 D11).

Deliberately a **sibling** to
``app.adapters.postgres.retrieval_unit_of_work.RetrievalPostgresUnitOfWork``/
``RetrievalPostgresRepositoryBundle`` and to
``app.adapters.postgres.training_unit_of_work``/``.evaluation_unit_of_work``,
not a merge into any of them -- Phase 6 writes are triggered out-of-band
(CLI/service, Task 6E), not per-HTTP-request, matching every prior sibling
bundle's identical rationale (see
``app.repositories.analyst_bundle``'s module docstring for the same
rationale one layer up, at the Protocol level).

Same structure as ``RetrievalPostgresUnitOfWork`` otherwise: one
``AnalystPostgresUnitOfWork`` context = one ``AsyncSession`` = one caller's
worth of work. ``__aenter__`` opens a session, begins a transaction, and
returns an ``AnalystPostgresRepositoryBundle`` of repositories sharing that
session; ``__aexit__`` commits on a clean exit, rolls back if the ``with``
block raised, and always closes the session. No ``Postgres*Repository``
method in ``app.adapters.postgres.analyst_repositories`` ever calls
``session.commit()``/``session.rollback()`` itself -- only this class does.

Supports committing all rows for one generation (per ADR-0014 D7's
lifecycle table: 1 or 5 rows depending on success/failure) in a single
transaction, in the fixed order D7 specifies (``generation_attempts`` first,
then ``analyst_outputs``, then ``analyst_narrative_segments``, then
``verification_results``, then ``verification_checks``) -- the caller
(Task 6E's ``AnalystAgent``) is responsible for issuing repository calls in
that order within one ``async with AnalystPostgresUnitOfWork(...)`` block;
this module enforces no ordering of its own beyond the atomic
commit/rollback boundary.
"""

from dataclasses import dataclass
from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.postgres.analyst_repositories import (
    PostgresAnalystOutputRepository,
    PostgresGenerationAttemptRepository,
    PostgresVerificationResultRepository,
)
from app.repositories.analyst_interfaces import (
    AnalystOutputRepository,
    GenerationAttemptRepository,
    VerificationResultRepository,
)


@dataclass(frozen=True)
class AnalystPostgresRepositoryBundle:
    """One instance of each Postgres Task 6D repository, all sharing the
    same ``AsyncSession`` for the lifetime of one
    ``AnalystPostgresUnitOfWork`` context.

    Same three attribute names as ``app.adapters.memory_analyst
    .InMemoryAnalystRepositoryBundle`` so both satisfy
    ``app.repositories.analyst_bundle.AnalystRepositoryBundle`` structurally.
    """

    generation_attempts: GenerationAttemptRepository
    analyst_outputs: AnalystOutputRepository
    verification_results: VerificationResultRepository


class AnalystPostgresUnitOfWork:
    """Async context manager owning one ``AsyncSession``'s transaction for
    the three Task 6D repositories.

    ``__aenter__`` opens a session, begins a transaction, and returns an
    ``AnalystPostgresRepositoryBundle`` of repositories sharing that
    session. ``__aexit__`` commits on a clean exit, rolls back if the
    ``with`` block raised, and always closes the session.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> AnalystPostgresRepositoryBundle:
        session = self._session_factory()
        try:
            await session.begin()
        except BaseException as begin_error:
            # __aexit__ is never called when __aenter__ raises, so the
            # session opened above must be closed here. The begin() failure
            # stays the primary error; a close() failure is attached to it.
            try:
                await session.close()
            except Exception as close_error:
                begin_error.add_note(f"session.close() also failed: {type(close_error).__name__}")
            raise
        self._session = session
        return AnalystPostgresRepositoryBundle(
            generation_attempts=PostgresGenerationAttemptRepository(session),
            analyst_outputs=PostgresAnalystOutputRepository(session),
            verification_results=PostgresVerificationResultRepository(session),
        )

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        session = self._session
        assert session is not None, "__aexit__ called without a matching __aenter__"
        try:
            if exc_type is None:
                await session.commit()
            else:
                await session.rollback()
        finally:
            await session.close()
            self._session = None
