"""Repository-contract tests for the six Phase 4B training/model-governance
repositories (ADR-0012).

Written against the ``training_bundle`` fixture (never a concrete adapter
class directly), mirroring ``test_evaluation_repositories.py``'s shape:
add/get round-trips, ``RecordNotFoundError``/``DuplicateIdentifierError`` on
the documented error paths, the documented total order every ``list``/
``list_for_run``/``list_for_model`` call must produce, and returned-object
isolation from the underlying store.

``training_runs.dataset_manifest_id``/``model_manifests.dataset_manifest_id``
are real, NOT NULL foreign keys, so every test that inserts either table
uses ``TRAINING_TEST_DATASET_MANIFEST_ID`` from ``conftest.py`` -- already
pre-seeded as a real ``dataset_manifests`` row in every pooled Postgres
database (see that fixture's docstring); the in-memory adapter does not
enforce this FK at all, so the same fixed id works identically for both
parametrizations.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.adapters.memory_training import build_in_memory_training_repository_bundle
from app.repositories.errors import (
    ApprovedModelConflictError,
    ConcurrentLifecycleModificationError,
    DuplicateIdentifierError,
    EvaluationLinkageConflictError,
    InvalidLifecycleEventError,
    RecordNotFoundError,
)
from app.repositories.training_bundle import TrainingRepositoryBundle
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
from tests.contract.conftest import (
    TRAINING_TEST_BENCHMARK_RUN_ID,
    TRAINING_TEST_DATASET_MANIFEST_ID,
)

_SAMPLE_TIME = datetime(2026, 1, 1, tzinfo=UTC)
_DISCLOSURE = "Synthetic benchmark environment only; see ADR-0012."


def _make_training_run_record(
    *, training_run_id: UUID | None = None, created_at: datetime = _SAMPLE_TIME
) -> TrainingRunRecord:
    return TrainingRunRecord(
        training_run_id=training_run_id if training_run_id is not None else uuid4(),
        dataset_manifest_id=TRAINING_TEST_DATASET_MANIFEST_ID,
        feature_set_version="featureset-2026.1",
        label_definition_version="labeldef-2026.1",
        algorithm_id="logistic_regression",
        algorithm_version="logreg-2026.1",
        training_config_version="trainconfig-2026.1",
        training_config={"seed": 0},
        seed=0,
        validation_subsplit_counts={
            "validation_tune": 10,
            "validation_calibration": 6,
            "validation_policy": 4,
        },
        preprocessing_spec={"feature_set_version": "featureset-2026.1"},
        selected_hyperparameters={"C": 1.0, "class_weight": None},
        coef=[0.1, -0.2],
        intercept=0.05,
        warnings=[],
        environment={},
        disclosure=_DISCLOSURE,
        created_at=created_at,
    )


def _make_hyperparameter_trial_record(
    *,
    training_run_id: UUID,
    candidate_index: int,
    trial_id: UUID | None = None,
    is_selected: bool = False,
    created_at: datetime = _SAMPLE_TIME,
) -> HyperparameterTrialRecord:
    return HyperparameterTrialRecord(
        trial_id=trial_id if trial_id is not None else uuid4(),
        training_run_id=training_run_id,
        candidate_index=candidate_index,
        hyperparameters={"C": 1.0, "class_weight": None},
        pr_auc=0.75,
        pr_auc_undefined_reason=None,
        is_selected=is_selected,
        created_at=created_at,
    )


def _make_calibration_result_record(
    *,
    model_id: UUID,
    calibration_result_id: UUID | None = None,
    created_at: datetime = _SAMPLE_TIME,
) -> CalibrationResultRecord:
    return CalibrationResultRecord(
        calibration_result_id=(
            calibration_result_id if calibration_result_id is not None else uuid4()
        ),
        model_id=model_id,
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
        created_at=created_at,
    )


def _make_model_card() -> ModelCard:
    return ModelCard(
        intended_use="Synthetic decision-support demonstration only.",
        limitations="Trained on synthetic data; not validated against real-world outcomes.",
        synthetic_only_statement="This model is trained and evaluated on synthetic data only.",
        no_real_world_validity_statement=(
            "Performance here does not establish real-world or military effectiveness."
        ),
    )


def _make_model_manifest_record(
    *,
    training_run_id: UUID,
    model_id: UUID | None = None,
    evaluation_linkage: UUID | None = None,
    created_at: datetime = _SAMPLE_TIME,
    feature_set_version: str = "featureset-2026.1",
    label_definition_version: str = "labeldef-2026.1",
) -> ModelManifestRecord:
    return ModelManifestRecord(
        model_id=model_id if model_id is not None else uuid4(),
        training_run_id=training_run_id,
        dataset_manifest_id=TRAINING_TEST_DATASET_MANIFEST_ID,
        dataset_checksum="deadbeef",
        feature_set_version=feature_set_version,
        label_definition_version=label_definition_version,
        algorithm_id="logistic_regression",
        algorithm_version="logreg-2026.1",
        decision_policy_version="logreg-2026.1+threshold-v1",
        hyperparameters={"C": 1.0, "class_weight": None},
        calibration_method="none",
        threshold=0.62,
        threshold_objective="max_f1",
        threshold_candidate_sweep=[],
        abstention_config={"margin_epsilon": 0.05},
        artifact_id=uuid4(),
        artifact_format="logreg_json_v1",
        artifact_checksum="cafebabe",
        evaluation_linkage=evaluation_linkage,
        model_card=_make_model_card(),
        created_at=created_at,
        created_by="test-fixture",
        disclosure=_DISCLOSURE,
    )


def _make_initial_event(
    *, model_id: UUID, occurred_at: datetime = _SAMPLE_TIME
) -> ModelLifecycleEventRecord:
    return ModelLifecycleEventRecord(
        event_id=uuid4(),
        model_id=model_id,
        previous_state=None,
        new_state=ModelLifecycleState.TRAINED,
        occurred_at=occurred_at,
        actor="test-fixture",
        actor_type="service",
        rationale="initial training run",
        state_version=0,
        lifecycle_schema_version="lifecycle-v1",
    )


def _make_transition_event(
    *,
    model_id: UUID,
    new_state: ModelLifecycleState,
    state_version: int,
    previous_state: ModelLifecycleState | None = None,
    occurred_at: datetime = _SAMPLE_TIME,
) -> ModelLifecycleEventRecord:
    return ModelLifecycleEventRecord(
        event_id=uuid4(),
        model_id=model_id,
        previous_state=previous_state,
        new_state=new_state,
        occurred_at=occurred_at,
        actor="test-actor",
        actor_type="human",
        rationale="test transition",
        state_version=state_version,
        lifecycle_schema_version="lifecycle-v1",
    )


def _make_model_artifact_record(
    *, model_id: UUID, artifact_id: UUID | None = None, created_at: datetime = _SAMPLE_TIME
) -> ModelArtifactRecord:
    return ModelArtifactRecord(
        artifact_id=artifact_id if artifact_id is not None else uuid4(),
        model_id=model_id,
        format="logreg_json_v1",
        relative_path=f"{model_id}/model.json",
        checksum="cafebabe",
        size_bytes=256,
        created_at=created_at,
    )


async def _seed_training_run(
    bundle: TrainingRepositoryBundle, **overrides: object
) -> TrainingRunRecord:
    record = _make_training_run_record(**overrides)  # type: ignore[arg-type]
    await bundle.training_runs.add(record)
    return record


async def _seed_model_manifest(
    bundle: TrainingRepositoryBundle, *, training_run_id: UUID, **overrides: object
) -> ModelManifestRecord:
    record = _make_model_manifest_record(
        training_run_id=training_run_id,
        **overrides,  # type: ignore[arg-type]
    )
    initial_event = _make_initial_event(model_id=record.model_id)
    await bundle.model_manifests.add(record, initial_event=initial_event)
    return record


# --- TrainingRunRepository ---------------------------------------------------


async def test_training_run_add_and_get_round_trip(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    record = await _seed_training_run(training_bundle)
    stored = await training_bundle.training_runs.get(record.training_run_id)
    assert stored == record


async def test_training_run_get_missing_raises(training_bundle: TrainingRepositoryBundle) -> None:
    with pytest.raises(RecordNotFoundError):
        await training_bundle.training_runs.get(uuid4())


async def test_training_run_add_duplicate_raises(training_bundle: TrainingRepositoryBundle) -> None:
    record = await _seed_training_run(training_bundle)
    with pytest.raises(DuplicateIdentifierError):
        await training_bundle.training_runs.add(record)


async def test_training_run_list_is_ordered_by_created_at_then_id(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    earlier = await _seed_training_run(training_bundle, created_at=_SAMPLE_TIME)
    later = await _seed_training_run(
        training_bundle, created_at=_SAMPLE_TIME.replace(year=2027)
    )
    listed = await training_bundle.training_runs.list()
    ids = [record.training_run_id for record in listed]
    assert ids.index(earlier.training_run_id) < ids.index(later.training_run_id)


async def test_training_run_get_returns_isolated_copy(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    record = await _seed_training_run(training_bundle)
    stored = await training_bundle.training_runs.get(record.training_run_id)
    assert stored is not record


# --- HyperparameterTrialRepository -------------------------------------------


async def test_hyperparameter_trials_add_many_and_list_ordered_by_candidate_index(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    trials = [
        _make_hyperparameter_trial_record(training_run_id=run.training_run_id, candidate_index=2),
        _make_hyperparameter_trial_record(training_run_id=run.training_run_id, candidate_index=0),
        _make_hyperparameter_trial_record(training_run_id=run.training_run_id, candidate_index=1),
    ]
    await training_bundle.hyperparameter_trials.add_many(trials)

    listed = await training_bundle.hyperparameter_trials.list_for_run(run.training_run_id)
    assert [trial.candidate_index for trial in listed] == [0, 1, 2]


async def test_hyperparameter_trials_add_many_empty_batch_is_noop(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    await training_bundle.hyperparameter_trials.add_many([])


async def test_hyperparameter_trials_list_for_unknown_run_returns_empty(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    assert await training_bundle.hyperparameter_trials.list_for_run(uuid4()) == []


async def test_hyperparameter_trials_add_many_batch_collision_rejected(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    existing = _make_hyperparameter_trial_record(
        training_run_id=run.training_run_id, candidate_index=0
    )
    await training_bundle.hyperparameter_trials.add_many([existing])

    colliding_batch = [
        _make_hyperparameter_trial_record(
            training_run_id=run.training_run_id, candidate_index=1, trial_id=existing.trial_id
        )
    ]
    with pytest.raises(DuplicateIdentifierError):
        await training_bundle.hyperparameter_trials.add_many(colliding_batch)


# --- CalibrationResultRepository ---------------------------------------------


async def test_calibration_result_add_and_get_for_model_round_trip(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)
    record = _make_calibration_result_record(model_id=manifest.model_id)
    await training_bundle.calibration_results.add(record)

    stored = await training_bundle.calibration_results.get_for_model(manifest.model_id)
    assert stored == record


async def test_calibration_result_get_for_model_missing_raises(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await training_bundle.calibration_results.get_for_model(uuid4())


async def test_calibration_result_duplicate_model_id_rejected(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)
    await training_bundle.calibration_results.add(
        _make_calibration_result_record(model_id=manifest.model_id)
    )
    with pytest.raises(DuplicateIdentifierError):
        await training_bundle.calibration_results.add(
            _make_calibration_result_record(model_id=manifest.model_id)
        )


# --- ModelArtifactRepository --------------------------------------------------


async def test_model_artifact_add_and_get_round_trip(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)
    record = _make_model_artifact_record(model_id=manifest.model_id)
    await training_bundle.model_artifacts.add(record)

    by_id = await training_bundle.model_artifacts.get(record.artifact_id)
    by_model = await training_bundle.model_artifacts.get_for_model(manifest.model_id)
    assert by_id == record
    assert by_model == record


async def test_model_artifact_get_missing_raises(training_bundle: TrainingRepositoryBundle) -> None:
    with pytest.raises(RecordNotFoundError):
        await training_bundle.model_artifacts.get(uuid4())


async def test_model_artifact_get_for_model_missing_raises(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await training_bundle.model_artifacts.get_for_model(uuid4())


async def test_model_artifact_duplicate_model_id_rejected(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)
    await training_bundle.model_artifacts.add(
        _make_model_artifact_record(model_id=manifest.model_id)
    )
    with pytest.raises(DuplicateIdentifierError):
        await training_bundle.model_artifacts.add(
            _make_model_artifact_record(model_id=manifest.model_id)
        )


# --- ModelManifestRepository: add / get / list -------------------------------


async def test_model_manifest_add_and_get_round_trip(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)
    stored = await training_bundle.model_manifests.get(manifest.model_id)
    assert stored == manifest


async def test_model_manifest_get_missing_raises(training_bundle: TrainingRepositoryBundle) -> None:
    with pytest.raises(RecordNotFoundError):
        await training_bundle.model_manifests.get(uuid4())


async def test_model_manifest_add_duplicate_raises(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)
    initial_event = _make_initial_event(model_id=manifest.model_id)
    with pytest.raises(DuplicateIdentifierError):
        await training_bundle.model_manifests.add(manifest, initial_event=initial_event)


async def test_model_manifest_list_is_ordered_by_created_at_then_id(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    earlier = await _seed_model_manifest(
        training_bundle, training_run_id=run.training_run_id, created_at=_SAMPLE_TIME
    )
    later = await _seed_model_manifest(
        training_bundle,
        training_run_id=run.training_run_id,
        created_at=_SAMPLE_TIME.replace(year=2027),
    )
    listed = await training_bundle.model_manifests.list()
    ids = [record.model_id for record in listed]
    assert ids.index(earlier.model_id) < ids.index(later.model_id)


@pytest.mark.parametrize(
    "build_bad_event",
    [
        lambda model_id: _make_initial_event(model_id=uuid4()),  # mismatched model_id
        lambda model_id: ModelLifecycleEventRecord(
            event_id=uuid4(),
            model_id=model_id,
            previous_state=ModelLifecycleState.TRAINED,  # must be None for the initial event
            new_state=ModelLifecycleState.TRAINED,
            occurred_at=_SAMPLE_TIME,
            actor="test",
            actor_type="service",
            rationale="bad",
            state_version=0,
            lifecycle_schema_version="lifecycle-v1",
        ),
        lambda model_id: ModelLifecycleEventRecord(
            event_id=uuid4(),
            model_id=model_id,
            previous_state=None,
            new_state=ModelLifecycleState.EVALUATED,  # must be TRAINED for the initial event
            occurred_at=_SAMPLE_TIME,
            actor="test",
            actor_type="service",
            rationale="bad",
            state_version=0,
            lifecycle_schema_version="lifecycle-v1",
        ),
        lambda model_id: ModelLifecycleEventRecord(
            event_id=uuid4(),
            model_id=model_id,
            previous_state=None,
            new_state=ModelLifecycleState.TRAINED,
            occurred_at=_SAMPLE_TIME,
            actor="test",
            actor_type="service",
            rationale="bad",
            state_version=1,  # must be 0 for the initial event
            lifecycle_schema_version="lifecycle-v1",
        ),
    ],
    ids=[
        "mismatched_model_id",
        "non_null_previous_state",
        "wrong_new_state",
        "wrong_state_version",
    ],
)
async def test_model_manifest_add_rejects_malformed_initial_event(
    training_bundle: TrainingRepositoryBundle, build_bad_event: object
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = _make_model_manifest_record(training_run_id=run.training_run_id)
    bad_event = build_bad_event(manifest.model_id)  # type: ignore[operator]
    with pytest.raises(InvalidLifecycleEventError):
        await training_bundle.model_manifests.add(manifest, initial_event=bad_event)


# --- ModelManifestRepository: lifecycle projection / transitions ------------


async def test_initial_lifecycle_projection_is_trained_state_version_zero(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)
    projection = await training_bundle.model_manifests.get_lifecycle_projection(manifest.model_id)
    assert projection.current_status == ModelLifecycleState.TRAINED
    assert projection.state_version == 0


async def test_get_lifecycle_projection_missing_raises(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await training_bundle.model_manifests.get_lifecycle_projection(uuid4())


async def test_apply_lifecycle_transition_updates_projection_and_appends_event(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)

    event = _make_transition_event(
        model_id=manifest.model_id,
        previous_state=ModelLifecycleState.TRAINED,
        new_state=ModelLifecycleState.EVALUATED,
        state_version=1,
    )
    projection = await training_bundle.model_manifests.apply_lifecycle_transition(
        manifest.model_id, expected_state_version=0, event=event
    )
    assert projection.current_status == ModelLifecycleState.EVALUATED
    assert projection.state_version == 1

    reread = await training_bundle.model_manifests.get_lifecycle_projection(manifest.model_id)
    assert reread == projection

    events = await training_bundle.model_lifecycle_events.list_for_model(manifest.model_id)
    assert [e.state_version for e in events] == [0, 1]
    assert events[1].new_state == ModelLifecycleState.EVALUATED


async def test_apply_lifecycle_transition_missing_model_raises_not_found(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    model_id = uuid4()
    event = _make_transition_event(
        model_id=model_id, new_state=ModelLifecycleState.EVALUATED, state_version=1
    )
    with pytest.raises(RecordNotFoundError):
        await training_bundle.model_manifests.apply_lifecycle_transition(
            model_id, expected_state_version=0, event=event
        )


async def test_apply_lifecycle_transition_stale_expected_version_raises_conflict(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)

    first_event = _make_transition_event(
        model_id=manifest.model_id, new_state=ModelLifecycleState.EVALUATED, state_version=1
    )
    await training_bundle.model_manifests.apply_lifecycle_transition(
        manifest.model_id, expected_state_version=0, event=first_event
    )

    # Retrying with the now-stale expected_state_version=0 must be rejected --
    # the model has already moved to state_version=1.
    stale_event = _make_transition_event(
        model_id=manifest.model_id, new_state=ModelLifecycleState.CANDIDATE, state_version=1
    )
    with pytest.raises(ConcurrentLifecycleModificationError):
        await training_bundle.model_manifests.apply_lifecycle_transition(
            manifest.model_id, expected_state_version=0, event=stale_event
        )


async def test_apply_lifecycle_transition_rejects_version_gap(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)

    gapped_event = _make_transition_event(
        model_id=manifest.model_id,
        new_state=ModelLifecycleState.EVALUATED,
        state_version=2,  # must be expected_state_version + 1 == 1
    )
    with pytest.raises(InvalidLifecycleEventError):
        await training_bundle.model_manifests.apply_lifecycle_transition(
            manifest.model_id, expected_state_version=0, event=gapped_event
        )


async def test_apply_lifecycle_transition_rejects_mismatched_model_id(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)

    mismatched_event = _make_transition_event(
        model_id=uuid4(), new_state=ModelLifecycleState.EVALUATED, state_version=1
    )
    with pytest.raises(InvalidLifecycleEventError):
        await training_bundle.model_manifests.apply_lifecycle_transition(
            manifest.model_id, expected_state_version=0, event=mismatched_event
        )


async def test_full_approve_reject_retire_style_lifecycle_replay_reconstructs_projection(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    """Approve-then-retire persistence round trip: replaying every
    ``model_lifecycle_events`` row for the model (folded in ``state_version``
    order) must reconstruct exactly the stored projection at every step."""
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)
    model_id = manifest.model_id

    transitions = [
        (ModelLifecycleState.TRAINED, ModelLifecycleState.EVALUATED, 1),
        (ModelLifecycleState.EVALUATED, ModelLifecycleState.CANDIDATE, 2),
        (ModelLifecycleState.CANDIDATE, ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION, 3),
        (ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION, ModelLifecycleState.RETIRED, 4),
    ]
    for previous_state, new_state, state_version in transitions:
        event = _make_transition_event(
            model_id=model_id,
            previous_state=previous_state,
            new_state=new_state,
            state_version=state_version,
        )
        await training_bundle.model_manifests.apply_lifecycle_transition(
            model_id, expected_state_version=state_version - 1, event=event
        )

    final_projection = await training_bundle.model_manifests.get_lifecycle_projection(model_id)
    assert final_projection.current_status == ModelLifecycleState.RETIRED
    assert final_projection.state_version == 4

    events = await training_bundle.model_lifecycle_events.list_for_model(model_id)
    assert [e.state_version for e in events] == [0, 1, 2, 3, 4]

    # Replay: fold previous_state -> new_state in state_version order and
    # confirm it reconstructs exactly the stored projection.
    replayed_status = events[0].new_state
    for event in events[1:]:
        assert event.previous_state == replayed_status
        replayed_status = event.new_state
    assert replayed_status == final_projection.current_status


async def test_model_lifecycle_events_list_for_unknown_model_returns_empty(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    assert await training_bundle.model_lifecycle_events.list_for_model(uuid4()) == []


# --- ModelManifestRepository.record_evaluation -------------------------------


def _make_evaluation_event(
    *, model_id: UUID, state_version: int, occurred_at: datetime = _SAMPLE_TIME
) -> ModelLifecycleEventRecord:
    return ModelLifecycleEventRecord(
        event_id=uuid4(),
        model_id=model_id,
        previous_state=ModelLifecycleState.TRAINED,
        new_state=ModelLifecycleState.EVALUATED,
        occurred_at=occurred_at,
        actor="benchmark-runner",
        actor_type="service",
        rationale="test evaluation",
        state_version=state_version,
        lifecycle_schema_version="lifecycle-v1",
    )


async def test_record_evaluation_sets_linkage_and_transitions_to_evaluated(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)

    projection = await training_bundle.model_manifests.record_evaluation(
        manifest.model_id,
        TRAINING_TEST_BENCHMARK_RUN_ID,
        expected_state_version=0,
        lifecycle_event=_make_evaluation_event(model_id=manifest.model_id, state_version=1),
    )

    assert projection.current_status == ModelLifecycleState.EVALUATED
    assert projection.state_version == 1

    stored = await training_bundle.model_manifests.get(manifest.model_id)
    assert stored.evaluation_linkage == TRAINING_TEST_BENCHMARK_RUN_ID

    events = await training_bundle.model_lifecycle_events.list_for_model(manifest.model_id)
    assert [e.state_version for e in events] == [0, 1]
    assert events[1].new_state == ModelLifecycleState.EVALUATED


async def test_record_evaluation_missing_model_raises_not_found(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    model_id = uuid4()
    with pytest.raises(RecordNotFoundError):
        await training_bundle.model_manifests.record_evaluation(
            model_id,
            TRAINING_TEST_BENCHMARK_RUN_ID,
            expected_state_version=0,
            lifecycle_event=_make_evaluation_event(model_id=model_id, state_version=1),
        )


async def test_record_evaluation_stale_expected_version_raises_conflict(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)

    with pytest.raises(ConcurrentLifecycleModificationError):
        await training_bundle.model_manifests.record_evaluation(
            manifest.model_id,
            TRAINING_TEST_BENCHMARK_RUN_ID,
            expected_state_version=5,  # stale -- actual is 0
            lifecycle_event=_make_evaluation_event(model_id=manifest.model_id, state_version=6),
        )


async def test_record_evaluation_rejects_wrong_previous_state(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)
    bad_event = ModelLifecycleEventRecord(
        event_id=uuid4(),
        model_id=manifest.model_id,
        previous_state=ModelLifecycleState.CANDIDATE,  # must be TRAINED
        new_state=ModelLifecycleState.EVALUATED,
        occurred_at=_SAMPLE_TIME,
        actor="benchmark-runner",
        actor_type="service",
        rationale="bad",
        state_version=1,
        lifecycle_schema_version="lifecycle-v1",
    )
    with pytest.raises(InvalidLifecycleEventError):
        await training_bundle.model_manifests.record_evaluation(
            manifest.model_id,
            TRAINING_TEST_BENCHMARK_RUN_ID,
            expected_state_version=0,
            lifecycle_event=bad_event,
        )


async def test_record_evaluation_rejects_existing_evaluation_linkage(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)
    await training_bundle.model_manifests.record_evaluation(
        manifest.model_id,
        TRAINING_TEST_BENCHMARK_RUN_ID,
        expected_state_version=0,
        lifecycle_event=_make_evaluation_event(model_id=manifest.model_id, state_version=1),
    )

    with pytest.raises((EvaluationLinkageConflictError, ConcurrentLifecycleModificationError)):
        await training_bundle.model_manifests.record_evaluation(
            manifest.model_id,
            TRAINING_TEST_BENCHMARK_RUN_ID,
            expected_state_version=1,
            lifecycle_event=_make_evaluation_event(model_id=manifest.model_id, state_version=2),
        )


async def test_record_evaluation_rejects_mismatched_model_id(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)
    mismatched_event = _make_evaluation_event(model_id=uuid4(), state_version=1)
    with pytest.raises(InvalidLifecycleEventError):
        await training_bundle.model_manifests.record_evaluation(
            manifest.model_id,
            TRAINING_TEST_BENCHMARK_RUN_ID,
            expected_state_version=0,
            lifecycle_event=mismatched_event,
        )


async def test_record_evaluation_rejects_version_gap(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_model_manifest(training_bundle, training_run_id=run.training_run_id)
    gapped_event = _make_evaluation_event(model_id=manifest.model_id, state_version=2)
    with pytest.raises(InvalidLifecycleEventError):
        await training_bundle.model_manifests.record_evaluation(
            manifest.model_id,
            TRAINING_TEST_BENCHMARK_RUN_ID,
            expected_state_version=0,
            lifecycle_event=gapped_event,
        )


# --- Single-approved-model-per-contract invariant ----------------------------


async def _seed_candidate_model(
    training_bundle: TrainingRepositoryBundle, training_run_id: UUID, **manifest_overrides: object
) -> ModelManifestRecord:
    """Seeds a model and transitions it TRAINED -> CANDIDATE (state_version
    0 -> 1), the precondition for an approval attempt."""
    manifest = await _seed_model_manifest(
        training_bundle,
        training_run_id=training_run_id,
        **manifest_overrides,
    )
    await training_bundle.model_manifests.apply_lifecycle_transition(
        manifest.model_id,
        expected_state_version=0,
        event=_make_transition_event(
            model_id=manifest.model_id,
            previous_state=ModelLifecycleState.TRAINED,
            new_state=ModelLifecycleState.CANDIDATE,
            state_version=1,
        ),
    )
    return manifest


async def _approve_candidate(
    training_bundle: TrainingRepositoryBundle, model_id: UUID, expected_state_version: int = 1
) -> None:
    await training_bundle.model_manifests.apply_lifecycle_transition(
        model_id,
        expected_state_version=expected_state_version,
        event=_make_transition_event(
            model_id=model_id,
            previous_state=ModelLifecycleState.CANDIDATE,
            new_state=ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION,
            state_version=expected_state_version + 1,
        ),
    )


async def test_first_approval_for_contract_succeeds(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    manifest = await _seed_candidate_model(training_bundle, run.training_run_id)
    await _approve_candidate(training_bundle, manifest.model_id)

    projection = await training_bundle.model_manifests.get_lifecycle_projection(manifest.model_id)
    assert projection.current_status == ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION


async def test_second_approval_for_same_contract_fails(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    first = await _seed_candidate_model(training_bundle, run.training_run_id)
    await _approve_candidate(training_bundle, first.model_id)

    second = await _seed_candidate_model(training_bundle, run.training_run_id)
    with pytest.raises(ApprovedModelConflictError):
        await _approve_candidate(training_bundle, second.model_id)


async def test_models_for_different_contracts_may_both_be_approved(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    first = await _seed_candidate_model(
        training_bundle, run.training_run_id, feature_set_version="featureset-2026.1"
    )
    second = await _seed_candidate_model(
        training_bundle, run.training_run_id, feature_set_version="featureset-2026.2"
    )

    await _approve_candidate(training_bundle, first.model_id)
    await _approve_candidate(training_bundle, second.model_id)

    first_projection = await training_bundle.model_manifests.get_lifecycle_projection(
        first.model_id
    )
    second_projection = await training_bundle.model_manifests.get_lifecycle_projection(
        second.model_id
    )
    assert first_projection.current_status == ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION
    assert second_projection.current_status == ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION


async def test_retiring_approved_model_permits_later_explicit_approval(
    training_bundle: TrainingRepositoryBundle,
) -> None:
    run = await _seed_training_run(training_bundle)
    first = await _seed_candidate_model(training_bundle, run.training_run_id)
    await _approve_candidate(training_bundle, first.model_id)

    await training_bundle.model_manifests.apply_lifecycle_transition(
        first.model_id,
        expected_state_version=2,
        event=_make_transition_event(
            model_id=first.model_id,
            previous_state=ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION,
            new_state=ModelLifecycleState.RETIRED,
            state_version=3,
        ),
    )

    second = await _seed_candidate_model(training_bundle, run.training_run_id)
    await _approve_candidate(training_bundle, second.model_id)

    second_projection = await training_bundle.model_manifests.get_lifecycle_projection(
        second.model_id
    )
    assert second_projection.current_status == ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION


async def test_in_memory_second_approval_attempt_leaves_that_candidate_unadvanced() -> None:
    """In-memory-adapter-specific: after a rejected approval attempt, the
    losing candidate is left exactly at CANDIDATE with no partial
    projection advance and no lifecycle event recorded for the failed
    approval.

    Deliberately constructs its own bundle directly (not the parametrized
    ``training_bundle`` fixture): a genuine server-side unique-violation
    aborts the pooled contract-test session's Postgres transaction, so the
    equivalent Postgres check needs a fresh unit of work per step and lives
    in ``tests/db/test_training_atomicity.py`` instead -- see that test
    module for the full explanation.
    """
    bundle = build_in_memory_training_repository_bundle()
    run = await _seed_training_run(bundle)
    first = await _seed_candidate_model(bundle, run.training_run_id)
    await _approve_candidate(bundle, first.model_id)

    second = await _seed_candidate_model(bundle, run.training_run_id)
    with pytest.raises(ApprovedModelConflictError):
        await _approve_candidate(bundle, second.model_id)

    projection = await bundle.model_manifests.get_lifecycle_projection(second.model_id)
    assert projection.current_status == ModelLifecycleState.CANDIDATE
    assert projection.state_version == 1

    events = await bundle.model_lifecycle_events.list_for_model(second.model_id)
    assert [e.state_version for e in events] == [0, 1]
    assert all(e.new_state != ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION for e in events)
