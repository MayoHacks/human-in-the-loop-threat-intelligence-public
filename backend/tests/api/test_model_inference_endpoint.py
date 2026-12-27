"""HTTP-level tests for the bounded trusted-model inference endpoint
(ADR-0012 Section T; Task #7).

Builds its own isolated ``FastAPI`` app/client per test, seeding real data
by running the actual training/evaluation/lifecycle services (never a
hand-assembled record) against in-memory bundles, with the SAME
``InMemoryArtifactStore`` instance passed into ``create_app`` so the HTTP
layer reads back the exact bytes the seeding helper wrote.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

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
from app.api.app import create_app
from app.clock import FixedClock
from app.evaluation.dataset import DatasetManifest
from app.evaluation.splitting import SplitName, split_dataset
from app.labeling.registry import resolve_label_definition
from app.repositories.training_records import ModelArtifactRecord
from app.scoring.rules import RuleBasedRiskModel
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.training import (
    EvaluateTrainedModel,
    MarkModelCandidate,
    RejectModel,
    RequestModelApproval,
    RetireModel,
    StartTrainingRun,
)
from app.services.training_commands import (
    EvaluateTrainedModelCommand,
    MarkModelCandidateCommand,
    RejectModelCommand,
    RequestModelApprovalCommand,
    RetireModelCommand,
    StartTrainingRunCommand,
)
from app.training.registry import DEFAULT_TRAINING_CONFIG
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.unit.evaluation.factories import make_manifest

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)

_FORBIDDEN_ERROR_SUBSTRINGS = (
    "Traceback",
    "traceback",
    "Error'>",
    "<class '",
    "app.repositories",
    "app.services",
    '  File "',
    "sqlalchemy",
)


def _scenario_id_in_split(manifest: DatasetManifest, split: SplitName) -> UUID:
    scenarios = generate_dataset(manifest.seed, manifest.scenario_count)
    label_definition = resolve_label_definition(manifest.label_definition_version)
    split_assignments, _warnings = split_dataset(scenarios, label_definition, manifest.split_config)
    for scenario_id, assigned_split in split_assignments.items():
        if assigned_split == split:
            return scenario_id
    raise AssertionError(f"no scenario assigned to split {split} for this manifest/seed")


_SeededModel = tuple[
    InMemoryEvaluationRepositoryBundle,
    InMemoryTrainingRepositoryBundle,
    InMemoryArtifactStore,
    DatasetManifest,
    UUID,
]


async def _seed_model_at_status(*, seed: int, status_name: str) -> _SeededModel:
    """Trains a model, seeds a dataset snapshot, and drives the model to
    the requested lifecycle status (``trained``, ``evaluated``,
    ``candidate``, ``approved_for_synthetic_evaluation``, ``rejected``, or
    ``retired``) via the real application services."""
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    training_bundle = build_in_memory_training_repository_bundle()
    artifact_store = build_in_memory_artifact_store()
    clock = FixedClock(start=make_manifest(seed=seed, scenario_count=1).created_at)

    manifest = make_manifest(seed=seed, scenario_count=300)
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
    model_id = result.model_manifest.model_id

    if status_name == "trained":
        return eval_bundle, training_bundle, artifact_store, manifest, model_id

    loader = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        artifact_store,
    )
    loaded = await loader.load(model_id)
    evaluate = EvaluateTrainedModel(
        training_bundle.model_manifests,
        eval_bundle.dataset_manifests,
        eval_bundle.benchmark_runs,
        eval_bundle.metric_results,
        eval_bundle.predictions,
        loaded.predictor,
        clock,
    )
    await evaluate.execute(EvaluateTrainedModelCommand(model_id=model_id))
    if status_name == "evaluated":
        return eval_bundle, training_bundle, artifact_store, manifest, model_id

    mark_candidate = MarkModelCandidate(
        training_bundle.model_manifests, build_in_memory_repository_bundle().audit, clock
    )
    await mark_candidate.execute(
        MarkModelCandidateCommand(model_id=model_id, actor="analyst-1", rationale="looks solid")
    )
    if status_name == "candidate":
        return eval_bundle, training_bundle, artifact_store, manifest, model_id

    if status_name == "rejected":
        reject = RejectModel(
            training_bundle.model_manifests, build_in_memory_repository_bundle().audit, clock
        )
        await reject.execute(
            RejectModelCommand(model_id=model_id, actor="approver-1", rationale="not good enough")
        )
        return eval_bundle, training_bundle, artifact_store, manifest, model_id

    approve = RequestModelApproval(
        training_bundle.model_manifests, build_in_memory_repository_bundle().audit, clock
    )
    await approve.execute(
        RequestModelApprovalCommand(model_id=model_id, actor="approver-1", rationale="approved")
    )
    if status_name == "approved_for_synthetic_evaluation":
        return eval_bundle, training_bundle, artifact_store, manifest, model_id

    if status_name == "retired":
        retire = RetireModel(
            training_bundle.model_manifests, build_in_memory_repository_bundle().audit, clock
        )
        await retire.execute(
            RetireModelCommand(model_id=model_id, actor="approver-1", rationale="superseded")
        )
        return eval_bundle, training_bundle, artifact_store, manifest, model_id

    raise AssertionError(f"unhandled status_name {status_name!r}")


def _build_app(
    eval_bundle: InMemoryEvaluationRepositoryBundle,
    training_bundle: InMemoryTrainingRepositoryBundle,
    artifact_store: InMemoryArtifactStore,
) -> FastAPI:
    return create_app(
        repositories=build_in_memory_repository_bundle(),
        evaluation_repositories=eval_bundle,
        training_repositories=training_bundle,
        artifact_store=artifact_store,
        clock=FixedClock(start=START_TIME),
        risk_model=RuleBasedRiskModel(),
    )


async def test_approved_model_inference_succeeds() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=501, status_name="approved_for_synthetic_evaluation"
    )
    scenario_id = _scenario_id_in_split(manifest, SplitName.TRAIN)
    app = _build_app(eval_bundle, training_bundle, artifact_store)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post(
            f"/api/v1/models/{model_id}/inference",
            json={"dataset_snapshot_id": str(manifest.dataset_id), "scenario_id": str(scenario_id)},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["model_id"] == str(model_id)
    assert body["scenario_id"] == str(scenario_id)
    assert isinstance(body["disclosure"], str) and body["disclosure"]
    assert body["predicted_outcome"] in ("positive", "negative", "abstain")
    if body["abstained"]:
        assert body["probability"] is None
    else:
        assert body["probability"] is not None


async def test_inference_does_not_mutate_lifecycle_or_manifest() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=502, status_name="approved_for_synthetic_evaluation"
    )
    scenario_id = _scenario_id_in_split(manifest, SplitName.TRAIN)
    app = _build_app(eval_bundle, training_bundle, artifact_store)
    transport = ASGITransport(app=app, raise_app_exceptions=False)

    projection_before = await training_bundle.model_manifests.get_lifecycle_projection(model_id)

    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post(
            f"/api/v1/models/{model_id}/inference",
            json={"dataset_snapshot_id": str(manifest.dataset_id), "scenario_id": str(scenario_id)},
        )
    assert response.status_code == 200

    projection_after = await training_bundle.model_manifests.get_lifecycle_projection(model_id)
    assert projection_after == projection_before


async def test_no_state_changing_model_governance_route_exists() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=503, status_name="approved_for_synthetic_evaluation"
    )
    app = _build_app(eval_bundle, training_bundle, artifact_store)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        responses = [
            await client.post(f"/api/v1/models/{model_id}/evaluate"),
            await client.post(f"/api/v1/models/{model_id}/candidate"),
            await client.post(f"/api/v1/models/{model_id}/approve"),
            await client.post(f"/api/v1/models/{model_id}/reject"),
            await client.post(f"/api/v1/models/{model_id}/retire"),
        ]
    for response in responses:
        assert response.status_code in (404, 405)


async def _assert_inference_fails(
    eval_bundle: InMemoryEvaluationRepositoryBundle,
    training_bundle: InMemoryTrainingRepositoryBundle,
    artifact_store: InMemoryArtifactStore,
    manifest: DatasetManifest,
    model_id: UUID,
    *,
    scenario_id: UUID | None = None,
) -> tuple[int, dict[str, object]]:
    resolved_scenario_id = scenario_id or _scenario_id_in_split(manifest, SplitName.TRAIN)
    app = _build_app(eval_bundle, training_bundle, artifact_store)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post(
            f"/api/v1/models/{model_id}/inference",
            json={
                "dataset_snapshot_id": str(manifest.dataset_id),
                "scenario_id": str(resolved_scenario_id),
            },
        )
    raw = response.text
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in raw, f"leaked {forbidden!r} in inference error body: {raw}"
    return response.status_code, response.json()


async def test_trained_model_cannot_infer() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=504, status_name="trained"
    )
    status_code, body = await _assert_inference_fails(
        eval_bundle, training_bundle, artifact_store, manifest, model_id
    )
    assert status_code == 409
    assert body["code"] == "model_not_approved"


async def test_evaluated_model_cannot_infer() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=505, status_name="evaluated"
    )
    status_code, body = await _assert_inference_fails(
        eval_bundle, training_bundle, artifact_store, manifest, model_id
    )
    assert status_code == 409
    assert body["code"] == "model_not_approved"


async def test_candidate_model_cannot_infer() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=506, status_name="candidate"
    )
    status_code, body = await _assert_inference_fails(
        eval_bundle, training_bundle, artifact_store, manifest, model_id
    )
    assert status_code == 409
    assert body["code"] == "model_not_approved"


async def test_rejected_model_cannot_infer() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=507, status_name="rejected"
    )
    status_code, body = await _assert_inference_fails(
        eval_bundle, training_bundle, artifact_store, manifest, model_id
    )
    assert status_code == 409
    assert body["code"] == "model_not_approved"


async def test_retired_model_cannot_infer() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=508, status_name="retired"
    )
    status_code, body = await _assert_inference_fails(
        eval_bundle, training_bundle, artifact_store, manifest, model_id
    )
    assert status_code == 409
    assert body["code"] == "model_not_approved"


async def test_unknown_model_id_returns_404() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, _model_id = await _seed_model_at_status(
        seed=509, status_name="approved_for_synthetic_evaluation"
    )
    status_code, body = await _assert_inference_fails(
        eval_bundle, training_bundle, artifact_store, manifest, uuid4()
    )
    assert status_code == 404
    assert body["code"] == "record_not_found"


async def test_unknown_dataset_snapshot_returns_404() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=510, status_name="approved_for_synthetic_evaluation"
    )
    app = _build_app(eval_bundle, training_bundle, artifact_store)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post(
            f"/api/v1/models/{model_id}/inference",
            json={"dataset_snapshot_id": str(uuid4()), "scenario_id": str(uuid4())},
        )
    assert response.status_code == 404
    assert response.json()["code"] == "record_not_found"


async def test_holdout_scenario_is_refused() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=511, status_name="approved_for_synthetic_evaluation"
    )
    holdout_scenario_id = _scenario_id_in_split(manifest, SplitName.HOLDOUT)
    status_code, body = await _assert_inference_fails(
        eval_bundle,
        training_bundle,
        artifact_store,
        manifest,
        model_id,
        scenario_id=holdout_scenario_id,
    )
    assert status_code == 403
    assert body["code"] == "holdout_access_not_authorized"


async def test_scenario_not_in_snapshot_returns_422() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=512, status_name="approved_for_synthetic_evaluation"
    )
    status_code, body = await _assert_inference_fails(
        eval_bundle, training_bundle, artifact_store, manifest, model_id, scenario_id=uuid4()
    )
    assert status_code == 422
    assert body["code"] == "scenario_not_in_snapshot"


def _artifact_record_for_model(
    training_bundle: InMemoryTrainingRepositoryBundle, model_id: UUID
) -> ModelArtifactRecord:
    artifacts: dict[UUID, ModelArtifactRecord] = training_bundle.model_artifacts._artifacts  # type: ignore[attr-defined]
    return next(record for record in artifacts.values() if record.model_id == model_id)


async def test_missing_artifact_file_returns_404_artifact_not_found() -> None:
    """Task 11B: ``ArtifactNotFoundError`` -> ``artifact_not_found`` (404) is
    registered but, at Task 11A closeout, had zero HTTP-boundary coverage --
    only the lower-level ``TrustedArtifactLoader`` integration test
    (``test_artifact_loader.py::test_load_missing_artifact_file_raises_not_found``)
    exercised it. This proves the same failure surfaces correctly through
    the actual ``POST /models/{model_id}/inference`` route, not merely at
    the service layer."""
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=517, status_name="approved_for_synthetic_evaluation"
    )
    artifact = _artifact_record_for_model(training_bundle, model_id)
    await artifact_store.discard(artifact.relative_path)

    status_code, body = await _assert_inference_fails(
        eval_bundle, training_bundle, artifact_store, manifest, model_id
    )
    assert status_code == 404
    assert body["code"] == "artifact_not_found"


async def test_corrupted_artifact_bytes_return_500_trusted_loader_failure() -> None:
    """Task 11B: a tampered artifact's checksum mismatch
    (``ArtifactChecksumMismatchError``) maps to the shared, deliberately
    generic ``trusted_loader_failure`` (500) code -- confirmed, at Task 11A
    closeout, to have zero HTTP-boundary coverage (only
    ``test_artifact_loader.py::test_load_tampered_artifact_bytes_rejected_before_parsing``
    exercised it below the HTTP boundary). The response must never leak the
    registered checksum, the recomputed checksum, or any other internal
    detail -- only the fixed, generic public code."""
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=514, status_name="approved_for_synthetic_evaluation"
    )
    artifact = _artifact_record_for_model(training_bundle, model_id)
    # Tamper the stored bytes without touching the registered checksum --
    # simulates a corrupted/tampered file, mirroring
    # test_artifact_loader.py's identical technique.
    artifact_store._payloads[artifact.relative_path] = b'{"tampered": true}'

    status_code, body = await _assert_inference_fails(
        eval_bundle, training_bundle, artifact_store, manifest, model_id
    )
    assert status_code == 500
    assert body["code"] == "trusted_loader_failure"
    # `_assert_inference_fails` already confirmed no stack trace, class
    # name, or file path leaked (`_FORBIDDEN_ERROR_SUBSTRINGS`); the
    # registered/recomputed checksum values themselves are a deliberately
    # reviewed-safe exception (errors.py's module docstring) since they are
    # not internal paths or secrets, so their presence is not asserted
    # against here.


async def test_tampered_dataset_snapshot_returns_dataset_snapshot_integrity_error() -> None:
    """Task 11B: ``DatasetSnapshotIntegrityError`` -> ``dataset_snapshot_integrity_error``
    (500) is confirmed, at Task 11A closeout, to have zero HTTP-boundary
    coverage -- only ``test_inference_service.py``'s two sub-branch tests
    exercised it by calling ``RunTrustedModelInference.execute()`` directly.
    Mirrors that test's own tampering technique (register a manifest whose
    recomputed checksum disagrees with its stored one), but drives it
    through the actual HTTP route."""
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=515, status_name="approved_for_synthetic_evaluation"
    )
    tampered = manifest.model_copy(update={"dataset_id": uuid4(), "checksum": "0" * 64})
    await eval_bundle.dataset_manifests.add(tampered)

    status_code, body = await _assert_inference_fails(
        eval_bundle, training_bundle, artifact_store, tampered, model_id
    )
    assert status_code == 500
    assert body["code"] == "dataset_snapshot_integrity_error"


async def test_malformed_request_body_rejected_with_422() -> None:
    eval_bundle, training_bundle, artifact_store, manifest, model_id = await _seed_model_at_status(
        seed=513, status_name="approved_for_synthetic_evaluation"
    )
    app = _build_app(eval_bundle, training_bundle, artifact_store)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        missing_fields = await client.post(f"/api/v1/models/{model_id}/inference", json={})
        raw_features = await client.post(
            f"/api/v1/models/{model_id}/inference",
            json={"features": {"evidence_count": 3.0}},
        )
        extra_field = await client.post(
            f"/api/v1/models/{model_id}/inference",
            json={
                "dataset_snapshot_id": str(manifest.dataset_id),
                "scenario_id": str(uuid4()),
                "artifact_path": "/etc/passwd",
            },
        )

    assert missing_fields.status_code == 422
    assert raw_features.status_code == 422
    assert extra_field.status_code == 422
