"""Integration tests for ``TrustedArtifactLoader`` (ADR-0012 Task #7).

Seeds a real, fully trained model by running the actual ``StartTrainingRun``
service against in-memory bundles (never a hand-assembled
``ModelManifestRecord``/artifact), then exercises the loader's full
verification sequence -- happy path and every rejection path.

``_replace_stored_artifact`` is the one shared helper every tamper-style
test uses: it overwrites the in-memory store's raw bytes directly
(bypassing ``ArtifactStore.write`` entirely, simulating a corrupted or
swapped file) and, when asked, re-registers a matching checksum on the
``ModelArtifactRecord`` so a test can isolate exactly one verification
step (schema validation, manifest-agreement) rather than always tripping
the checksum check first.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.adapters.memory_artifact_store import InMemoryArtifactStore, build_in_memory_artifact_store
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_training import (
    InMemoryTrainingRepositoryBundle,
    build_in_memory_training_repository_bundle,
)
from app.clock import FixedClock
from app.repositories.errors import ArtifactNotFoundError, RecordNotFoundError
from app.repositories.training_records import ModelArtifactRecord
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.training import StartTrainingRun, TrainingRunResult
from app.services.training_commands import StartTrainingRunCommand
from app.services.training_errors import (
    ArtifactChecksumMismatchError,
    ArtifactManifestMismatchError,
)
from app.training.artifact import ArtifactSchemaValidationError, serialize_artifact_payload
from app.training.registry import DEFAULT_TRAINING_CONFIG
from tests.unit.evaluation.factories import make_manifest

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass
class _Fixture:
    loader: TrustedArtifactLoader
    training_bundle: InMemoryTrainingRepositoryBundle
    artifact_store: InMemoryArtifactStore
    result: TrainingRunResult


async def _seed_trained_model(*, seed: int, scenario_count: int = 300) -> _Fixture:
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
            dataset_id=manifest.dataset_id,
            training_config_version=DEFAULT_TRAINING_CONFIG.version,
        )
    )

    loader = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        artifact_store,
    )
    return _Fixture(loader, training_bundle, artifact_store, result)


async def _replace_stored_artifact(
    fixture: _Fixture, new_bytes: bytes, *, resync_checksum: bool
) -> None:
    """Overwrites the stored artifact's raw bytes directly. When
    ``resync_checksum`` is true, also re-registers a ``ModelArtifactRecord``
    whose ``checksum`` matches ``new_bytes`` exactly, so a caller can
    isolate a later verification step (schema/manifest-agreement) rather
    than always tripping the checksum check first."""
    artifact = fixture.result.model_artifact
    fixture.artifact_store._payloads[artifact.relative_path] = new_bytes
    if resync_checksum:
        updated = ModelArtifactRecord(
            artifact_id=artifact.artifact_id,
            model_id=artifact.model_id,
            format=artifact.format,
            relative_path=artifact.relative_path,
            checksum=hashlib.sha256(new_bytes).hexdigest(),
            size_bytes=len(new_bytes),
            created_at=artifact.created_at,
        )
        fixture.training_bundle.model_artifacts._artifacts[artifact.artifact_id] = updated  # type: ignore[attr-defined]


async def test_load_succeeds_and_reconstructs_a_working_predictor() -> None:
    fixture = await _seed_trained_model(seed=201)

    loaded = await fixture.loader.load(fixture.result.model_manifest.model_id)

    assert loaded.manifest.model_id == fixture.result.model_manifest.model_id
    assert loaded.predictor.predictor_version == fixture.result.training_run.algorithm_version
    assert loaded.projection.current_status.value == "trained"


async def test_load_unknown_model_id_raises_record_not_found() -> None:
    fixture = await _seed_trained_model(seed=202)

    with pytest.raises(RecordNotFoundError):
        await fixture.loader.load(uuid4())


async def test_load_tampered_artifact_bytes_rejected_before_parsing() -> None:
    fixture = await _seed_trained_model(seed=203)

    # Tamper with the exact bytes the store holds without touching the
    # registered checksum -- simulates a corrupted/tampered file.
    await _replace_stored_artifact(fixture, b'{"tampered": true}', resync_checksum=False)

    with pytest.raises(ArtifactChecksumMismatchError):
        await fixture.loader.load(fixture.result.model_manifest.model_id)


async def test_load_missing_artifact_file_raises_not_found() -> None:
    fixture = await _seed_trained_model(seed=204)
    await fixture.artifact_store.discard(fixture.result.model_artifact.relative_path)

    with pytest.raises(ArtifactNotFoundError):
        await fixture.loader.load(fixture.result.model_manifest.model_id)


async def test_load_rejects_swapped_artifact_from_a_different_model() -> None:
    """Model A's registered path is swapped to point at model B's bytes,
    with A's checksum re-synced so the checksum check alone cannot catch
    it -- the manifest-agreement cross-check (differing model_id/
    training_run_id/etc.) must still reject it."""
    fixture_a = await _seed_trained_model(seed=205)
    fixture_b = await _seed_trained_model(seed=206)

    b_bytes = await fixture_b.artifact_store.read(fixture_b.result.model_artifact.relative_path)
    await _replace_stored_artifact(fixture_a, b_bytes, resync_checksum=True)

    with pytest.raises(ArtifactManifestMismatchError):
        await fixture_a.loader.load(fixture_a.result.model_manifest.model_id)


async def test_load_rejects_unknown_top_level_field_in_stored_artifact() -> None:
    fixture = await _seed_trained_model(seed=207)
    raw = await fixture.artifact_store.read(fixture.result.model_artifact.relative_path)
    payload = json.loads(raw)
    payload["unexpected_extra_field"] = "malicious"
    tampered = serialize_artifact_payload(payload)

    await _replace_stored_artifact(fixture, tampered, resync_checksum=True)

    with pytest.raises(ArtifactSchemaValidationError):
        await fixture.loader.load(fixture.result.model_manifest.model_id)


async def test_load_rejects_coefficient_dimension_mismatch() -> None:
    fixture = await _seed_trained_model(seed=208)
    raw = await fixture.artifact_store.read(fixture.result.model_artifact.relative_path)
    payload = json.loads(raw)
    payload["model_parameters"]["coefficients"] = payload["model_parameters"]["coefficients"][:-1]
    tampered = serialize_artifact_payload(payload)

    await _replace_stored_artifact(fixture, tampered, resync_checksum=True)

    with pytest.raises(ArtifactManifestMismatchError):
        await fixture.loader.load(fixture.result.model_manifest.model_id)


async def test_load_rejects_feature_set_version_mismatch() -> None:
    fixture = await _seed_trained_model(seed=209)
    raw = await fixture.artifact_store.read(fixture.result.model_artifact.relative_path)
    payload = json.loads(raw)
    payload["feature_set_version"] = "some-other-featureset-9.9"
    tampered = serialize_artifact_payload(payload)

    await _replace_stored_artifact(fixture, tampered, resync_checksum=True)

    with pytest.raises(ArtifactManifestMismatchError):
        await fixture.loader.load(fixture.result.model_manifest.model_id)


async def test_load_rejects_model_id_mismatch() -> None:
    fixture = await _seed_trained_model(seed=210)
    raw = await fixture.artifact_store.read(fixture.result.model_artifact.relative_path)
    payload = json.loads(raw)
    payload["model_id"] = str(uuid4())
    tampered = serialize_artifact_payload(payload)

    await _replace_stored_artifact(fixture, tampered, resync_checksum=True)

    with pytest.raises(ArtifactManifestMismatchError):
        await fixture.loader.load(fixture.result.model_manifest.model_id)


async def test_load_preserves_calibration_bins_for_a_calibrated_model() -> None:
    """seed=901/scenario_count=3000 is a fixed, pre-verified combination
    whose ``validation_calibration`` subsplit clears every configured
    minimum-support threshold, so sigmoid calibration actually fits (not
    the no-calibration fallback) -- confirming ``calibration_bins`` really
    round-trips through the artifact for the calibrated case, not just the
    fallback case already covered by the other fixtures in this file."""
    fixture = await _seed_trained_model(seed=901, scenario_count=3000)
    assert fixture.result.calibration_result.gate_passed is True
    expected_bins = fixture.result.calibration_result.calibration_bins_after
    assert expected_bins is not None

    loaded = await fixture.loader.load(fixture.result.model_manifest.model_id)

    model = loaded.predictor._model
    assert model.calibration is not None
    assert model.calibration_bins == expected_bins


async def test_load_preserves_null_calibration_bins_for_the_uncalibrated_fallback() -> None:
    fixture = await _seed_trained_model(seed=212, scenario_count=150)
    assert fixture.result.calibration_result.gate_passed is False
    assert fixture.result.calibration_result.calibration_bins_after is None

    loaded = await fixture.loader.load(fixture.result.model_manifest.model_id)

    model = loaded.predictor._model
    assert model.calibration is None
    assert model.calibration_bins is None


async def test_load_rejects_calibration_method_manifest_mismatch() -> None:
    """The stored manifest is edited to claim ``calibration_method="none"``
    while the artifact bytes still declare real sigmoid calibration and
    bins -- the loader's manifest-agreement cross-check must reject this,
    not just accept whichever the artifact happens to say."""
    fixture = await _seed_trained_model(seed=901, scenario_count=3000)
    assert fixture.result.calibration_result.gate_passed is True
    model_id = fixture.result.model_manifest.model_id

    stored_manifest = await fixture.training_bundle.model_manifests.get(model_id)
    edited_manifest = stored_manifest.model_copy(update={"calibration_method": "none"})
    fixture.training_bundle.model_manifests._manifests[model_id] = edited_manifest  # type: ignore[attr-defined]

    with pytest.raises(ArtifactManifestMismatchError):
        await fixture.loader.load(model_id)


async def test_load_rejects_tampered_calibration_bins_before_reconstructing_a_predictor() -> None:
    """A tampered bin (negative count) fails schema validation through the
    full ``load()`` pipeline -- checksum re-synced so the schema-validation
    step is what actually rejects it, and no predictor is ever built from
    the tampered data."""
    fixture = await _seed_trained_model(seed=901, scenario_count=3000)
    raw = await fixture.artifact_store.read(fixture.result.model_artifact.relative_path)
    payload = json.loads(raw)
    assert payload["calibration_bins"] is not None
    payload["calibration_bins"][0]["count"] = -1
    tampered = serialize_artifact_payload(payload)

    await _replace_stored_artifact(fixture, tampered, resync_checksum=True)

    with pytest.raises(ArtifactSchemaValidationError):
        await fixture.loader.load(fixture.result.model_manifest.model_id)


async def test_load_does_not_cache_between_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """No predictor is cached across calls in this task -- two consecutive
    loads both re-read and re-verify from scratch."""
    fixture = await _seed_trained_model(seed=211)
    model_id = fixture.result.model_manifest.model_id

    read_calls: list[str] = []
    original_read = fixture.artifact_store.read

    async def _counting_read(artifact_key: str) -> bytes:
        read_calls.append(artifact_key)
        return await original_read(artifact_key)

    monkeypatch.setattr(fixture.artifact_store, "read", _counting_read)

    await fixture.loader.load(model_id)
    await fixture.loader.load(model_id)

    assert len(read_calls) == 2
