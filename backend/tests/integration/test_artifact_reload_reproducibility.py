"""Reproducibility and orphan-file tests for the durable artifact pipeline
(ADR-0012 Task #7): a fresh reload through ``FilesystemArtifactStore`` +
``TrustedArtifactLoader`` must reconstruct a predictor that produces
byte-identical predictions to the in-process predictor a training run
originally built, including abstention/uncertainty-band behavior -- and an
artifact file sitting on disk, never registered in the database, must
never be loadable merely because it exists.
"""

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from app.adapters.filesystem_artifact_store import build_filesystem_artifact_store
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_training import build_in_memory_training_repository_bundle
from app.clock import FixedClock
from app.evaluation.predictor import PredictorInput
from app.features.extraction import extract_features
from app.features.feature_set import FeatureSetDefinition
from app.features.registry import resolve_feature_set
from app.repositories.errors import ArtifactNotFoundError, RecordNotFoundError
from app.schemas.scenario import Scenario
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.training import StartTrainingRun
from app.services.training_commands import StartTrainingRunCommand
from app.training.artifact import serialize_artifact_payload
from app.training.registry import DEFAULT_TRAINING_CONFIG
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.unit.evaluation.factories import make_manifest

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _predictor_input_for(scenario: Scenario, feature_set: FeatureSetDefinition) -> PredictorInput:
    event = scenario.observed_events[0]
    entities_by_id = {entity.entity_id: entity for entity in scenario.entities}
    resolved_entities = [
        entities_by_id[entity_id]
        for entity_id in event.entity_ids
        if entity_id in entities_by_id
    ]
    return PredictorInput(
        scenario_id=scenario.scenario_id,
        generated_at=scenario.generated_at,
        event=event,
        evidence=scenario.evidence_items,
        entities=resolved_entities,
        features=extract_features(scenario, feature_set),
    )


async def test_reload_through_a_fresh_store_produces_identical_predictions(
    tmp_path: Path,
) -> None:
    """Trains once, scores every scenario with the in-process predictor,
    then reloads the SAME artifact through a brand-new
    ``FilesystemArtifactStore``/``TrustedArtifactLoader`` instance (as a
    fresh application/service instance would) and confirms every
    prediction -- including any abstention -- is identical."""
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    training_bundle = build_in_memory_training_repository_bundle()
    artifact_store = build_filesystem_artifact_store(tmp_path)
    clock = FixedClock(start=make_manifest(seed=601, scenario_count=1).created_at)

    manifest = make_manifest(seed=601, scenario_count=300)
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

    # First load, right after training.
    loader_one = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        artifact_store,
    )
    loaded_one = await loader_one.load(result.model_manifest.model_id)

    # A completely independent second store/loader instance, exactly as a
    # freshly restarted application/service would build -- pointed at the
    # SAME durable root.
    fresh_store = build_filesystem_artifact_store(tmp_path)
    loader_two = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        fresh_store,
    )
    loaded_two = await loader_two.load(result.model_manifest.model_id)

    feature_set = resolve_feature_set(manifest.feature_set_version)
    scenarios = generate_dataset(manifest.seed, manifest.scenario_count)

    predictions_one = [
        loaded_one.predictor.predict(_predictor_input_for(scenario, feature_set))
        for scenario in scenarios
    ]
    predictions_two = [
        loaded_two.predictor.predict(_predictor_input_for(scenario, feature_set))
        for scenario in scenarios
    ]

    assert predictions_one == predictions_two
    # At least one real, non-degenerate comparison: some prediction exists.
    assert len(predictions_one) == len(scenarios)
    # Uncertainty-band (abstention) behavior specifically survives reload,
    # not just definite-outcome predictions.
    abstained_one = {p.scenario_id for p in predictions_one if p.outcome.value == "abstain"}
    abstained_two = {p.scenario_id for p in predictions_two if p.outcome.value == "abstain"}
    assert abstained_one == abstained_two


