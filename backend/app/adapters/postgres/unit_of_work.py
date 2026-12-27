"""Request-scoped transaction boundary for the Postgres adapters (Phase 3B;
ADR-0009).

``app.services.assessments.CreateAssessmentFromEvent.execute`` and
``app.services.reviews.CompleteAssessmentReview.execute`` (among others)
each call two or more repositories sequentially and expect one atomic
commit at the end of the whole use case, not a commit per repository call
-- see those modules' own comments ("Sequential, not gathered: Phase 3B
must be able to wrap this call sequence in a single transaction without
restructuring it"). ``PostgresUnitOfWork`` is that wrapping: it owns the
only ``commit``/``rollback`` calls in the Postgres adapter stack, so no
``Postgres*Repository`` method needs to (or may) call either itself.

One ``PostgresUnitOfWork`` context = one ``AsyncSession`` = one caller's
(e.g. one HTTP request's) worth of work. Never share one instance's session
across two concurrently-running callers.
"""

from dataclasses import dataclass
from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.postgres.repositories import (
    PostgresAssessmentRepository,
    PostgresAuditRepository,
    PostgresEntityRepository,
    PostgresEvidenceRepository,
    PostgresObservedEventRepository,
    PostgresReviewRepository,
)
from app.repositories.interfaces import (
    AssessmentRepository,
    AuditRepository,
    EntityRepository,
    EvidenceRepository,
    ObservedEventRepository,
    ReviewRepository,
)


@dataclass(frozen=True)
class PostgresRepositoryBundle:
    """One instance of each Postgres repository, all sharing the same
    ``AsyncSession`` for the lifetime of one ``PostgresUnitOfWork`` context.

    Same six attribute names as ``app.adapters.memory.InMemoryRepositoryBundle``
    so both satisfy ``app.repositories.bundle.RepositoryBundle`` structurally.
    """

    observed_events: ObservedEventRepository
    evidence: EvidenceRepository
    entities: EntityRepository
    assessments: AssessmentRepository
    reviews: ReviewRepository
    audit: AuditRepository


class PostgresUnitOfWork:
    """Async context manager owning one ``AsyncSession``'s transaction.

    ``__aenter__`` opens a session, begins a transaction, and returns a
    ``PostgresRepositoryBundle`` of repositories sharing that session.
    ``__aexit__`` commits on a clean exit, rolls back if the ``with`` block
    raised, and always closes the session.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> PostgresRepositoryBundle:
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
        return PostgresRepositoryBundle(
            observed_events=PostgresObservedEventRepository(session),
            evidence=PostgresEvidenceRepository(session),
            entities=PostgresEntityRepository(session),
            assessments=PostgresAssessmentRepository(session),
            reviews=PostgresReviewRepository(session),
            audit=PostgresAuditRepository(session),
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
