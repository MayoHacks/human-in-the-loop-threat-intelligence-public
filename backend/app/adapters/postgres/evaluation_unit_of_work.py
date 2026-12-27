"""Request-scoped-equivalent transaction boundary for the Phase 4A
evaluation-record Postgres adapters (ADR-0011).

Deliberately a **sibling** to
``app.adapters.postgres.unit_of_work.PostgresUnitOfWork``/
``PostgresRepositoryBundle``, not a merge into either. Extending the
existing ``PostgresRepositoryBundle`` in place to also carry the four
Phase 4A evaluation repositories would break its one direct construction
call site (``app.adapters.postgres.unit_of_work.PostgresUnitOfWork
.__aenter__``) and add four unused repository objects to every unrelated
per-request Postgres unit of work opened by the existing API -- evaluation
runs are triggered out-of-band (CLI/script), not per-HTTP-request, unlike
the existing six repositories (see ``app.repositories.evaluation_bundle``'s
module docstring for the same rationale one layer up, at the Protocol
level). Keeping this a separate module means the existing six-repository
contract's blast radius from this addition stays at zero: nothing in
``app.adapters.postgres.unit_of_work`` or ``app.adapters.postgres
.repositories`` is imported from or modified by this module.

Same structure as ``PostgresUnitOfWork`` otherwise: one
``EvaluationPostgresUnitOfWork`` context = one ``AsyncSession`` = one
caller's worth of work. ``__aenter__`` opens a session, begins a
transaction, and returns an ``EvaluationPostgresRepositoryBundle`` of
repositories sharing that session; ``__aexit__`` commits on a clean exit,
rolls back if the ``with`` block raised, and always closes the session. No
``Postgres*Repository`` method in
``app.adapters.postgres.evaluation_repositories`` ever calls
``session.commit()``/``session.rollback()`` itself -- only this class does.
"""

from dataclasses import dataclass
from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.postgres.evaluation_repositories import (
    PostgresBenchmarkRunRepository,
    PostgresDatasetManifestRepository,
    PostgresMetricResultRepository,
    PostgresPredictionRepository,
)
from app.repositories.evaluation_interfaces import (
    BenchmarkRunRepository,
    DatasetManifestRepository,
    MetricResultRepository,
    PredictionRepository,
)


@dataclass(frozen=True)
class EvaluationPostgresRepositoryBundle:
    """One instance of each Postgres evaluation repository, all sharing the
    same ``AsyncSession`` for the lifetime of one
    ``EvaluationPostgresUnitOfWork`` context.

    Same four attribute names as
    ``app.adapters.memory_evaluation.InMemoryEvaluationRepositoryBundle`` so
    both satisfy ``app.repositories.evaluation_bundle.EvaluationRepositoryBundle``
    structurally.
    """

    dataset_manifests: DatasetManifestRepository
    benchmark_runs: BenchmarkRunRepository
    metric_results: MetricResultRepository
    predictions: PredictionRepository


class EvaluationPostgresUnitOfWork:
    """Async context manager owning one ``AsyncSession``'s transaction for
    the four Phase 4A evaluation repositories.

    ``__aenter__`` opens a session, begins a transaction, and returns an
    ``EvaluationPostgresRepositoryBundle`` of repositories sharing that
    session. ``__aexit__`` commits on a clean exit, rolls back if the
    ``with`` block raised, and always closes the session.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> EvaluationPostgresRepositoryBundle:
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
        return EvaluationPostgresRepositoryBundle(
            dataset_manifests=PostgresDatasetManifestRepository(session),
            benchmark_runs=PostgresBenchmarkRunRepository(session),
            metric_results=PostgresMetricResultRepository(session),
            predictions=PostgresPredictionRepository(session),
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