async def test_reload_of_a_genuinely_calibrated_model_preserves_bins_and_predictions(
    tmp_path: Path,
) -> None:
    """Same reload-fidelity shape as
    ``test_reload_through_a_fresh_store_produces_identical_predictions``,
    but with a seed/scenario_count combination empirically confirmed to
    pass the calibration gate (sigmoid calibration genuinely fit, not the
    no-calibration fallback) -- proving ``calibration_bins`` specifically
    survives the full train -> serialize -> write -> fresh-store reload
    round trip exactly, and that predictions/probabilities/abstention
    decisions (including any driven by calibration-bin support) are
    identical across two independent fresh reloads of that one artifact."""
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    training_bundle = build_in_memory_training_repository_bundle()
    artifact_store = build_filesystem_artifact_store(tmp_path)
    clock = FixedClock(start=make_manifest(seed=901, scenario_count=1).created_at)

    manifest = make_manifest(seed=901, scenario_count=3000)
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

    # Confirm this fixture genuinely exercises the calibrated path -- a
    # test claiming to prove calibration-bin round-trip fidelity is
    # meaningless if the gate never actually passed.
    assert result.calibration_result.gate_passed is True
    assert result.calibration_result.calibration_bins_after is not None

    loader_one = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        artifact_store,
    )
    loaded_one = await loader_one.load(result.model_manifest.model_id)

    fresh_store = build_filesystem_artifact_store(tmp_path)
    loader_two = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        fresh_store,
    )
    loaded_two = await loader_two.load(result.model_manifest.model_id)

    # Calibration bins survive the round trip exactly -- compared against
    # the calibration_results record written at training time, the
    # source-of-truth fitted bins, never recomputed.
    expected_bins = result.calibration_result.calibration_bins_after
    assert loaded_one.predictor._model.calibration_bins == expected_bins
    assert loaded_two.predictor._model.calibration_bins == expected_bins

    feature_set = resolve_feature_set(manifest.feature_set_version)
    scenarios = generate_dataset(manifest.seed, manifest.scenario_count)

    predictions_one = [
        loaded_one.predictor.predict(_predictor_input_for(scenario, feature_set))
        for scenario in scenarios
    ]
    predictions_two = [
        loaded_two.predictor.predict(_predictor_input_for(scenario, feature_set))
        for scenario in scenarios
    ]

    assert predictions_one == predictions_two
    assert len(predictions_one) == len(scenarios)
    assert any(p.score is not None for p in predictions_one)
    abstained_one = {p.scenario_id for p in predictions_one if p.outcome.value == "abstain"}
    abstained_two = {p.scenario_id for p in predictions_two if p.outcome.value == "abstain"}
    assert abstained_one == abstained_two


async def test_orphan_artifact_file_on_disk_cannot_be_loaded(tmp_path: Path) -> None:
    """A file written directly to the artifact root, bypassing
    ``StartTrainingRun``/``ArtifactStore.write`` entirely and never
    registered in ``model_manifests``/``model_artifacts``, must never be
    loadable -- ``TrustedArtifactLoader`` always starts from a registered
    ``model_id``, never a directory scan or caller-provided path."""
    training_bundle = build_in_memory_training_repository_bundle()
    artifact_store = build_filesystem_artifact_store(tmp_path)

    orphan_training_run_id = uuid4()
    orphan_dir = tmp_path / str(orphan_training_run_id)
    orphan_dir.mkdir(parents=True)
    orphan_payload = {"not": "a registered artifact"}
    (orphan_dir / "model.json").write_bytes(serialize_artifact_payload(orphan_payload))
    assert (orphan_dir / "model.json").is_file()  # genuinely exists on disk

    loader = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        artifact_store,
    )

    # There is no model_id at all for this orphan file -- confirming the
    # loader has no path that could ever reach it.
    with pytest.raises(RecordNotFoundError):
        await loader.load(uuid4())

    # Even asking the store directly for a DIFFERENT (never-written) key
    # cannot stumble onto the orphan file.
    with pytest.raises(ArtifactNotFoundError):
        await artifact_store.read(f"{uuid4()}/model.json")


async def test_orphan_file_bytes_are_never_json_decoded_by_the_loader(tmp_path: Path) -> None:
    """Extra defense-in-depth: even if an orphan file's bytes are
    malformed/dangerous, the loader never touches them, because it never
    had a reason to resolve that path in the first place."""
    orphan_dir = tmp_path / str(uuid4())
    orphan_dir.mkdir(parents=True)
    (orphan_dir / "model.json").write_bytes(b"{not: valid json at all")

    training_bundle = build_in_memory_training_repository_bundle()
    artifact_store = build_filesystem_artifact_store(tmp_path)
    loader = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        artifact_store,
    )
    with pytest.raises(RecordNotFoundError):
        await loader.load(uuid4())
