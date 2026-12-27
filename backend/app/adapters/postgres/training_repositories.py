"""PostgreSQL-backed repository adapters for the six Phase 4B training/
model-governance tables (ADR-0012).

Sibling to ``app.adapters.postgres.evaluation_repositories``, same
conventions: every instance is constructed around one shared
``AsyncSession``; no method here ever calls ``session.commit()`` or
``session.rollback()`` -- that is exclusively
``app.adapters.postgres.training_unit_of_work.TrainingPostgresUnitOfWork``'s
responsibility.

``PostgresModelManifestRepository`` is the one adapter in this module with
real transaction-internal logic (rather than a single-statement passthrough):
``add`` performs two inserts (the manifest row, then its initial lifecycle
event) and ``apply_lifecycle_transition`` performs a conditional ``UPDATE``
followed by one ``INSERT``, both pairs executed as ordinary statements on
the shared session -- atomic because the enclosing unit of work's single
transaction covers both, not because this class does anything special with
transactions itself.
"""

from typing import Any, cast
from uuid import UUID

from sqlalchemy import CursorResult, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.postgres.errors import translate_unique_violation
from app.adapters.postgres.training_mappers import (
    calibration_result_record_to_row,
    hyperparameter_trial_record_to_row,
    model_artifact_record_to_row,
    model_lifecycle_event_record_to_row,
    model_manifest_record_to_row,
    row_to_calibration_result_record,
    row_to_hyperparameter_trial_record,
    row_to_model_artifact_record,
    row_to_model_lifecycle_event_record,
    row_to_model_lifecycle_projection,
    row_to_model_manifest_record,
    row_to_training_run_record,
    training_run_record_to_row,
)
from app.db.training_models import (
    calibration_results,
    hyperparameter_trials,
    model_artifacts,
    model_lifecycle_events,
    model_manifests,
    training_runs,
)
from app.repositories.errors import (
    ApprovedModelConflictError,
    ConcurrentLifecycleModificationError,
    EvaluationLinkageConflictError,
    InvalidLifecycleEventError,
    RecordNotFoundError,
)
from app.repositories.training_records import (
    CalibrationResultRecord,
    HyperparameterTrialRecord,
    ModelArtifactRecord,
    ModelLifecycleEventRecord,
    ModelLifecycleProjection,
    ModelLifecycleState,
    ModelManifestRecord,
    TrainingRunRecord,
)

# Postgres unique-violation SQLSTATE (mirrors app.adapters.postgres.errors's
# own module-private constant of the same value; duplicated here rather than
# imported since that module treats it as private, and this module needs it
# for a lifecycle-specific error mapping `translate_unique_violation` itself
# does not provide -- see `apply_lifecycle_transition` below).
_UNIQUE_VIOLATION_SQLSTATE = "23505"


class PostgresTrainingRunRepository:
    """Postgres ``TrainingRunRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, record: TrainingRunRecord) -> None:
        message = f"TrainingRunRecord {record.training_run_id} already exists."
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(training_runs).values(**training_run_record_to_row(record))
            )

    async def get(self, training_run_id: UUID) -> TrainingRunRecord:
        stmt = select(training_runs).where(training_runs.c.training_run_id == training_run_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"TrainingRunRecord {training_run_id} not found.")
        return row_to_training_run_record(row)

    async def list(self) -> list[TrainingRunRecord]:
        stmt = select(training_runs).order_by(
            training_runs.c.created_at, training_runs.c.training_run_id
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_training_run_record(row) for row in rows]


class PostgresHyperparameterTrialRepository:
    """Postgres ``HyperparameterTrialRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour, including
    ``add_many``'s all-or-nothing batch semantics)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_many(self, records: list[HyperparameterTrialRecord]) -> None:
        if not records:
            return
        message = (
            "HyperparameterTrialRecord id(s) "
            f"{[str(record.trial_id) for record in records]} already exist."
        )
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(hyperparameter_trials).values(
                    [hyperparameter_trial_record_to_row(record) for record in records]
                )
            )

    async def list_for_run(self, training_run_id: UUID) -> list[HyperparameterTrialRecord]:
        stmt = (
            select(hyperparameter_trials)
            .where(hyperparameter_trials.c.training_run_id == training_run_id)
            .order_by(hyperparameter_trials.c.candidate_index)
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_hyperparameter_trial_record(row) for row in rows]


