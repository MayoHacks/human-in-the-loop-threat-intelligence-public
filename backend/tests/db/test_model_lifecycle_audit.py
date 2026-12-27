"""PostgreSQL proof for task C5: each human-authorized model lifecycle
transition appends a central ``audit_events`` record in the SAME transaction as
its ``model_lifecycle_events`` row, so an audit-append failure rolls the
transition back (``docs/phase-14/review-phases-3a-5a.md`` F1).

The training/evaluation steps reuse the helpers of
``test_training_services_postgres`` (the same real services and unit of work).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

import pytest

from app.adapters.filesystem_artifact_store import build_filesystem_artifact_store
from app.adapters.postgres.evaluation_unit_of_work import EvaluationPostgresUnitOfWork
from app.adapters.postgres.repositories import PostgresAuditRepository
from app.adapters.postgres.training_repositories import PostgresModelManifestRepository
from app.adapters.postgres.training_unit_of_work import TrainingPostgresUnitOfWork
from app.clock import FixedClock
from app.repositories.training_records import ModelLifecycleState
from app.schemas.audit import AuditEvent
from app.schemas.enums import AuditAction
from app.services.training import (
    EvaluateTrainedModel,
    MarkModelCandidate,
    RequestModelApproval,
    RetireModel,
    StartTrainingRun,
)
from app.services.training_commands import (
    EvaluateTrainedModelCommand,
    MarkModelCandidateCommand,
    RequestModelApprovalCommand,
    RetireModelCommand,
    StartTrainingRunCommand,
)
from app.training.registry import DEFAULT_TRAINING_CONFIG
from tests.db.conftest import MigratedDatabase
from tests.db.test_training_services_postgres import (
    _predictor_from_training_result,
    _seed_dataset,
    _shared_session_bundles,
)
from tests.unit.evaluation.factories import make_manifest


class _DeliberateAuditFailure(Exception):
    pass


class _FailingAudit:
    async def append(self, event: AuditEvent) -> None:
        raise _DeliberateAuditFailure("audit append failed")

    async def list_for_subject(self, subject_id: UUID) -> list[AuditEvent]:
        return []

    async def list_all(self) -> list[AuditEvent]:
        return []


@asynccontextmanager
async def _manifests_and_audit(
    migrated_database: MigratedDatabase, *, failing_audit: bool = False
) -> AsyncIterator[tuple[PostgresModelManifestRepository, PostgresAuditRepository]]:
    """ONE session/transaction shared by the manifest repository and the audit
    repository (what the lifecycle scripts do through ``open_phase5a_bundles``)."""
    session = migrated_database.session_factory()
    await session.begin()
    try:
        audit = _FailingAudit() if failing_audit else PostgresAuditRepository(session)
        yield PostgresModelManifestRepository(session), audit  # type: ignore[misc]
    except BaseException:
        await session.rollback()
        raise
    else:
        await session.commit()
    finally:
        await session.close()


async def _train_and_evaluate(
    migrated_database: MigratedDatabase, tmp_path: Path, clock: FixedClock
) -> UUID:
    dataset_id = await _seed_dataset(migrated_database, seed=57, scenario_count=300)
    artifact_store = build_filesystem_artifact_store(tmp_path)
    async with (
        TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle,
        EvaluationPostgresUnitOfWork(migrated_database.session_factory) as eval_bundle,
    ):
        result = await StartTrainingRun(
            eval_bundle.dataset_manifests,
            bundle.training_runs,
            bundle.hyperparameter_trials,
            bundle.calibration_results,
            bundle.model_manifests,
            bundle.model_artifacts,
            artifact_store,
            clock,
        ).execute(
            StartTrainingRunCommand(
                dataset_id=dataset_id, training_config_version=DEFAULT_TRAINING_CONFIG.version
            )
        )
    predictor = await _predictor_from_training_result(migrated_database, artifact_store, result)
    async with _shared_session_bundles(migrated_database) as (bundle, eval_bundle):
        await EvaluateTrainedModel(
            bundle.model_manifests,
            eval_bundle.dataset_manifests,
            eval_bundle.benchmark_runs,
            eval_bundle.metric_results,
            eval_bundle.predictions,
            predictor,
            clock,
        ).execute(EvaluateTrainedModelCommand(model_id=result.model_manifest.model_id))
    return result.model_manifest.model_id


async def test_transitions_commit_a_central_audit_event_each(
    migrated_database: MigratedDatabase, tmp_path: Path
) -> None:
    clock = FixedClock(start=make_manifest(seed=57, scenario_count=1).created_at)
    model_id = await _train_and_evaluate(migrated_database, tmp_path, clock)

    async with _manifests_and_audit(migrated_database) as (manifests, audit):
        await MarkModelCandidate(manifests, audit, clock).execute(
            MarkModelCandidateCommand(model_id=model_id, actor="analyst-1", rationale="solid")
        )
    async with _manifests_and_audit(migrated_database) as (manifests, audit):
        await RequestModelApproval(manifests, audit, clock).execute(
            RequestModelApprovalCommand(model_id=model_id, actor="approver-1", rationale="ok")
        )
    async with _manifests_and_audit(migrated_database) as (manifests, audit):
        await RetireModel(manifests, audit, clock).execute(
            RetireModelCommand(model_id=model_id, actor="approver-1", rationale="superseded")
        )

    async with migrated_database.session_factory() as session:
        audit_repo = PostgresAuditRepository(session)
        central = [
            e
            for e in await audit_repo.list_all()
            if e.action == AuditAction.MODEL_LIFECYCLE_TRANSITIONED and e.subject_id == model_id
        ]
    central.sort(key=lambda e: int(e.details["state_version"]))
    assert [(e.previous_state, e.new_state) for e in central] == [
        ("evaluated", "candidate"),
        ("candidate", "approved_for_synthetic_evaluation"),
        ("approved_for_synthetic_evaluation", "retired"),
    ]
    assert [e.actor for e in central] == ["analyst-1", "approver-1", "approver-1"]


async def test_audit_append_failure_rolls_the_transition_back(
    migrated_database: MigratedDatabase, tmp_path: Path
) -> None:
    clock = FixedClock(start=make_manifest(seed=57, scenario_count=1).created_at)
    model_id = await _train_and_evaluate(migrated_database, tmp_path, clock)

    with pytest.raises(_DeliberateAuditFailure):
        async with _manifests_and_audit(migrated_database, failing_audit=True) as (
            manifests,
            audit,
        ):
            await MarkModelCandidate(manifests, audit, clock).execute(
                MarkModelCandidateCommand(model_id=model_id, actor="analyst-1", rationale="solid")
            )

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        projection = await bundle.model_manifests.get_lifecycle_projection(model_id)
        history = await bundle.model_lifecycle_events.list_for_model(model_id)
    assert projection.current_status == ModelLifecycleState.EVALUATED
    assert [e.new_state for e in history] == [
        ModelLifecycleState.TRAINED,
        ModelLifecycleState.EVALUATED,
    ]
