"""PostgreSQL integration tests for the Phase 4B training/model-governance
application services (ADR-0012).

Proves the same services exercised in-memory in
``tests/integration/test_training_services.py`` behave identically against
the real Postgres-backed adapters -- unit-of-work commit/rollback
behavior, and no partial state after a forced failure -- mirroring
``tests/db/test_training_atomicity.py``'s exact pattern (a fresh
``TrainingPostgresUnitOfWork``/``EvaluationPostgresUnitOfWork`` per step,
never reading within a transaction that already raised a genuine
server-side error).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

import pytest

from app.adapters.filesystem_artifact_store import (
    FilesystemArtifactStore,
    build_filesystem_artifact_store,
)
from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.postgres.evaluation_repositories import (
    PostgresBenchmarkRunRepository,
    PostgresDatasetManifestRepository,
    PostgresMetricResultRepository,
    PostgresPredictionRepository,
)
from app.adapters.postgres.evaluation_unit_of_work import (
    EvaluationPostgresRepositoryBundle,
    EvaluationPostgresUnitOfWork,
)
from app.adapters.postgres.training_repositories import (
    PostgresCalibrationResultRepository,
    PostgresHyperparameterTrialRepository,
    PostgresModelArtifactRepository,
    PostgresModelLifecycleEventRepository,
    PostgresModelManifestRepository,
    PostgresTrainingRunRepository,
)
from app.adapters.postgres.training_unit_of_work import (
    TrainingPostgresRepositoryBundle,
    TrainingPostgresUnitOfWork,
)
from app.clock import FixedClock
from app.repositories.training_records import ModelLifecycleState
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.training import (
    EvaluateTrainedModel,
    MarkModelCandidate,
    RequestModelApproval,
    RetireModel,
    StartTrainingRun,
    TrainingRunResult,
)
from app.services.training_commands import (
    EvaluateTrainedModelCommand,
    MarkModelCandidateCommand,
    RequestModelApprovalCommand,
    RetireModelCommand,
    StartTrainingRunCommand,
)
from app.training.predictor_adapter import TrainedModelPredictorAdapter
from app.training.registry import DEFAULT_TRAINING_CONFIG
from tests.db.conftest import MigratedDatabase
from tests.unit.evaluation.factories import make_manifest


class _DeliberateFailure(Exception):
    """Raised mid-use-case to simulate a failure between two sequential
    persistence calls."""


class _FailingModelArtifactRepository:
    """Wraps a real ``ModelArtifactRepository`` and raises on ``add`` --
    simulates a failure in the last persistence step of ``StartTrainingRun``
    so the test can confirm the whole unit of work (and the artifact write)
    rolls back / gets discarded."""

    def __init__(self, delegate: object) -> None:
        self._delegate = delegate

    async def add(self, record: object) -> None:
        raise _DeliberateFailure("simulated failure during model_artifacts.add")

    async def get(self, artifact_id: UUID) -> object:
        return await self._delegate.get(artifact_id)  # type: ignore[attr-defined]

    async def get_for_model(self, model_id: UUID) -> object:
        return await self._delegate.get_for_model(model_id)  # type: ignore[attr-defined]


async def _seed_dataset(
    migrated_database: MigratedDatabase, *, seed: int, scenario_count: int
) -> UUID:
    manifest = make_manifest(seed=seed, scenario_count=scenario_count)
    async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.dataset_manifests.add(manifest)
    return manifest.dataset_id


async def _predictor_from_training_result(
    migrated_database: MigratedDatabase,
    artifact_store: FilesystemArtifactStore,
    result: TrainingRunResult,
) -> TrainedModelPredictorAdapter:
    """Reconstructs a ``Predictor`` via the real ``TrustedArtifactLoader``
    (ADR-0012 Task #7) -- the same checksum/manifest-agreement-verified
    path production code uses, never a hand-rolled reconstruction. Reads
    manifest/artifact/training-run metadata through a fresh, read-only
    ``TrainingPostgresUnitOfWork``."""
    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        loader = TrustedArtifactLoader(
            bundle.model_manifests, bundle.model_artifacts, bundle.training_runs, artifact_store
        )
        loaded = await loader.load(result.model_manifest.model_id)
        return loaded.predictor


@asynccontextmanager
async def _shared_session_bundles(
    migrated_database: MigratedDatabase,
) -> AsyncIterator[tuple[TrainingPostgresRepositoryBundle, EvaluationPostgresRepositoryBundle]]:
    """Opens ONE ``AsyncSession``/transaction and builds both the training
    and evaluation Postgres repository bundles directly against it.

    ``EvaluateTrainedModel`` is the one service in this suite whose single
    ``execute()`` call both inserts a ``benchmark_runs`` row (evaluation
    tables) and, in the same logical operation, updates
    ``model_manifests.evaluation_linkage`` -- a real foreign key into
    ``benchmark_runs`` -- via ``record_evaluation`` (training tables).
    Two independent sibling ``TrainingPostgresUnitOfWork``/
    ``EvaluationPostgresUnitOfWork`` sessions (the deliberate default used
    everywhere else in this file) cannot satisfy that FK check, because
    neither session commits until its own ``async with`` exits, so the
    training session can never see the evaluation session's still-open
    insert. Every other cross-bundle call in this test only ever reads
    across that boundary, so this sharing is needed for this one step only.
    """
    session = migrated_database.session_factory()
    await session.begin()
    try:
        training_bundle = TrainingPostgresRepositoryBundle(
            training_runs=PostgresTrainingRunRepository(session),
            hyperparameter_trials=PostgresHyperparameterTrialRepository(session),
            calibration_results=PostgresCalibrationResultRepository(session),
            model_manifests=PostgresModelManifestRepository(session),
            model_lifecycle_events=PostgresModelLifecycleEventRepository(session),
            model_artifacts=PostgresModelArtifactRepository(session),
        )
        evaluation_bundle = EvaluationPostgresRepositoryBundle(
            dataset_manifests=PostgresDatasetManifestRepository(session),
            benchmark_runs=PostgresBenchmarkRunRepository(session),
            metric_results=PostgresMetricResultRepository(session),
            predictions=PostgresPredictionRepository(session),
        )
        yield training_bundle, evaluation_bundle
    except BaseException:
        await session.rollback()
        raise
    else:
        await session.commit()
    finally:
        await session.close()


async def test_start_training_run_commits_everything_via_real_unit_of_work(
    migrated_database: MigratedDatabase, tmp_path: Path
) -> None:
    dataset_id = await _seed_dataset(migrated_database, seed=51, scenario_count=300)
    artifact_store = build_filesystem_artifact_store(tmp_path)
    clock = FixedClock(start=make_manifest(seed=51, scenario_count=1).created_at)

    async with (
        TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle,
        EvaluationPostgresUnitOfWork(migrated_database.session_factory) as eval_bundle,
    ):
        start_training_run = StartTrainingRun(
            eval_bundle.dataset_manifests,
            bundle.training_runs,
            bundle.hyperparameter_trials,
            bundle.calibration_results,
            bundle.model_manifests,
            bundle.model_artifacts,
            artifact_store,
            clock,
        )
        result = await start_training_run.execute(
            StartTrainingRunCommand(
                dataset_id=dataset_id, training_config_version=DEFAULT_TRAINING_CONFIG.version
            )
        )

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        stored_run = await bundle.training_runs.get(result.training_run.training_run_id)
        assert stored_run == result.training_run
        stored_manifest = await bundle.model_manifests.get(result.model_manifest.model_id)
        assert stored_manifest == result.model_manifest
        projection = await bundle.model_manifests.get_lifecycle_projection(
            result.model_manifest.model_id
        )
        assert projection.current_status == ModelLifecycleState.TRAINED
        artifact = await bundle.model_artifacts.get_for_model(result.model_manifest.model_id)
        assert artifact == result.model_artifact

    # The artifact is durable on disk, not merely registered in the DB --
    # readable via a brand-new store instance pointed at the same root,
    # simulating a fresh application/service instance after a restart.
    fresh_store = build_filesystem_artifact_store(tmp_path)
    on_disk = await fresh_store.read(result.model_artifact.relative_path)
    assert on_disk == (tmp_path / result.model_artifact.relative_path).read_bytes()


async def test_start_training_run_rolls_back_and_discards_artifact_on_failure(
    migrated_database: MigratedDatabase, tmp_path: Path
) -> None:
    dataset_id = await _seed_dataset(migrated_database, seed=52, scenario_count=300)
    artifact_store = build_filesystem_artifact_store(tmp_path)
    clock = FixedClock(start=make_manifest(seed=52, scenario_count=1).created_at)

    with pytest.raises(_DeliberateFailure):
        async with (
            TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle,
            EvaluationPostgresUnitOfWork(migrated_database.session_factory) as eval_bundle,
        ):
            failing_artifacts = _FailingModelArtifactRepository(bundle.model_artifacts)
            start_training_run = StartTrainingRun(
                eval_bundle.dataset_manifests,
                bundle.training_runs,
                bundle.hyperparameter_trials,
                bundle.calibration_results,
                bundle.model_manifests,
                failing_artifacts,  # type: ignore[arg-type]
                artifact_store,
                clock,
            )
            await start_training_run.execute(
                StartTrainingRunCommand(
                    dataset_id=dataset_id,
                    training_config_version=DEFAULT_TRAINING_CONFIG.version,
                )
            )

    # Nothing from the failed attempt survived the rollback: no training
    # run (nor anything downstream of it) was ever committed.
    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        assert await bundle.training_runs.list() == []

    # The artifact bytes were discarded too (StartTrainingRun's
    # compensation) -- nothing left on disk beneath the artifact root.
    assert list(tmp_path.rglob("*.json")) == []


async def test_full_lifecycle_flow_against_postgres_backed_repositories(
    migrated_database: MigratedDatabase, tmp_path: Path
) -> None:
    """train -> evaluate -> candidate -> approve -> retire, each step its
    own fresh unit of work, verifying persisted state after each."""
    dataset_id = await _seed_dataset(migrated_database, seed=53, scenario_count=300)
    artifact_store = build_filesystem_artifact_store(tmp_path)
    clock = FixedClock(start=make_manifest(seed=53, scenario_count=1).created_at)

    async with (
        TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle,
        EvaluationPostgresUnitOfWork(migrated_database.session_factory) as eval_bundle,
    ):
        start_training_run = StartTrainingRun(
            eval_bundle.dataset_manifests,
            bundle.training_runs,
            bundle.hyperparameter_trials,
            bundle.calibration_results,
            bundle.model_manifests,
            bundle.model_artifacts,
            artifact_store,
            clock,
        )
        result = await start_training_run.execute(
            StartTrainingRunCommand(
                dataset_id=dataset_id, training_config_version=DEFAULT_TRAINING_CONFIG.version
            )
        )

    predictor = await _predictor_from_training_result(migrated_database, artifact_store, result)

    async with _shared_session_bundles(migrated_database) as (bundle, eval_bundle):
        evaluate = EvaluateTrainedModel(
            bundle.model_manifests,
            eval_bundle.dataset_manifests,
            eval_bundle.benchmark_runs,
            eval_bundle.metric_results,
            eval_bundle.predictions,
            predictor,
            clock,
        )
        benchmark_result = await evaluate.execute(
            EvaluateTrainedModelCommand(model_id=result.model_manifest.model_id)
        )
        assert benchmark_result.status == "completed"

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        mark_candidate = MarkModelCandidate(
            bundle.model_manifests, build_in_memory_repository_bundle().audit, clock
        )
        await mark_candidate.execute(
            MarkModelCandidateCommand(
                model_id=result.model_manifest.model_id, actor="analyst-1", rationale="looks solid"
            )
        )

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        approve = RequestModelApproval(
            bundle.model_manifests, build_in_memory_repository_bundle().audit, clock
        )
        await approve.execute(
            RequestModelApprovalCommand(
                model_id=result.model_manifest.model_id, actor="approver-1", rationale="approved"
            )
        )

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        retire = RetireModel(
            bundle.model_manifests, build_in_memory_repository_bundle().audit, clock
        )
        final_projection = await retire.execute(
            RetireModelCommand(
                model_id=result.model_manifest.model_id, actor="approver-1", rationale="superseded"
            )
        )

    assert final_projection.current_status == ModelLifecycleState.RETIRED

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        history = await bundle.model_lifecycle_events.list_for_model(result.model_manifest.model_id)
        assert [e.state_version for e in history] == [0, 1, 2, 3, 4]
        assert [e.new_state for e in history] == [
            ModelLifecycleState.TRAINED,
            ModelLifecycleState.EVALUATED,
            ModelLifecycleState.CANDIDATE,
            ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION,
            ModelLifecycleState.RETIRED,
        ]
