"""Integration tests exercising the Phase 4B training/model-governance
application services (``app.services.training``) against real in-memory
repository I/O (ADR-0012).

Mirrors ``test_evaluation_services.py``'s in-process composition
convention -- real generated data, no mocks -- exercising the service
*classes* themselves (via ``.execute``), never the pure ``app.training``
functions in isolation (already covered by ``tests/unit/training/``).
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_artifact_store import InMemoryArtifactStore, build_in_memory_artifact_store
from app.adapters.memory_evaluation import (
    InMemoryEvaluationRepositoryBundle,
    build_in_memory_evaluation_repository_bundle,
)
from app.adapters.memory_training import (
    InMemoryTrainingRepositoryBundle,
    build_in_memory_training_repository_bundle,
)
from app.clock import FixedClock
from app.evaluation.benchmark import DatasetChecksumMismatchError
from app.repositories.errors import (
    ApprovedModelConflictError,
    ConcurrentLifecycleModificationError,
    RecordNotFoundError,
)
from app.repositories.interfaces import AuditRepository
from app.repositories.training_records import (
    ModelLifecycleEventRecord,
    ModelLifecycleProjection,
    ModelLifecycleState,
)
from app.schemas.audit import AuditEvent
from app.schemas.enums import AuditAction
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.training import (
    EvaluateTrainedModel,
    GetModelManifest,
    GetTrainingRun,
    ListModelManifests,
    ListTrainingRuns,
    MarkModelCandidate,
    RejectModel,
    RequestModelApproval,
    RetireModel,
    StartTrainingRun,
    TrainingRunResult,
)
from app.services.training_commands import (
    EvaluateTrainedModelCommand,
    MarkModelCandidateCommand,
    RejectModelCommand,
    RequestModelApprovalCommand,
    RetireModelCommand,
    StartTrainingRunCommand,
)
from app.services.training_errors import (
    IllegalLifecycleTransitionError,
    InsufficientTrainingDataError,
    MissingActorOrRationaleError,
)
from app.training.predictor_adapter import TrainedModelPredictorAdapter
from app.training.registry import DEFAULT_TRAINING_CONFIG
from tests.unit.evaluation.factories import make_manifest

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _build_start_training_run(
    eval_bundle: InMemoryEvaluationRepositoryBundle,
    training_bundle: InMemoryTrainingRepositoryBundle,
    artifact_store: InMemoryArtifactStore,
    clock: FixedClock,
) -> StartTrainingRun:
    return StartTrainingRun(
        eval_bundle.dataset_manifests,
        training_bundle.training_runs,
        training_bundle.hyperparameter_trials,
        training_bundle.calibration_results,
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        artifact_store,
        clock,
    )


class _Fixture:
    def __init__(self, scenario_count: int, seed: int) -> None:
        self.eval_bundle = build_in_memory_evaluation_repository_bundle()
        self.training_bundle = build_in_memory_training_repository_bundle()
        self.artifact_store = build_in_memory_artifact_store()
        self.clock = FixedClock(start=START_TIME)
        self.scenario_count = scenario_count
        self.seed = seed

    async def seed_dataset(self, **overrides: object) -> UUID:
        manifest = make_manifest(seed=self.seed, scenario_count=self.scenario_count, **overrides)  # type: ignore[arg-type]
        await self.eval_bundle.dataset_manifests.add(manifest)
        return manifest.dataset_id

    def start_training_run(self) -> StartTrainingRun:
        return _build_start_training_run(
            self.eval_bundle, self.training_bundle, self.artifact_store, self.clock
        )

    async def train(self, dataset_id: UUID) -> TrainingRunResult:
        return await self.start_training_run().execute(
            StartTrainingRunCommand(
                dataset_id=dataset_id, training_config_version=DEFAULT_TRAINING_CONFIG.version
            )
        )


async def _predictor_from_training_result(
    fixture: "_Fixture", result: TrainingRunResult
) -> TrainedModelPredictorAdapter:
    """Reconstructs a ``Predictor`` from a completed training run's own
    persisted, registered artifact via the real ``TrustedArtifactLoader``
    (ADR-0012 Task #7) -- the same checksum/manifest-agreement-verified
    path production code uses, never a hand-rolled reconstruction."""
    loader = TrustedArtifactLoader(
        fixture.training_bundle.model_manifests,
        fixture.training_bundle.model_artifacts,
        fixture.training_bundle.training_runs,
        fixture.artifact_store,
    )
    loaded = await loader.load(result.model_manifest.model_id)
    return loaded.predictor


# --- StartTrainingRun: happy path and validation ----------------------------


async def test_start_training_run_produces_trained_model() -> None:
    fixture = _Fixture(scenario_count=300, seed=11)
    dataset_id = await fixture.seed_dataset()

    result = await fixture.train(dataset_id)

    assert result.model_manifest.algorithm_id == "logistic_regression"
    model_id = result.model_manifest.model_id
    stored_manifest = await fixture.training_bundle.model_manifests.get(model_id)
    assert stored_manifest == result.model_manifest
    projection = await fixture.training_bundle.model_manifests.get_lifecycle_projection(
        result.model_manifest.model_id
    )
    assert projection.current_status == ModelLifecycleState.TRAINED
    assert projection.state_version == 0


async def test_start_training_run_is_deterministic_for_a_fixed_seed_and_config() -> None:
    fixture = _Fixture(scenario_count=300, seed=12)
    dataset_id = await fixture.seed_dataset()

    first = await fixture.train(dataset_id)

    fixture2 = _Fixture(scenario_count=300, seed=12)
    dataset_id_2 = await fixture2.seed_dataset()
    second = await fixture2.train(dataset_id_2)

    assert first.training_run.coef == second.training_run.coef
    assert first.training_run.intercept == second.training_run.intercept
    assert first.model_manifest.threshold == second.model_manifest.threshold


async def test_start_training_run_rejects_dataset_checksum_mismatch() -> None:
    fixture = _Fixture(scenario_count=100, seed=13)
    manifest = make_manifest(seed=13, scenario_count=100)
    tampered = manifest.model_copy(update={"checksum": "not-the-real-checksum"})
    await fixture.eval_bundle.dataset_manifests.add(tampered)

    with pytest.raises(DatasetChecksumMismatchError):
        await fixture.train(tampered.dataset_id)


async def test_start_training_run_rejects_unknown_dataset_id() -> None:
    fixture = _Fixture(scenario_count=100, seed=14)
    with pytest.raises(RecordNotFoundError):
        await fixture.train(uuid4())


async def test_start_training_run_rejects_unknown_training_config_version() -> None:
    from app.training.registry import UnknownTrainingConfigVersionError

    fixture = _Fixture(scenario_count=100, seed=15)
    dataset_id = await fixture.seed_dataset()

    with pytest.raises(UnknownTrainingConfigVersionError):
        await fixture.start_training_run().execute(
            StartTrainingRunCommand(
                dataset_id=dataset_id, training_config_version="not-a-real-version"
            )
        )


async def test_start_training_run_rejects_unknown_feature_set_version() -> None:
    from app.features.registry import UnknownFeatureSetVersionError

    fixture = _Fixture(scenario_count=100, seed=16)
    manifest = make_manifest(seed=16, scenario_count=100)
    bad_manifest = manifest.model_copy(update={"feature_set_version": "not-a-real-feature-set"})
    await fixture.eval_bundle.dataset_manifests.add(bad_manifest)

    with pytest.raises(UnknownFeatureSetVersionError):
        await fixture.train(bad_manifest.dataset_id)


async def test_start_training_run_persists_full_hyperparameter_trial_sweep() -> None:
    fixture = _Fixture(scenario_count=300, seed=17)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)

    trials = await fixture.training_bundle.hyperparameter_trials.list_for_run(
        result.training_run.training_run_id
    )
    assert len(trials) == len(DEFAULT_TRAINING_CONFIG.hyperparameter_grid.candidates)
    assert sum(1 for t in trials if t.is_selected) == 1


async def test_start_training_run_persists_calibration_result_with_fallback_or_gate_pass() -> None:
    """Robust to either calibration outcome (the small-dataset fallback is
    the common case per ADR-0012, but not force-forbidden here) --
    whichever happens, the persisted report and warnings must agree."""
    fixture = _Fixture(scenario_count=300, seed=18)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)

    stored_calibration = await fixture.training_bundle.calibration_results.get_for_model(
        result.model_manifest.model_id
    )
    assert stored_calibration == result.calibration_result
    if stored_calibration.gate_passed:
        assert stored_calibration.method == "sigmoid"
        assert stored_calibration.brier_after is not None
    else:
        assert stored_calibration.method == "none"
        assert stored_calibration.brier_after is None
        warning_codes = {w.code for w in result.training_run.warnings}
        assert "calibration_insufficient_support" in warning_codes


async def test_start_training_run_forces_calibration_fallback_on_a_tiny_dataset() -> None:
    fixture = _Fixture(scenario_count=150, seed=19)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)

    assert result.calibration_result.gate_passed is False
    assert result.calibration_result.method == "none"
    assert any(w.code == "calibration_insufficient_support" for w in result.training_run.warnings)


async def test_start_training_run_persists_threshold_and_abstention_metadata() -> None:
    fixture = _Fixture(scenario_count=300, seed=20)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)

    manifest = result.model_manifest
    assert 0.0 <= manifest.threshold <= 1.0
    assert manifest.threshold_objective == DEFAULT_TRAINING_CONFIG.threshold_config.objective
    assert manifest.threshold_candidate_sweep  # non-empty sweep persisted
    assert manifest.abstention_config == DEFAULT_TRAINING_CONFIG.abstention_config.model_dump(
        mode="json"
    )


async def test_start_training_run_records_validation_subsplit_counts() -> None:
    fixture = _Fixture(scenario_count=300, seed=21)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)

    counts = result.training_run.validation_subsplit_counts
    assert set(counts) == {"validation_tune", "validation_calibration", "validation_policy"}
    assert sum(counts.values()) > 0


async def test_start_training_run_rejects_dataset_with_empty_train_or_validation() -> None:
    from app.evaluation.splitting import SplitConfig

    fixture = _Fixture(scenario_count=10, seed=22)
    # A split config with 0 validation fraction collapses VALIDATION to
    # empty -- InsufficientTrainingDataError must be raised, not a crash
    # deeper in preprocessing/hyperparameter selection.
    manifest = make_manifest(
        seed=22,
        scenario_count=10,
        split_config=SplitConfig(
            train_fraction=1.0,
            validation_fraction=0.0,
            test_fraction=0.0,
            holdout_fraction=0.0,
            min_positive_per_split=0,
            min_negative_per_split=0,
        ),
    )
    await fixture.eval_bundle.dataset_manifests.add(manifest)

    with pytest.raises(InsufficientTrainingDataError):
        await fixture.train(manifest.dataset_id)


def test_start_training_run_never_reads_test_or_holdout_split() -> None:
    """Structural leakage guard: ``SplitName.TEST``/``SplitName.HOLDOUT``
    never appear anywhere in this service module's source -- the only
    split names it ever filters on are TRAIN and VALIDATION."""
    import inspect

    import app.services.training as training_module

    source = inspect.getsource(training_module)
    assert "SplitName.TEST" not in source
    assert "SplitName.HOLDOUT" not in source


# --- Training-run / model-manifest retrieval ---------------------------------


async def test_get_and_list_training_run() -> None:
    fixture = _Fixture(scenario_count=200, seed=23)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)

    get_training_run = GetTrainingRun(fixture.training_bundle.training_runs)
    list_training_runs = ListTrainingRuns(fixture.training_bundle.training_runs)

    fetched = await get_training_run.execute(result.training_run.training_run_id)
    assert fetched == result.training_run
    listed = await list_training_runs.execute()
    assert [r.training_run_id for r in listed] == [result.training_run.training_run_id]


async def test_get_and_list_model_manifest() -> None:
    fixture = _Fixture(scenario_count=200, seed=24)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)

    get_model_manifest = GetModelManifest(
        fixture.training_bundle.model_manifests, fixture.training_bundle.model_lifecycle_events
    )
    list_model_manifests = ListModelManifests(fixture.training_bundle.model_manifests)

    manifest, projection, history = await get_model_manifest.execute(result.model_manifest.model_id)
    assert manifest == result.model_manifest
    assert projection.current_status == ModelLifecycleState.TRAINED
    assert [e.state_version for e in history] == [0]

    listed = await list_model_manifests.execute()
    assert [m.model_id for m in listed] == [result.model_manifest.model_id]


async def test_get_model_manifest_missing_raises() -> None:
    fixture = _Fixture(scenario_count=50, seed=25)
    get_model_manifest = GetModelManifest(
        fixture.training_bundle.model_manifests, fixture.training_bundle.model_lifecycle_events
    )
    with pytest.raises(RecordNotFoundError):
        await get_model_manifest.execute(uuid4())


# --- EvaluateTrainedModel -----------------------------------------------------


async def test_evaluate_trained_model_transitions_to_evaluated_and_links_benchmark() -> None:
    fixture = _Fixture(scenario_count=300, seed=26)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)

    predictor = await _predictor_from_training_result(fixture, result)
    evaluate = EvaluateTrainedModel(
        fixture.training_bundle.model_manifests,
        fixture.eval_bundle.dataset_manifests,
        fixture.eval_bundle.benchmark_runs,
        fixture.eval_bundle.metric_results,
        fixture.eval_bundle.predictions,
        predictor,
        fixture.clock,
    )

    benchmark_result = await evaluate.execute(
        EvaluateTrainedModelCommand(model_id=result.model_manifest.model_id)
    )
    assert benchmark_result.status == "completed"

    manifest = await fixture.training_bundle.model_manifests.get(result.model_manifest.model_id)
    projection = await fixture.training_bundle.model_manifests.get_lifecycle_projection(
        result.model_manifest.model_id
    )
    assert projection.current_status == ModelLifecycleState.EVALUATED
    assert manifest.evaluation_linkage is not None

    stored_run = await fixture.eval_bundle.benchmark_runs.get(manifest.evaluation_linkage)
    assert stored_run.dataset_id == dataset_id


async def test_evaluate_trained_model_requires_trained_status() -> None:
    fixture = _Fixture(scenario_count=200, seed=27)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)
    predictor = await _predictor_from_training_result(fixture, result)
    evaluate = EvaluateTrainedModel(
        fixture.training_bundle.model_manifests,
        fixture.eval_bundle.dataset_manifests,
        fixture.eval_bundle.benchmark_runs,
        fixture.eval_bundle.metric_results,
        fixture.eval_bundle.predictions,
        predictor,
        fixture.clock,
    )
    command = EvaluateTrainedModelCommand(model_id=result.model_manifest.model_id)
    await evaluate.execute(command)  # first evaluation succeeds, -> EVALUATED

    with pytest.raises(IllegalLifecycleTransitionError):
        await evaluate.execute(command)  # already EVALUATED, not TRAINED


async def test_evaluate_trained_model_missing_model_raises() -> None:
    fixture = _Fixture(scenario_count=50, seed=28)

    class _StubPredictor:
        predictor_name = "stub"
        predictor_version = "stub-1"

        def predict(self, input: object) -> object:
            raise AssertionError("should never be called")

    evaluate = EvaluateTrainedModel(
        fixture.training_bundle.model_manifests,
        fixture.eval_bundle.dataset_manifests,
        fixture.eval_bundle.benchmark_runs,
        fixture.eval_bundle.metric_results,
        fixture.eval_bundle.predictions,
        _StubPredictor(),  # type: ignore[arg-type]
        fixture.clock,
    )
    with pytest.raises(RecordNotFoundError):
        await evaluate.execute(EvaluateTrainedModelCommand(model_id=uuid4()))


async def test_training_does_not_approve() -> None:
    fixture = _Fixture(scenario_count=200, seed=29)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)
    projection = await fixture.training_bundle.model_manifests.get_lifecycle_projection(
        result.model_manifest.model_id
    )
    assert projection.current_status not in (
        ModelLifecycleState.CANDIDATE,
        ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION,
    )


async def test_evaluation_does_not_approve() -> None:
    fixture = _Fixture(scenario_count=300, seed=30)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)
    predictor = await _predictor_from_training_result(fixture, result)
    evaluate = EvaluateTrainedModel(
        fixture.training_bundle.model_manifests,
        fixture.eval_bundle.dataset_manifests,
        fixture.eval_bundle.benchmark_runs,
        fixture.eval_bundle.metric_results,
        fixture.eval_bundle.predictions,
        predictor,
        fixture.clock,
    )
    await evaluate.execute(EvaluateTrainedModelCommand(model_id=result.model_manifest.model_id))

    projection = await fixture.training_bundle.model_manifests.get_lifecycle_projection(
        result.model_manifest.model_id
    )
    assert projection.current_status == ModelLifecycleState.EVALUATED


# --- Lifecycle services: candidate / approve / reject / retire ---------------


async def _train_and_evaluate(fixture: "_Fixture") -> TrainingRunResult:
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)
    predictor = await _predictor_from_training_result(fixture, result)
    evaluate = EvaluateTrainedModel(
        fixture.training_bundle.model_manifests,
        fixture.eval_bundle.dataset_manifests,
        fixture.eval_bundle.benchmark_runs,
        fixture.eval_bundle.metric_results,
        fixture.eval_bundle.predictions,
        predictor,
        fixture.clock,
    )
    await evaluate.execute(EvaluateTrainedModelCommand(model_id=result.model_manifest.model_id))
    return result


async def test_mark_model_candidate_transitions_from_evaluated() -> None:
    fixture = _Fixture(scenario_count=300, seed=31)
    result = await _train_and_evaluate(fixture)
    mark_candidate = MarkModelCandidate(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )

    projection = await mark_candidate.execute(
        MarkModelCandidateCommand(
            model_id=result.model_manifest.model_id, actor="analyst-1", rationale="looks good"
        )
    )
    assert projection.current_status == ModelLifecycleState.CANDIDATE


async def test_mark_model_candidate_requires_evaluated_precondition() -> None:
    fixture = _Fixture(scenario_count=200, seed=32)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)  # still TRAINED, never evaluated
    mark_candidate = MarkModelCandidate(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )

    with pytest.raises(IllegalLifecycleTransitionError):
        await mark_candidate.execute(
            MarkModelCandidateCommand(
                model_id=result.model_manifest.model_id, actor="analyst-1", rationale="too soon"
            )
        )


async def test_mark_model_candidate_requires_actor_and_rationale() -> None:
    fixture = _Fixture(scenario_count=300, seed=33)
    result = await _train_and_evaluate(fixture)
    mark_candidate = MarkModelCandidate(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )

    model_id = result.model_manifest.model_id
    with pytest.raises(MissingActorOrRationaleError):
        await mark_candidate.execute(
            MarkModelCandidateCommand(model_id=model_id, actor="", rationale="ok")
        )
    with pytest.raises(MissingActorOrRationaleError):
        await mark_candidate.execute(
            MarkModelCandidateCommand(model_id=model_id, actor="analyst-1", rationale="   ")
        )


async def _promote_to_candidate(fixture: "_Fixture", result: TrainingRunResult) -> None:
    mark_candidate = MarkModelCandidate(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )
    await mark_candidate.execute(
        MarkModelCandidateCommand(
            model_id=result.model_manifest.model_id, actor="analyst-1", rationale="promote"
        )
    )


async def test_request_model_approval_succeeds_from_candidate() -> None:
    fixture = _Fixture(scenario_count=300, seed=34)
    result = await _train_and_evaluate(fixture)
    await _promote_to_candidate(fixture, result)

    approve = RequestModelApproval(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )
    projection = await approve.execute(
        RequestModelApprovalCommand(
            model_id=result.model_manifest.model_id,
            actor="approver-1",
            rationale="ready for synthetic eval",
        )
    )
    assert projection.current_status == ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION


async def test_request_model_approval_requires_candidate_precondition() -> None:
    fixture = _Fixture(scenario_count=300, seed=35)
    result = await _train_and_evaluate(fixture)  # EVALUATED, not CANDIDATE
    approve = RequestModelApproval(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )

    with pytest.raises(IllegalLifecycleTransitionError):
        await approve.execute(
            RequestModelApprovalCommand(
                model_id=result.model_manifest.model_id, actor="approver-1", rationale="too soon"
            )
        )


async def test_request_model_approval_conflict_for_same_contract() -> None:
    fixture = _Fixture(scenario_count=300, seed=36)
    first = await _train_and_evaluate(fixture)
    await _promote_to_candidate(fixture, first)
    approve = RequestModelApproval(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )
    await approve.execute(
        RequestModelApprovalCommand(
            model_id=first.model_manifest.model_id, actor="approver-1", rationale="first approval"
        )
    )

    # Second training run against the same dataset/config -- same
    # (feature_set_version, label_definition_version) contract.
    second_dataset_id = await fixture.seed_dataset(dataset_id=uuid4())
    second = await fixture.train(second_dataset_id)
    predictor = await _predictor_from_training_result(fixture, second)
    evaluate = EvaluateTrainedModel(
        fixture.training_bundle.model_manifests,
        fixture.eval_bundle.dataset_manifests,
        fixture.eval_bundle.benchmark_runs,
        fixture.eval_bundle.metric_results,
        fixture.eval_bundle.predictions,
        predictor,
        fixture.clock,
    )
    await evaluate.execute(EvaluateTrainedModelCommand(model_id=second.model_manifest.model_id))
    await _promote_to_candidate(fixture, second)

    with pytest.raises(ApprovedModelConflictError):
        await approve.execute(
            RequestModelApprovalCommand(
                model_id=second.model_manifest.model_id,
                actor="approver-2",
                rationale="second approval",
            )
        )


async def test_reject_model_succeeds_from_candidate() -> None:
    fixture = _Fixture(scenario_count=300, seed=37)
    result = await _train_and_evaluate(fixture)
    await _promote_to_candidate(fixture, result)

    reject = RejectModel(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )
    projection = await reject.execute(
        RejectModelCommand(
            model_id=result.model_manifest.model_id,
            actor="approver-1",
            rationale="not good enough",
        )
    )
    assert projection.current_status == ModelLifecycleState.REJECTED


async def test_retire_model_succeeds_from_approved_and_preserves_history() -> None:
    fixture = _Fixture(scenario_count=300, seed=38)
    result = await _train_and_evaluate(fixture)
    await _promote_to_candidate(fixture, result)
    approve = RequestModelApproval(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )
    await approve.execute(
        RequestModelApprovalCommand(
            model_id=result.model_manifest.model_id, actor="approver-1", rationale="approved"
        )
    )

    retire = RetireModel(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )
    projection = await retire.execute(
        RetireModelCommand(
            model_id=result.model_manifest.model_id, actor="approver-1", rationale="superseded"
        )
    )
    assert projection.current_status == ModelLifecycleState.RETIRED

    history = await fixture.training_bundle.model_lifecycle_events.list_for_model(
        result.model_manifest.model_id
    )
    assert [e.state_version for e in history] == [0, 1, 2, 3, 4]
    assert [e.new_state for e in history] == [
        ModelLifecycleState.TRAINED,
        ModelLifecycleState.EVALUATED,
        ModelLifecycleState.CANDIDATE,
        ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION,
        ModelLifecycleState.RETIRED,
    ]


async def test_retiring_approved_model_permits_a_later_approval_for_same_contract() -> None:
    fixture = _Fixture(scenario_count=300, seed=39)
    first = await _train_and_evaluate(fixture)
    await _promote_to_candidate(fixture, first)
    approve = RequestModelApproval(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )
    await approve.execute(
        RequestModelApprovalCommand(
            model_id=first.model_manifest.model_id, actor="a", rationale="first"
        )
    )
    retire = RetireModel(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )
    await retire.execute(
        RetireModelCommand(
            model_id=first.model_manifest.model_id, actor="a", rationale="retire first"
        )
    )

    second_dataset_id = await fixture.seed_dataset(dataset_id=uuid4())
    second = await fixture.train(second_dataset_id)
    predictor = await _predictor_from_training_result(fixture, second)
    evaluate = EvaluateTrainedModel(
        fixture.training_bundle.model_manifests,
        fixture.eval_bundle.dataset_manifests,
        fixture.eval_bundle.benchmark_runs,
        fixture.eval_bundle.metric_results,
        fixture.eval_bundle.predictions,
        predictor,
        fixture.clock,
    )
    await evaluate.execute(EvaluateTrainedModelCommand(model_id=second.model_manifest.model_id))
    await _promote_to_candidate(fixture, second)

    projection = await approve.execute(
        RequestModelApprovalCommand(
            model_id=second.model_manifest.model_id, actor="b", rationale="second"
        )
    )
    assert projection.current_status == ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION


async def test_retire_model_requires_candidate_or_approved_precondition() -> None:
    fixture = _Fixture(scenario_count=200, seed=40)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)  # TRAINED
    retire = RetireModel(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )

    with pytest.raises(IllegalLifecycleTransitionError):
        await retire.execute(
            RetireModelCommand(
                model_id=result.model_manifest.model_id, actor="a", rationale="too soon"
            )
        )


async def test_reject_model_requires_actor_and_rationale() -> None:
    fixture = _Fixture(scenario_count=300, seed=41)
    result = await _train_and_evaluate(fixture)
    await _promote_to_candidate(fixture, result)
    reject = RejectModel(
        fixture.training_bundle.model_manifests,
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )

    with pytest.raises(MissingActorOrRationaleError):
        await reject.execute(
            RejectModelCommand(
                model_id=result.model_manifest.model_id, actor="analyst", rationale=""
            )
        )


# --- Optimistic-concurrency conflict propagation -----------------------------


class _RaisingModelManifestRepository:
    """A minimal fake proving ``ConcurrentLifecycleModificationError`` from
    the repository layer propagates through a lifecycle service unchanged
    -- services never catch or wrap it."""

    def __init__(self, projection: ModelLifecycleProjection) -> None:
        self._projection = projection

    async def get_lifecycle_projection(self, model_id: UUID) -> ModelLifecycleProjection:
        return self._projection

    async def apply_lifecycle_transition(
        self,
        model_id: UUID,
        expected_state_version: int,
        event: ModelLifecycleEventRecord,
    ) -> ModelLifecycleProjection:
        raise ConcurrentLifecycleModificationError("simulated concurrent modification")


async def test_optimistic_concurrency_conflict_propagates_through_service() -> None:
    fixture = _Fixture(scenario_count=200, seed=42)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)
    projection = await fixture.training_bundle.model_manifests.get_lifecycle_projection(
        result.model_manifest.model_id
    )
    projection = projection.model_copy(update={"current_status": ModelLifecycleState.EVALUATED})

    mark_candidate = MarkModelCandidate(
        _RaisingModelManifestRepository(projection),  # type: ignore[arg-type]
        build_in_memory_repository_bundle().audit,
        fixture.clock,
    )
    with pytest.raises(ConcurrentLifecycleModificationError):
        await mark_candidate.execute(
            MarkModelCandidateCommand(
                model_id=result.model_manifest.model_id, actor="a", rationale="race"
            )
        )


# --- Phase 14 task C5: central audit event per human-authorized transition ---


async def _lifecycle_audit_events(audit: AuditRepository, model_id: UUID) -> list[AuditEvent]:
    # FixedClock gives every event the same timestamp, so the repository's
    # (occurred_at, event_id) order is arbitrary here; order by state_version.
    events = [
        e
        for e in await audit.list_for_subject(model_id)
        if e.action == AuditAction.MODEL_LIFECYCLE_TRANSITIONED
    ]
    return sorted(events, key=lambda e: int(e.details["state_version"]))


async def test_candidate_approval_and_retirement_each_append_one_audit_event() -> None:
    fixture = _Fixture(scenario_count=300, seed=61)
    result = await _train_and_evaluate(fixture)
    model_id = result.model_manifest.model_id
    manifests = fixture.training_bundle.model_manifests
    audit = build_in_memory_repository_bundle().audit

    await MarkModelCandidate(manifests, audit, fixture.clock).execute(
        MarkModelCandidateCommand(model_id=model_id, actor="analyst-1", rationale="looks good")
    )
    await RequestModelApproval(manifests, audit, fixture.clock).execute(
        RequestModelApprovalCommand(model_id=model_id, actor="approver-1", rationale="approved")
    )
    await RetireModel(manifests, audit, fixture.clock).execute(
        RetireModelCommand(model_id=model_id, actor="approver-1", rationale="superseded")
    )

    events = await _lifecycle_audit_events(audit, model_id)
    assert [(e.previous_state, e.new_state) for e in events] == [
        ("evaluated", "candidate"),
        ("candidate", "approved_for_synthetic_evaluation"),
        ("approved_for_synthetic_evaluation", "retired"),
    ]
    assert [e.actor for e in events] == ["analyst-1", "approver-1", "approver-1"]
    assert {e.actor_type for e in events} == {"human"}
    assert {e.subject_type for e in events} == {"ModelManifest"}
    assert [e.reason for e in events] == ["looks good", "approved", "superseded"]
    history = await fixture.training_bundle.model_lifecycle_events.list_for_model(model_id)
    assert [e.state_version for e in history][-3:] == [2, 3, 4]
    assert [e.details["state_version"] for e in events] == ["2", "3", "4"]
    assert [e.details["lifecycle_event_id"] for e in events] == [
        str(h.event_id) for h in history[-3:]
    ]


async def test_rejection_appends_one_audit_event() -> None:
    fixture = _Fixture(scenario_count=300, seed=62)
    result = await _train_and_evaluate(fixture)
    await _promote_to_candidate(fixture, result)
    model_id = result.model_manifest.model_id
    audit = build_in_memory_repository_bundle().audit

    await RejectModel(fixture.training_bundle.model_manifests, audit, fixture.clock).execute(
        RejectModelCommand(model_id=model_id, actor="approver-2", rationale="not good enough")
    )

    events = await _lifecycle_audit_events(audit, model_id)
    assert [(e.previous_state, e.new_state, e.actor) for e in events] == [
        ("candidate", "rejected", "approver-2")
    ]


async def test_a_refused_transition_appends_no_audit_event() -> None:
    fixture = _Fixture(scenario_count=200, seed=63)
    dataset_id = await fixture.seed_dataset()
    result = await fixture.train(dataset_id)  # TRAINED, never evaluated
    audit = build_in_memory_repository_bundle().audit

    with pytest.raises(IllegalLifecycleTransitionError):
        await MarkModelCandidate(
            fixture.training_bundle.model_manifests, audit, fixture.clock
        ).execute(
            MarkModelCandidateCommand(
                model_id=result.model_manifest.model_id, actor="analyst-1", rationale="too early"
            )
        )

    assert await audit.list_all() == []