class PostgresCalibrationResultRepository:
    """Postgres ``CalibrationResultRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, record: CalibrationResultRecord) -> None:
        message = (
            f"CalibrationResultRecord for model_id={record.model_id} "
            f"(calibration_result_id={record.calibration_result_id}) already exists."
        )
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(calibration_results).values(**calibration_result_record_to_row(record))
            )

    async def get_for_model(self, model_id: UUID) -> CalibrationResultRecord:
        stmt = select(calibration_results).where(calibration_results.c.model_id == model_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"CalibrationResultRecord for model_id={model_id} not found.")
        return row_to_calibration_result_record(row)


class PostgresModelArtifactRepository:
    """Postgres ``ModelArtifactRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour). Stores metadata only --
    never artifact bytes."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, record: ModelArtifactRecord) -> None:
        message = (
            f"ModelArtifactRecord {record.artifact_id} (model_id={record.model_id}) "
            "already exists."
        )
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(model_artifacts).values(**model_artifact_record_to_row(record))
            )

    async def get(self, artifact_id: UUID) -> ModelArtifactRecord:
        stmt = select(model_artifacts).where(model_artifacts.c.artifact_id == artifact_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"ModelArtifactRecord {artifact_id} not found.")
        return row_to_model_artifact_record(row)

    async def get_for_model(self, model_id: UUID) -> ModelArtifactRecord:
        stmt = select(model_artifacts).where(model_artifacts.c.model_id == model_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"ModelArtifactRecord for model_id={model_id} not found.")
        return row_to_model_artifact_record(row)


