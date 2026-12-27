"""Integration tests for ``RunTrustedModelInference`` (ADR-0012 Task #7).

Seeds a real, fully trained and approved model by running the actual
training/evaluation/lifecycle services against in-memory bundles (never a
hand-assembled record), then exercises the inference service's full
required sequence -- happy path and every rejection path.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_artifact_store import build_in_memory_artifact_store
from app.adapters.memory_evaluation import (
    InMemoryEvaluationRepositoryBundle,
    build_in_memory_evaluation_repository_bundle,
)
from app.adapters.memory_training import (
    InMemoryTrainingRepositoryBundle,
    build_in_memory_training_repository_bundle,
)
from app.clock import FixedClock
from app.evaluation.dataset import DatasetManifest
from app.evaluation.predictor import PredictionOutcome
from app.evaluation.splitting import SplitName, split_dataset
from app.labeling.registry import resolve_label_definition
from app.repositories.errors import RecordNotFoundError
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.inference import RunTrustedModelInference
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
    RunTrustedModelInferenceCommand,
    StartTrainingRunCommand,
)
from app.services.training_errors import (
    DatasetSnapshotIntegrityError,
    HoldoutAccessNotAuthorizedError,
    ModelNotApprovedError,
    ScenarioNotInSnapshotError,
)
from app.training.registry import DEFAULT_TRAINING_CONFIG
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.unit.evaluation.factories import make_manifest

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)


async def _seed_approved_model(
    *, seed: int, scenario_count: int = 300
) -> tuple[
    InMemoryEvaluationRepositoryBundle,
    InMemoryTrainingRepositoryBundle,
    DatasetManifest,
    TrainingRunResult,
    RunTrustedModelInference,
]:
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    training_bundle = build_in_memory_training_repository_bundle()
    artifact_store = build_in_memory_artifact_store()
    clock = FixedClock(start=make_manifest(seed=seed, scenario_count=1).created_at)

    manifest = make_manifest(seed=seed, scenario_count=scenario_count)
    await eval_bundle.dataset_manifests.add(manifest)

    start_training_run = StartTrainingRun(
        eval_bundle.dataset_manifests,
        training_bundle.training_runs,
        training_bundle.hyperparameter_trials,
        training_bundle.calibration_results,
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        artifact_store,
        clock,
    )
    result = await start_training_run.execute(
        StartTrainingRunCommand(
            dataset_id=manifest.dataset_id, training_config_version=DEFAULT_TRAINING_CONFIG.version
        )
    )

    loader = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        artifact_store,
    )
    loaded = await loader.load(result.model_manifest.model_id)

    evaluate = EvaluateTrainedModel(
        training_bundle.model_manifests,
        eval_bundle.dataset_manifests,
        eval_bundle.benchmark_runs,
        eval_bundle.metric_results,
        eval_bundle.predictions,
        loaded.predictor,
        clock,
    )
    await evaluate.execute(EvaluateTrainedModelCommand(model_id=result.model_manifest.model_id))

    mark_candidate = MarkModelCandidate(
        training_bundle.model_manifests, build_in_memory_repository_bundle().audit, clock
    )
    await mark_candidate.execute(
        MarkModelCandidateCommand(
            model_id=result.model_manifest.model_id, actor="analyst-1", rationale="looks solid"
        )
    )

    approve = RequestModelApproval(
        training_bundle.model_manifests, build_in_memory_repository_bundle().audit, clock
    )
    await approve.execute(
        RequestModelApprovalCommand(
            model_id=result.model_manifest.model_id, actor="approver-1", rationale="approved"
        )
    )

    inference = RunTrustedModelInference(
        eval_bundle.dataset_manifests, training_bundle.model_manifests, loader, clock
    )
    return eval_bundle, training_bundle, manifest, result, inference


def _scenario_id_in_split(manifest: DatasetManifest, split: SplitName) -> UUID:
    scenarios = generate_dataset(manifest.seed, manifest.scenario_count)
    label_definition = resolve_label_definition(manifest.label_definition_version)
    split_assignments, _warnings = split_dataset(scenarios, label_definition, manifest.split_config)
    for scenario_id, assigned_split in split_assignments.items():
        if assigned_split == split:
            return scenario_id
    raise AssertionError(f"no scenario assigned to split {split} for this manifest/seed")


async def test_inference_succeeds_for_a_train_split_scenario() -> None:
    _eval_bundle, _training_bundle, manifest, result, inference = await _seed_approved_model(
        seed=401
    )
    scenario_id = _scenario_id_in_split(manifest, SplitName.TRAIN)

    outcome = await inference.execute(
        RunTrustedModelInferenceCommand(
            model_id=result.model_manifest.model_id,
            dataset_snapshot_id=manifest.dataset_id,
            scenario_id=scenario_id,
        )
    )

    assert outcome.model_id == result.model_manifest.model_id
    assert outcome.scenario_id == scenario_id
    assert outcome.dataset_snapshot_id == manifest.dataset_id
    assert isinstance(outcome.disclosure, str) and outcome.disclosure
    if outcome.abstained:
        assert outcome.predicted_outcome == PredictionOutcome.ABSTAIN
        assert outcome.probability is None
    else:
        assert outcome.predicted_outcome in (
            PredictionOutcome.POSITIVE,
            PredictionOutcome.NEGATIVE,
        )
        assert outcome.probability is not None


async def test_inference_succeeds_for_a_test_split_scenario() -> None:
    """TEST-split scenarios are inferable -- only HOLDOUT is gated."""
    _eval_bundle, _training_bundle, manifest, result, inference = await _seed_approved_model(
        seed=402
    )
    scenario_id = _scenario_id_in_split(manifest, SplitName.TEST)

    outcome = await inference.execute(
        RunTrustedModelInferenceCommand(
            model_id=result.model_manifest.model_id,
            dataset_snapshot_id=manifest.dataset_id,
            scenario_id=scenario_id,
        )
    )
    assert outcome.scenario_id == scenario_id


async def test_inference_rejects_holdout_scenario_unconditionally() -> None:
    _eval_bundle, _training_bundle, manifest, result, inference = await _seed_approved_model(
        seed=403
    )
    scenario_id = _scenario_id_in_split(manifest, SplitName.HOLDOUT)

    with pytest.raises(HoldoutAccessNotAuthorizedError):
        await inference.execute(
            RunTrustedModelInferenceCommand(
                model_id=result.model_manifest.model_id,
                dataset_snapshot_id=manifest.dataset_id,
                scenario_id=scenario_id,
            )
        )


async def test_inference_rejects_unknown_model_id() -> None:
    _eval_bundle, _training_bundle, manifest, _result, inference = await _seed_approved_model(
        seed=404
    )
    scenario_id = _scenario_id_in_split(manifest, SplitName.TRAIN)

    with pytest.raises(RecordNotFoundError):
        await inference.execute(
            RunTrustedModelInferenceCommand(
                model_id=uuid4(), dataset_snapshot_id=manifest.dataset_id, scenario_id=scenario_id
            )
        )


async def test_inference_rejects_unknown_dataset_snapshot() -> None:
    _eval_bundle, _training_bundle, _manifest, result, inference = await _seed_approved_model(
        seed=405
    )

    with pytest.raises(RecordNotFoundError):
        await inference.execute(
            RunTrustedModelInferenceCommand(
                model_id=result.model_manifest.model_id,
                dataset_snapshot_id=uuid4(),
                scenario_id=uuid4(),
            )
        )


async def test_inference_rejects_scenario_not_in_snapshot() -> None:
    _eval_bundle, _training_bundle, manifest, result, inference = await _seed_approved_model(
        seed=406
    )

    with pytest.raises(ScenarioNotInSnapshotError):
        await inference.execute(
            RunTrustedModelInferenceCommand(
                model_id=result.model_manifest.model_id,
                dataset_snapshot_id=manifest.dataset_id,
                scenario_id=uuid4(),
            )
        )


async def test_inference_rejects_scenario_from_a_different_snapshot() -> None:
    (
        _eval_bundle_a,
        _training_bundle_a,
        manifest_a,
        result_a,
        inference_a,
    ) = await _seed_approved_model(seed=407)
    # A second, independently generated dataset -- its scenario ids never
    # appear in manifest_a's own regenerated scenario population.
    other_manifest = make_manifest(seed=408, scenario_count=300)
    other_scenario_id = _scenario_id_in_split(other_manifest, SplitName.TRAIN)

    with pytest.raises(ScenarioNotInSnapshotError):
        await inference_a.execute(
            RunTrustedModelInferenceCommand(
                model_id=result_a.model_manifest.model_id,
                dataset_snapshot_id=manifest_a.dataset_id,
                scenario_id=other_scenario_id,
            )
        )


@pytest.mark.parametrize(
    "transition",
    ["none", "retire"],
)
async def test_inference_rejects_models_not_in_approved_status(transition: str) -> None:
    eval_bundle, training_bundle, manifest, result, inference = await _seed_approved_model(
        seed=409 if transition == "none" else 410
    )
    scenario_id = _scenario_id_in_split(manifest, SplitName.TRAIN)

    if transition == "retire":
        clock = FixedClock(start=START_TIME)
        retire = RetireModel(
            training_bundle.model_manifests, build_in_memory_repository_bundle().audit, clock
        )
        await retire.execute(
            RetireModelCommand(
                model_id=result.model_manifest.model_id, actor="approver-1", rationale="superseded"
            )
        )
    else:
        # "none": approve a SECOND, brand-new model for a DIFFERENT
        # contract so the first model can be retired, isolating a fresh
        # TRAINED-only model to prove TRAINED cannot infer.
        pass

    if transition == "none":
        # Build a second, TRAINED-only model (never evaluated/approved) and
        # confirm IT cannot infer either.
        fresh_eval_bundle = build_in_memory_evaluation_repository_bundle()
        fresh_training_bundle = build_in_memory_training_repository_bundle()
        fresh_artifact_store = build_in_memory_artifact_store()
        clock = FixedClock(start=make_manifest(seed=411, scenario_count=1).created_at)
        fresh_manifest = make_manifest(seed=411, scenario_count=300)
        await fresh_eval_bundle.dataset_manifests.add(fresh_manifest)
        start_training_run = StartTrainingRun(
            fresh_eval_bundle.dataset_manifests,
            fresh_training_bundle.training_runs,
            fresh_training_bundle.hyperparameter_trials,
            fresh_training_bundle.calibration_results,
            fresh_training_bundle.model_manifests,
            fresh_training_bundle.model_artifacts,
            fresh_artifact_store,
            clock,
        )
        fresh_result = await start_training_run.execute(
            StartTrainingRunCommand(
                dataset_id=fresh_manifest.dataset_id,
                training_config_version=DEFAULT_TRAINING_CONFIG.version,
            )
        )
        fresh_loader = TrustedArtifactLoader(
            fresh_training_bundle.model_manifests,
            fresh_training_bundle.model_artifacts,
            fresh_training_bundle.training_runs,
            fresh_artifact_store,
        )
        fresh_inference = RunTrustedModelInference(
            fresh_eval_bundle.dataset_manifests,
            fresh_training_bundle.model_manifests,
            fresh_loader,
            clock,
        )
        fresh_scenario_id = _scenario_id_in_split(fresh_manifest, SplitName.TRAIN)
        with pytest.raises(ModelNotApprovedError):
            await fresh_inference.execute(
                RunTrustedModelInferenceCommand(
                    model_id=fresh_result.model_manifest.model_id,
                    dataset_snapshot_id=fresh_manifest.dataset_id,
                    scenario_id=fresh_scenario_id,
                )
            )
    else:
        with pytest.raises(ModelNotApprovedError):
            await inference.execute(
                RunTrustedModelInferenceCommand(
                    model_id=result.model_manifest.model_id,
                    dataset_snapshot_id=manifest.dataset_id,
                    scenario_id=scenario_id,
                )
            )


async def test_inference_rejects_dataset_snapshot_with_generator_version_mismatch() -> None:
    """``DatasetSnapshotIntegrityError``, sub-branch 1 (``inference.py``'s
    ``generator_version``-mismatch branch): a tampered manifest whose
    recomputed checksum disagrees with the stored checksum AND whose
    ``generator_version`` differs from the installed ``GENERATOR_VERSION``.

    Added *before* the ``_resolve_verified_predictor_input`` extraction
    (ADR-0013, Task 5A-4A, plan section H's Blocker-2 non-regression proof)
    -- this closes a real, previously-zero-coverage gap against the
    unmodified ``RunTrustedModelInference``, so "re-run this suite
    unmodified after the refactor" actually proves this branch survives.
    """
    eval_bundle, _training_bundle, manifest, result, inference = await _seed_approved_model(
        seed=450
    )
    tampered = manifest.model_copy(
        update={
            "dataset_id": uuid4(),
            "generator_version": "stale-generator-version-0.0.0",
            "checksum": "0" * 64,
        }
    )
    await eval_bundle.dataset_manifests.add(tampered)

    with pytest.raises(DatasetSnapshotIntegrityError, match="generator_version"):
        await inference.execute(
            RunTrustedModelInferenceCommand(
                model_id=result.model_manifest.model_id,
                dataset_snapshot_id=tampered.dataset_id,
                scenario_id=uuid4(),
            )
        )


async def test_inference_rejects_tampered_manifest_with_matching_generator_version() -> None:
    """``DatasetSnapshotIntegrityError``, sub-branch 2 (``inference.py``'s
    tampered-manifest-with-matching-``generator_version`` branch): a
    tampered manifest whose recomputed checksum disagrees with the stored
    checksum even though ``generator_version`` still matches the installed
    generator -- distinct from sub-branch 1 above. See that test's
    docstring for why this is added before the shared-helper extraction.
    """
    eval_bundle, _training_bundle, manifest, result, inference = await _seed_approved_model(
        seed=451
    )
    tampered = manifest.model_copy(update={"dataset_id": uuid4(), "checksum": "0" * 64})
    await eval_bundle.dataset_manifests.add(tampered)

    with pytest.raises(DatasetSnapshotIntegrityError, match="tampered"):
        await inference.execute(
            RunTrustedModelInferenceCommand(
                model_id=result.model_manifest.model_id,
                dataset_snapshot_id=tampered.dataset_id,
                scenario_id=uuid4(),
            )
        )


def test_feature_set_mismatch_check_exists_for_a_future_second_feature_set() -> None:
    """``RunTrustedModelInference`` cross-checks the requested dataset
    snapshot's ``feature_set_version``/``label_definition_version`` against
    the approved model's own manifest (see ``app.services.inference``'s
    source) -- not independently end-to-end-testable today, because this
    repository registers only one real ``FeatureSetDefinition``/
    ``LabelDefinition`` (so a dataset and a model can never legitimately
    resolve to two different values yet), and mutating either registered
    value directly would also break ``TrustedArtifactLoader``'s own
    artifact-vs-manifest consistency check first (it loads fresh on every
    call). This is a documented, defensible testing limitation -- not a
    dead or unreachable code path -- exercised for real once a second
    feature-set/label-definition version is registered in a later phase.

    **Updated for Task 5A-4A's shared-helper extraction (ADR-0013, plan
    section H's Blocker-2 resolution):** this check's literal source moved
    out of ``RunTrustedModelInference.execute()``'s own body into the new
    shared ``_resolve_verified_predictor_input`` helper both
    ``RunTrustedModelInference`` and the new ``ExplainTrustedPrediction``
    call -- a pure internal refactor, not a behavior change (see that
    helper's docstring and the full existing suite re-run unmodified
    around this one test). The assertion below is updated accordingly: it
    now confirms ``execute()`` reaches the shared helper *and* that the
    helper itself still performs this check, rather than asserting the
    error class name appears directly inside ``execute()``'s own source.
    """
    import inspect

    from app.services import inference as inference_module

    execute_source = inspect.getsource(inference_module.RunTrustedModelInference.execute)
    helper_source = inspect.getsource(inference_module._resolve_verified_predictor_input)
    assert "_resolve_verified_predictor_input" in execute_source
    assert "InferenceFeatureSetMismatchError" in helper_source
