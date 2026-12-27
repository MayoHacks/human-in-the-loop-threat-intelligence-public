"""Request-scoped-equivalent transaction boundary for the Phase 4B
training/model-governance Postgres adapters (ADR-0012).

Deliberately a **sibling** to
``app.adapters.postgres.evaluation_unit_of_work.EvaluationPostgresUnitOfWork``,
not a merge into it or into the base ``PostgresUnitOfWork`` -- training runs
are triggered out-of-band (CLI/script, a later task), not per-HTTP-request,
exactly mirroring that module's own rationale.

Same structure otherwise: one ``TrainingPostgresUnitOfWork`` context = one
``AsyncSession`` = one caller's worth of work. ``__aenter__`` opens a
session, begins a transaction, and returns a
``TrainingPostgresRepositoryBundle`` of repositories sharing that session;
``__aexit__`` commits on a clean exit, rolls back if the ``with`` block
raised, and always closes the session. No ``Postgres*Repository`` method in
``app.adapters.postgres.training_repositories`` ever calls
``session.commit()``/``session.rollback()`` itself -- only this class does,
so ``PostgresModelManifestRepository.add``'s two inserts and
``.apply_lifecycle_transition``'s update-then-insert are only atomic
because this class's transaction covers both.
"""

from dataclasses import dataclass
from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.postgres.training_repositories import (
    PostgresCalibrationResultRepository,
    PostgresHyperparameterTrialRepository,
    PostgresModelArtifactRepository,
    PostgresModelLifecycleEventRepository,
    PostgresModelManifestRepository,
    PostgresTrainingRunRepository,
)
from app.repositories.training_interfaces import (
    CalibrationResultRepository,
    HyperparameterTrialRepository,
    ModelArtifactRepository,
    ModelLifecycleEventRepository,
    ModelManifestRepository,
    TrainingRunRepository,
)


@dataclass(frozen=True)
class TrainingPostgresRepositoryBundle:
    """One instance of each Postgres training repository, all sharing the
    same ``AsyncSession`` for the lifetime of one
    ``TrainingPostgresUnitOfWork`` context.

    Same six attribute names as
    ``app.adapters.memory_training.InMemoryTrainingRepositoryBundle`` so
    both satisfy ``app.repositories.training_bundle.TrainingRepositoryBundle``
    structurally.
    """

    training_runs: TrainingRunRepository
    hyperparameter_trials: HyperparameterTrialRepository
    calibration_results: CalibrationResultRepository
    model_manifests: ModelManifestRepository
    model_lifecycle_events: ModelLifecycleEventRepository
    model_artifacts: ModelArtifactRepository


class TrainingPostgresUnitOfWork:
    """Async context manager owning one ``AsyncSession``'s transaction for
    the six Phase 4B training repositories."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> TrainingPostgresRepositoryBundle:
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
        return TrainingPostgresRepositoryBundle(
            training_runs=PostgresTrainingRunRepository(session),
            hyperparameter_trials=PostgresHyperparameterTrialRepository(session),
            calibration_results=PostgresCalibrationResultRepository(session),
            model_manifests=PostgresModelManifestRepository(session),
            model_lifecycle_events=PostgresModelLifecycleEventRepository(session),
            model_artifacts=PostgresModelArtifactRepository(session),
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