class PostgresModelLifecycleEventRepository:
    """Postgres ``ModelLifecycleEventRepository`` (see that Protocol's
    docstring for why there is no ``add``/``append`` method here -- every
    event is inserted only via ``PostgresModelManifestRepository.add``/
    ``.apply_lifecycle_transition``)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_model(self, model_id: UUID) -> list[ModelLifecycleEventRecord]:
        stmt = (
            select(model_lifecycle_events)
            .where(model_lifecycle_events.c.model_id == model_id)
            .order_by(model_lifecycle_events.c.state_version)
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_model_lifecycle_event_record(row) for row in rows]


class PostgresModelManifestRepository:
    """Postgres ``ModelManifestRepository`` (see that Protocol's docstring
    for the full behaviour contract -- ``add``'s hard-coded ``TRAINED``
    initial status, ``apply_lifecycle_transition``'s optimistic-concurrency
    and version-gap checks -- this class only supplies the Postgres
    mechanics for that already-documented contract)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(
        self, record: ModelManifestRecord, *, initial_event: ModelLifecycleEventRecord
    ) -> None:
        if initial_event.model_id != record.model_id:
            raise InvalidLifecycleEventError(
                f"initial_event.model_id ({initial_event.model_id}) must equal "
                f"record.model_id ({record.model_id})."
            )
        if initial_event.previous_state is not None:
            raise InvalidLifecycleEventError(
                "initial_event.previous_state must be None for a model's first event, got "
                f"{initial_event.previous_state!r}."
            )
        if initial_event.new_state != ModelLifecycleState.TRAINED:
            raise InvalidLifecycleEventError(
                f"initial_event.new_state must be {ModelLifecycleState.TRAINED!r}, got "
                f"{initial_event.new_state!r}."
            )
        if initial_event.state_version != 0:
            raise InvalidLifecycleEventError(
                f"initial_event.state_version must be 0, got {initial_event.state_version}."
            )

        message = f"ModelManifestRecord {record.model_id} already exists."
        async with translate_unique_violation(message):
            row = model_manifest_record_to_row(record)
            row["current_status"] = ModelLifecycleState.TRAINED.value
            row["state_version"] = 0
            row["updated_at"] = initial_event.occurred_at
            await self._session.execute(insert(model_manifests).values(**row))
            await self._session.execute(
                insert(model_lifecycle_events).values(
                    **model_lifecycle_event_record_to_row(initial_event)
                )
            )

    async def get(self, model_id: UUID) -> ModelManifestRecord:
        stmt = select(model_manifests).where(model_manifests.c.model_id == model_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"ModelManifestRecord {model_id} not found.")
        return row_to_model_manifest_record(row)

    async def list(self) -> list[ModelManifestRecord]:
        stmt = select(model_manifests).order_by(
            model_manifests.c.created_at, model_manifests.c.model_id
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_model_manifest_record(row) for row in rows]

    async def get_lifecycle_projection(self, model_id: UUID) -> ModelLifecycleProjection:
        stmt = select(
            model_manifests.c.model_id,
            model_manifests.c.current_status,
            model_manifests.c.state_version,
            model_manifests.c.updated_at,
        ).where(model_manifests.c.model_id == model_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"ModelManifestRecord {model_id} not found.")
        return row_to_model_lifecycle_projection(row)

    async def apply_lifecycle_transition(
        self, model_id: UUID, expected_state_version: int, event: ModelLifecycleEventRecord
    ) -> ModelLifecycleProjection:
        if event.model_id != model_id:
            raise InvalidLifecycleEventError(
                f"event.model_id ({event.model_id}) must equal model_id ({model_id})."
            )
        if event.state_version != expected_state_version + 1:
            raise InvalidLifecycleEventError(
                f"event.state_version ({event.state_version}) must equal "
                f"expected_state_version + 1 ({expected_state_version + 1}); a version gap "
                "or an out-of-order transition is not permitted."
            )

        try:
            result = cast(
                CursorResult[Any],
                await self._session.execute(
                    update(model_manifests)
                    .where(model_manifests.c.model_id == model_id)
                    .where(model_manifests.c.state_version == expected_state_version)
                    .values(
                        current_status=event.new_state.value,
                        state_version=event.state_version,
                        updated_at=event.occurred_at,
                    )
                ),
            )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == _UNIQUE_VIOLATION_SQLSTATE:
                raise ApprovedModelConflictError(
                    f"model_id={model_id}: another model already holds "
                    "APPROVED_FOR_SYNTHETIC_EVALUATION for the same "
                    "(feature_set_version, label_definition_version) contract; an explicit "
                    "retirement of that model is required before this one can be approved."
                ) from exc
            raise

        if result.rowcount == 0:
            exists = (
                await self._session.execute(
                    select(model_manifests.c.model_id).where(model_manifests.c.model_id == model_id)
                )
            ).scalar_one_or_none()
            if exists is None:
                raise RecordNotFoundError(f"ModelManifestRecord {model_id} not found.")
            raise ConcurrentLifecycleModificationError(
                f"model_id={model_id}: expected_state_version={expected_state_version} did not "
                "match the currently stored state_version; re-fetch the current lifecycle "
                "projection and retry."
            )

        try:
            await self._session.execute(
                insert(model_lifecycle_events).values(
                    **model_lifecycle_event_record_to_row(event)
                )
            )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == _UNIQUE_VIOLATION_SQLSTATE:
                raise ConcurrentLifecycleModificationError(
                    f"model_id={model_id}: a lifecycle event for state_version="
                    f"{event.state_version} already exists (concurrent transition)."
                ) from exc
            raise

        return await self.get_lifecycle_projection(model_id)

    async def record_evaluation(
        self,
        model_id: UUID,
        benchmark_run_id: UUID,
        expected_state_version: int,
        lifecycle_event: ModelLifecycleEventRecord,
    ) -> ModelLifecycleProjection:
        if lifecycle_event.model_id != model_id:
            raise InvalidLifecycleEventError(
                f"lifecycle_event.model_id ({lifecycle_event.model_id}) must equal "
                f"model_id ({model_id})."
            )
        if lifecycle_event.previous_state != ModelLifecycleState.TRAINED:
            raise InvalidLifecycleEventError(
                f"lifecycle_event.previous_state must be {ModelLifecycleState.TRAINED!r}, got "
                f"{lifecycle_event.previous_state!r}."
            )
        if lifecycle_event.new_state != ModelLifecycleState.EVALUATED:
            raise InvalidLifecycleEventError(
                f"lifecycle_event.new_state must be {ModelLifecycleState.EVALUATED!r}, got "
                f"{lifecycle_event.new_state!r}."
            )
        if lifecycle_event.state_version != expected_state_version + 1:
            raise InvalidLifecycleEventError(
                f"lifecycle_event.state_version ({lifecycle_event.state_version}) must equal "
                f"expected_state_version + 1 ({expected_state_version + 1}); a version gap "
                "or an out-of-order transition is not permitted."
            )

        result = cast(
            CursorResult[Any],
            await self._session.execute(
                update(model_manifests)
                .where(model_manifests.c.model_id == model_id)
                .where(model_manifests.c.state_version == expected_state_version)
                .where(model_manifests.c.evaluation_linkage.is_(None))
                .values(
                    evaluation_linkage=benchmark_run_id,
                    current_status=lifecycle_event.new_state.value,
                    state_version=lifecycle_event.state_version,
                    updated_at=lifecycle_event.occurred_at,
                )
            ),
        )
        if result.rowcount == 0:
            row = (
                await self._session.execute(
                    select(
                        model_manifests.c.state_version, model_manifests.c.evaluation_linkage
                    ).where(model_manifests.c.model_id == model_id)
                )
            ).mappings().one_or_none()
            if row is None:
                raise RecordNotFoundError(f"ModelManifestRecord {model_id} not found.")
            if row["evaluation_linkage"] is not None:
                raise EvaluationLinkageConflictError(
                    f"model_id={model_id} already has an evaluation_linkage recorded "
                    f"({row['evaluation_linkage']}); a model can be linked to a benchmark run "
                    "at most once."
                )
            raise ConcurrentLifecycleModificationError(
                f"model_id={model_id}: expected_state_version={expected_state_version} did not "
                "match the currently stored state_version; re-fetch the current lifecycle "
                "projection and retry."
            )

        try:
            await self._session.execute(
                insert(model_lifecycle_events).values(
                    **model_lifecycle_event_record_to_row(lifecycle_event)
                )
            )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == _UNIQUE_VIOLATION_SQLSTATE:
                raise ConcurrentLifecycleModificationError(
                    f"model_id={model_id}: a lifecycle event for state_version="
                    f"{lifecycle_event.state_version} already exists (concurrent transition)."
                ) from exc
            raise

        return await self.get_lifecycle_projection(model_id)
