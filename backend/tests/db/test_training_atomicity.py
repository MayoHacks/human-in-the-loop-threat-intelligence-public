"""Transaction-boundary atomicity for ``TrainingPostgresUnitOfWork``
(ADR-0012).

Mirrors ``tests/db/test_evaluation_atomicity.py``'s exact pattern, applied
to the Phase 4B training/model-governance tables. A real ``dataset_
manifests`` row must exist first, since ``training_runs.dataset_manifest_id``
is a real foreign key -- ``_seed_manifest`` inserts and commits one via its
own, separate ``EvaluationPostgresUnitOfWork`` context (against the same
``migrated_database.session_factory``) before any test below opens the
``TrainingPostgresUnitOfWork`` context actually under test.

Two additional, training-specific atomicity guarantees are exercised here
beyond the generic multi-table sequence:

- ``ModelManifestRepository.add``'s two inserts (the manifest row, then its
  initial lifecycle event) are atomic -- forcing the second insert to fail
  must leave the first uncommitted too.
- ``ModelManifestRepository.apply_lifecycle_transition``'s update-then-
  insert is atomic -- forcing the event insert to fail must leave the
  ``model_manifests`` projection UPDATE uncommitted too.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import insert

from app.adapters.postgres.evaluation_unit_of_work import EvaluationPostgresUnitOfWork
from app.adapters.postgres.training_unit_of_work import TrainingPostgresUnitOfWork
from app.db.training_models import model_lifecycle_events
from app.evaluation.dataset import DatasetManifest
from app.repositories.errors import (
    ApprovedModelConflictError,
    ConcurrentLifecycleModificationError,
    DuplicateIdentifierError,
    RecordNotFoundError,
)
from app.repositories.evaluation_records import BenchmarkRunRecord
from app.repositories.training_records import (
    CalibrationResultRecord,
    HyperparameterTrialRecord,
    ModelArtifactRecord,
    ModelCard,
    ModelLifecycleEventRecord,
    ModelLifecycleState,
    ModelManifestRecord,
    TrainingRunRecord,
)
from tests.db.conftest import MigratedDatabase
from tests.unit.evaluation.factories import make_manifest

_SAMPLE_TIME = datetime(2026, 1, 1, tzinfo=UTC)
_DISCLOSURE = "Synthetic benchmark environment only; see ADR-0012."


class _DeliberateFailure(Exception):
    """Raised mid-use-case to simulate a failure between two sequential
    repository writes that must share one transaction."""


def _model_card() -> ModelCard:
    return ModelCard(
        intended_use="Synthetic decision-support demonstration only.",
        limitations="Trained on synthetic data only.",
        synthetic_only_statement="Synthetic data only.",
        no_real_world_validity_statement="Does not establish real-world effectiveness.",
    )


def _training_run_record(
    *, dataset_manifest_id: UUID, training_run_id: UUID | None = None
) -> TrainingRunRecord:
    return TrainingRunRecord(
        training_run_id=training_run_id if training_run_id is not None else uuid4(),
        dataset_manifest_id=dataset_manifest_id,
        feature_set_version="fv",
        label_definition_version="lv",
        algorithm_id="logistic_regression",
        algorithm_version="v1",
        training_config_version="trainconfig-2026.1",
        training_config={},
        seed=0,
        validation_subsplit_counts={},
        preprocessing_spec={},
        selected_hyperparameters={"C": 1.0},
        coef=[0.1],
        intercept=0.0,
        warnings=[],
        environment={},
        disclosure=_DISCLOSURE,
        created_at=_SAMPLE_TIME,
    )


def _model_manifest_record(
    *, training_run_id: UUID, dataset_manifest_id: UUID, model_id: UUID | None = None
) -> ModelManifestRecord:
    return ModelManifestRecord(
        model_id=model_id if model_id is not None else uuid4(),
        training_run_id=training_run_id,
        dataset_manifest_id=dataset_manifest_id,
        dataset_checksum="checksum",
        feature_set_version="fv",
        label_definition_version="lv",
        algorithm_id="logistic_regression",
        algorithm_version="v1",
        decision_policy_version="v1",
        hyperparameters={"C": 1.0},
        calibration_method="none",
        threshold=0.5,
        threshold_objective="max_f1",
        threshold_candidate_sweep=[],
        abstention_config={},
        artifact_id=uuid4(),
        artifact_format="logreg_json_v1",
        artifact_checksum="checksum",
        evaluation_linkage=None,
        model_card=_model_card(),
        created_at=_SAMPLE_TIME,
        created_by="tester",
        disclosure=_DISCLOSURE,
    )


def _initial_event(*, model_id: UUID, event_id: UUID | None = None) -> ModelLifecycleEventRecord:
    return ModelLifecycleEventRecord(
        event_id=event_id if event_id is not None else uuid4(),
        model_id=model_id,
        previous_state=None,
        new_state=ModelLifecycleState.TRAINED,
        occurred_at=_SAMPLE_TIME,
        actor="tester",
        actor_type="service",
        rationale="initial",
        state_version=0,
        lifecycle_schema_version="lifecycle-v1",
    )


async def _seed_manifest(migrated_database: MigratedDatabase) -> DatasetManifest:
    manifest = make_manifest(scenario_count=20)
    async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.dataset_manifests.add(manifest)
    return manifest


async def _seed_benchmark_run(migrated_database: MigratedDatabase, dataset_id: UUID) -> UUID:
    record = BenchmarkRunRecord(
        benchmark_run_id=uuid4(),
        dataset_id=dataset_id,
        predictor_name="test-predictor",
        predictor_version="test-1",
        status="completed",
        config_manifest={},
        environment={},
        warnings=[],
        disclosure=_DISCLOSURE,
        created_at=_SAMPLE_TIME,
    )
    async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.benchmark_runs.add(record)
    return record.benchmark_run_id


async def _advance_to_candidate(migrated_database: MigratedDatabase, model_id: UUID) -> None:
    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.model_manifests.apply_lifecycle_transition(
            model_id,
            expected_state_version=0,
            event=ModelLifecycleEventRecord(
                event_id=uuid4(),
                model_id=model_id,
                previous_state=ModelLifecycleState.TRAINED,
                new_state=ModelLifecycleState.CANDIDATE,
                occurred_at=_SAMPLE_TIME,
                actor="tester",
                actor_type="human",
                rationale="candidate",
                state_version=1,
                lifecycle_schema_version="lifecycle-v1",
            ),
        )


async def _approve(
    migrated_database: MigratedDatabase, model_id: UUID, expected_state_version: int = 1
) -> None:
    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.model_manifests.apply_lifecycle_transition(
            model_id,
            expected_state_version=expected_state_version,
            event=ModelLifecycleEventRecord(
                event_id=uuid4(),
                model_id=model_id,
                previous_state=ModelLifecycleState.CANDIDATE,
                new_state=ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION,
                occurred_at=_SAMPLE_TIME,
                actor="tester",
                actor_type="human",
                rationale="approve",
                state_version=expected_state_version + 1,
                lifecycle_schema_version="lifecycle-v1",
            ),
        )


async def test_exception_between_training_run_and_model_manifest_commits_nothing(
    migrated_database: MigratedDatabase,
) -> None:
    dataset_manifest = await _seed_manifest(migrated_database)
    run_record = _training_run_record(dataset_manifest_id=dataset_manifest.dataset_id)

    with pytest.raises(_DeliberateFailure):
        async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.training_runs.add(run_record)
            raise _DeliberateFailure("simulated failure before model_manifests.add")

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(RecordNotFoundError):
            await bundle.training_runs.get(run_record.training_run_id)


async def test_clean_exit_commits_every_write_in_the_use_case(
    migrated_database: MigratedDatabase,
) -> None:
    dataset_manifest = await _seed_manifest(migrated_database)
    run_record = _training_run_record(dataset_manifest_id=dataset_manifest.dataset_id)
    trial_record = HyperparameterTrialRecord(
        trial_id=uuid4(),
        training_run_id=run_record.training_run_id,
        candidate_index=0,
        hyperparameters={"C": 1.0},
        pr_auc=0.5,
        pr_auc_undefined_reason=None,
        is_selected=True,
        created_at=_SAMPLE_TIME,
    )
    manifest_record = _model_manifest_record(
        training_run_id=run_record.training_run_id, dataset_manifest_id=dataset_manifest.dataset_id
    )
    initial_event = _initial_event(model_id=manifest_record.model_id)
    calibration_record = CalibrationResultRecord(
        calibration_result_id=uuid4(),
        model_id=manifest_record.model_id,
        method="none",
        sample_count=6,
        positive_count=3,
        negative_count=3,
        scenario_count=6,
        gate_passed=False,
        brier_before=0.2,
        brier_after=None,
        ece_before=0.1,
        ece_after=None,
        calibration_bins_before=[],
        calibration_bins_after=None,
        warnings=[],
        created_at=_SAMPLE_TIME,
    )
    artifact_record = ModelArtifactRecord(
        artifact_id=uuid4(),
        model_id=manifest_record.model_id,
        format="logreg_json_v1",
        relative_path=f"{manifest_record.model_id}/model.json",
        checksum="checksum",
        size_bytes=10,
        created_at=_SAMPLE_TIME,
    )

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.training_runs.add(run_record)
        await bundle.hyperparameter_trials.add_many([trial_record])
        await bundle.model_manifests.add(manifest_record, initial_event=initial_event)
        await bundle.calibration_results.add(calibration_record)
        await bundle.model_artifacts.add(artifact_record)

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        assert await bundle.training_runs.get(run_record.training_run_id) == run_record
        assert await bundle.model_manifests.get(manifest_record.model_id) == manifest_record
        model_id = manifest_record.model_id
        stored_calibration = await bundle.calibration_results.get_for_model(model_id)
        assert stored_calibration == calibration_record
        stored_artifact = await bundle.model_artifacts.get_for_model(manifest_record.model_id)
        assert stored_artifact == artifact_record
        trials = await bundle.hyperparameter_trials.list_for_run(run_record.training_run_id)
        assert [t.trial_id for t in trials] == [trial_record.trial_id]
        projection = await bundle.model_manifests.get_lifecycle_projection(manifest_record.model_id)
        assert projection.current_status == ModelLifecycleState.TRAINED


async def test_model_manifest_add_is_atomic_across_its_two_inserts(
    migrated_database: MigratedDatabase,
) -> None:
    """Forces the initial-event insert to fail (a colliding event_id
    pre-seeded in a prior, already-committed transaction) and confirms the
    manifest row from the failing attempt was never committed either."""
    dataset_manifest = await _seed_manifest(migrated_database)
    run_record = _training_run_record(dataset_manifest_id=dataset_manifest.dataset_id)
    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.training_runs.add(run_record)

    colliding_event_id = uuid4()
    other_manifest = _model_manifest_record(
        training_run_id=run_record.training_run_id, dataset_manifest_id=dataset_manifest.dataset_id
    )
    other_initial_event = _initial_event(
        model_id=other_manifest.model_id, event_id=colliding_event_id
    )
    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.model_manifests.add(other_manifest, initial_event=other_initial_event)

    failing_manifest = _model_manifest_record(
        training_run_id=run_record.training_run_id, dataset_manifest_id=dataset_manifest.dataset_id
    )
    failing_event = _initial_event(model_id=failing_manifest.model_id, event_id=colliding_event_id)

    with pytest.raises(DuplicateIdentifierError):
        async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.model_manifests.add(failing_manifest, initial_event=failing_event)

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(RecordNotFoundError):
            await bundle.model_manifests.get(failing_manifest.model_id)


async def test_apply_lifecycle_transition_is_atomic_across_update_and_insert(
    migrated_database: MigratedDatabase,
) -> None:
    """Pre-seeds a phantom ``model_lifecycle_events`` row for
    ``(model_id, state_version=1)`` directly (bypassing the repository, and
    deliberately leaving ``model_manifests.state_version`` at its real
    value ``0``) so that a subsequent, otherwise-legitimate
    ``apply_lifecycle_transition(expected_state_version=0, ...)`` call
    passes its optimistic-concurrency check and genuinely executes the
    ``UPDATE`` (advancing ``state_version`` to ``1`` in this transaction),
    but then fails on the event ``INSERT`` (colliding with the phantom
    row's unique ``(model_id, state_version)``). If the two writes were
    not atomic, the ``UPDATE`` would survive; this test confirms it does
    not -- the projection is still exactly ``state_version=0`` afterward.
    """
    dataset_manifest = await _seed_manifest(migrated_database)
    run_record = _training_run_record(dataset_manifest_id=dataset_manifest.dataset_id)
    manifest_record = _model_manifest_record(
        training_run_id=run_record.training_run_id, dataset_manifest_id=dataset_manifest.dataset_id
    )
    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.training_runs.add(run_record)
        await bundle.model_manifests.add(
            manifest_record, initial_event=_initial_event(model_id=manifest_record.model_id)
        )

    async with migrated_database.engine.connect() as conn:
        await conn.execute(
            insert(model_lifecycle_events).values(
                event_id=uuid4(),
                model_id=manifest_record.model_id,
                previous_state="trained",
                new_state="evaluated",
                occurred_at=_SAMPLE_TIME,
                actor="phantom",
                actor_type="service",
                rationale="pre-existing row for state_version=1, projection deliberately left at 0",
                state_version=1,
                lifecycle_schema_version="lifecycle-v1",
            )
        )
        await conn.commit()

    with pytest.raises(ConcurrentLifecycleModificationError):
        async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.model_manifests.apply_lifecycle_transition(
                manifest_record.model_id,
                expected_state_version=0,
                event=ModelLifecycleEventRecord(
                    event_id=uuid4(),
                    model_id=manifest_record.model_id,
                    previous_state=ModelLifecycleState.TRAINED,
                    new_state=ModelLifecycleState.EVALUATED,
                    occurred_at=_SAMPLE_TIME,
                    actor="tester",
                    actor_type="service",
                    rationale="this insert must collide with the phantom row",
                    state_version=1,
                    lifecycle_schema_version="lifecycle-v1",
                ),
            )

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        projection = await bundle.model_manifests.get_lifecycle_projection(manifest_record.model_id)
        # The UPDATE genuinely ran (expected_state_version=0 matched at the
        # time) but must have been rolled back together with the failed
        # INSERT -- state_version is still 0, not left dangling at 1.
        assert projection.current_status == ModelLifecycleState.TRAINED
        assert projection.state_version == 0


async def test_second_approval_for_same_contract_rejected_leaves_no_partial_state(
    migrated_database: MigratedDatabase,
) -> None:
    """Postgres-specific: the database-enforced single-approved-model-per-
    contract invariant (a partial unique index) genuinely aborts the
    transaction attempting the conflicting approval, so this uses a fresh
    ``TrainingPostgresUnitOfWork`` per step (never reading within the same
    transaction that raised) -- unlike ``tests/contract/
    test_training_repositories.py``'s pooled, never-committed session,
    which cannot survive a real server-side IntegrityError to do a
    post-failure read.
    """
    dataset_manifest = await _seed_manifest(migrated_database)
    run_record = _training_run_record(dataset_manifest_id=dataset_manifest.dataset_id)
    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.training_runs.add(run_record)

    first_manifest = _model_manifest_record(
        training_run_id=run_record.training_run_id, dataset_manifest_id=dataset_manifest.dataset_id
    )
    second_manifest = _model_manifest_record(
        training_run_id=run_record.training_run_id, dataset_manifest_id=dataset_manifest.dataset_id
    )
    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.model_manifests.add(
            first_manifest, initial_event=_initial_event(model_id=first_manifest.model_id)
        )
        await bundle.model_manifests.add(
            second_manifest, initial_event=_initial_event(model_id=second_manifest.model_id)
        )

    await _advance_to_candidate(migrated_database, first_manifest.model_id)
    await _advance_to_candidate(migrated_database, second_manifest.model_id)
    await _approve(migrated_database, first_manifest.model_id)

    with pytest.raises(ApprovedModelConflictError):
        await _approve(migrated_database, second_manifest.model_id)

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        first_projection = await bundle.model_manifests.get_lifecycle_projection(
            first_manifest.model_id
        )
        second_projection = await bundle.model_manifests.get_lifecycle_projection(
            second_manifest.model_id
        )
        assert (
            first_projection.current_status == ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION
        )
        # The rejected attempt left `second` exactly at CANDIDATE
        # (state_version=1) -- no partial projection advance and no
        # lifecycle event recorded for the failed approval.
        assert second_projection.current_status == ModelLifecycleState.CANDIDATE
        assert second_projection.state_version == 1

        second_events = await bundle.model_lifecycle_events.list_for_model(
            second_manifest.model_id
        )
        assert [e.state_version for e in second_events] == [0, 1]
        assert all(
            e.new_state != ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION
            for e in second_events
        )


async def test_record_evaluation_is_atomic_across_update_and_insert(
    migrated_database: MigratedDatabase,
) -> None:
    """Same technique as ``test_apply_lifecycle_transition_is_atomic_across_
    update_and_insert`` above, applied to ``record_evaluation``: a phantom
    ``model_lifecycle_events`` row for ``(model_id, state_version=1)`` is
    pre-seeded directly, so the real call's ``UPDATE`` (setting
    ``evaluation_linkage`` and advancing to ``EVALUATED``) genuinely runs
    before its event ``INSERT`` collides -- confirming both are rolled back
    together, not just the insert."""
    dataset_manifest = await _seed_manifest(migrated_database)
    benchmark_run_id = await _seed_benchmark_run(migrated_database, dataset_manifest.dataset_id)
    run_record = _training_run_record(dataset_manifest_id=dataset_manifest.dataset_id)
    manifest_record = _model_manifest_record(
        training_run_id=run_record.training_run_id, dataset_manifest_id=dataset_manifest.dataset_id
    )
    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.training_runs.add(run_record)
        await bundle.model_manifests.add(
            manifest_record, initial_event=_initial_event(model_id=manifest_record.model_id)
        )

    async with migrated_database.engine.connect() as conn:
        await conn.execute(
            insert(model_lifecycle_events).values(
                event_id=uuid4(),
                model_id=manifest_record.model_id,
                previous_state="trained",
                new_state="evaluated",
                occurred_at=_SAMPLE_TIME,
                actor="phantom",
                actor_type="service",
                rationale="pre-existing row for state_version=1, projection deliberately left at 0",
                state_version=1,
                lifecycle_schema_version="lifecycle-v1",
            )
        )
        await conn.commit()

    with pytest.raises(ConcurrentLifecycleModificationError):
        async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.model_manifests.record_evaluation(
                manifest_record.model_id,
                benchmark_run_id,
                expected_state_version=0,
                lifecycle_event=ModelLifecycleEventRecord(
                    event_id=uuid4(),
                    model_id=manifest_record.model_id,
                    previous_state=ModelLifecycleState.TRAINED,
                    new_state=ModelLifecycleState.EVALUATED,
                    occurred_at=_SAMPLE_TIME,
                    actor="tester",
                    actor_type="service",
                    rationale="this insert must collide with the phantom row",
                    state_version=1,
                    lifecycle_schema_version="lifecycle-v1",
                ),
            )

    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        manifest = await bundle.model_manifests.get(manifest_record.model_id)
        # The evaluation_linkage UPDATE genuinely ran but must have been
        # rolled back together with the failed event INSERT.
        assert manifest.evaluation_linkage is None
        projection = await bundle.model_manifests.get_lifecycle_projection(manifest_record.model_id)
        assert projection.current_status == ModelLifecycleState.TRAINED
        assert projection.state_version == 0
