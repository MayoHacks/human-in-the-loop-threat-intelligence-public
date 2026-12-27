"""HTTP-level tests for the Phase 4B read-only model-governance API
(ADR-0012; Task #6).

Mirrors ``tests/api/test_training_run_endpoints.py``'s conventions: builds
its own isolated ``FastAPI`` app/client per test, seeds real data by running
the actual application services (``StartTrainingRun``, and -- for the
richer lifecycle test -- ``EvaluateTrainedModel``/``MarkModelCandidate``/
``RequestModelApproval``) against in-memory bundles, never a hand-assembled
``ModelManifestRecord``.

Every route under test here is a GET; every test additionally asserts
``response.request.method == "GET"``. A dedicated structural test confirms
no state-changing model-governance route (evaluate/candidate/approve/
reject/retire/inference) exists over HTTP at all, per ADR-0012 Section T.
"""

from datetime import UTC, datetime
from uuid import uuid4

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
from app.repositories.training_records import ModelLifecycleState
from app.scoring.rules import RuleBasedRiskModel
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.training import (
    EvaluateTrainedModel,
    MarkModelCandidate,
    RequestModelApproval,
    StartTrainingRun,
    TrainingRunResult,
)
from app.services.training_commands import (
    EvaluateTrainedModelCommand,
    MarkModelCandidateCommand,
    RequestModelApprovalCommand,
    StartTrainingRunCommand,
)
from app.training.predictor_adapter import TrainedModelPredictorAdapter
from app.training.registry import DEFAULT_TRAINING_CONFIG
from tests.unit.evaluation.factories import make_manifest

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)

_FORBIDDEN_ERROR_SUBSTRINGS = (
    "Traceback",
    "traceback",
    "Error'>",
    "<class '",
    "app.repositories",
    "app.services",
    "app.errors",
    '.py"',
    "line ",
)


def _build_model_api_app(
    evaluation_repositories: InMemoryEvaluationRepositoryBundle,
    training_repositories: InMemoryTrainingRepositoryBundle,
) -> FastAPI:
    return create_app(
        repositories=build_in_memory_repository_bundle(),
        evaluation_repositories=evaluation_repositories,
        training_repositories=training_repositories,
        clock=FixedClock(start=START_TIME),
        risk_model=RuleBasedRiskModel(),
    )


async def _seed_trained_model(
    *, seed: int, scenario_count: int
) -> tuple[
    InMemoryEvaluationRepositoryBundle,
    InMemoryTrainingRepositoryBundle,
    InMemoryArtifactStore,
    TrainingRunResult,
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
            dataset_id=manifest.dataset_id,
            training_config_version=DEFAULT_TRAINING_CONFIG.version,
        )
    )
    return eval_bundle, training_bundle, artifact_store, result


async def _predictor_from_training_result(
    training_bundle: InMemoryTrainingRepositoryBundle,
    artifact_store: InMemoryArtifactStore,
    result: TrainingRunResult,
) -> TrainedModelPredictorAdapter:
    """Reconstructs a ``Predictor`` via the real ``TrustedArtifactLoader``
    (ADR-0012 Task #7) -- the same checksum/manifest-agreement-verified
    path production code uses, never a hand-rolled reconstruction."""
    loader = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        artifact_store,
    )
    loaded = await loader.load(result.model_manifest.model_id)
    return loaded.predictor


async def test_get_model_returns_seeded_manifest_with_trained_status() -> None:
    eval_bundle, training_bundle, _store, result = await _seed_trained_model(
        seed=71, scenario_count=300
    )
    app = _build_model_api_app(eval_bundle, training_bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"/api/v1/models/{result.model_manifest.model_id}")

    assert response.request.method == "GET"
    assert response.status_code == 200
    body = response.json()
    manifest = result.model_manifest
    assert body["model_id"] == str(manifest.model_id)
    assert body["training_run_id"] == str(manifest.training_run_id)
    assert body["algorithm_id"] == manifest.algorithm_id
    assert body["threshold"] == manifest.threshold
    assert body["current_status"] == ModelLifecycleState.TRAINED.value
    assert body["state_version"] == 0
    assert isinstance(body["disclosure"], str) and body["disclosure"]


async def test_get_model_missing_returns_404_record_not_found() -> None:
    eval_bundle, training_bundle, _store, _result = await _seed_trained_model(
        seed=72, scenario_count=300
    )
    app = _build_model_api_app(eval_bundle, training_bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"/api/v1/models/{uuid4()}")

    assert response.request.method == "GET"
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "record_not_found"
    raw = response.text
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in raw, f"leaked {forbidden!r} in 404 body: {raw}"


async def test_list_models_contains_seeded_manifest_summary() -> None:
    eval_bundle, training_bundle, _store, result = await _seed_trained_model(
        seed=73, scenario_count=300
    )
    app = _build_model_api_app(eval_bundle, training_bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/api/v1/models")

    assert response.request.method == "GET"
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body, list)
    assert len(body) == 1
    assert body[0]["model_id"] == str(result.model_manifest.model_id)
    for entry in body:
        assert isinstance(entry["disclosure"], str) and entry["disclosure"]
        # Summary responses never carry the current lifecycle projection.
        assert "current_status" not in entry


async def test_get_model_card_returns_mandatory_narrative_fields() -> None:
    eval_bundle, training_bundle, _store, result = await _seed_trained_model(
        seed=74, scenario_count=300
    )
    app = _build_model_api_app(eval_bundle, training_bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"/api/v1/models/{result.model_manifest.model_id}/card")

    assert response.request.method == "GET"
    assert response.status_code == 200
    body = response.json()
    card = result.model_manifest.model_card
    assert body["model_id"] == str(result.model_manifest.model_id)
    assert body["intended_use"] == card.intended_use
    assert body["limitations"] == card.limitations
    assert body["synthetic_only_statement"] == card.synthetic_only_statement
    assert body["no_real_world_validity_statement"] == card.no_real_world_validity_statement
    assert isinstance(body["disclosure"], str) and body["disclosure"]


async def test_get_model_lifecycle_reflects_full_history_after_evaluate_and_candidate() -> None:
    """Drives the model through TRAINED -> EVALUATED -> CANDIDATE ->
    APPROVED_FOR_SYNTHETIC_EVALUATION via the real application services
    (never over HTTP -- those transitions are CLI-only), then confirms the
    read-only lifecycle route reflects the full, correctly ordered history."""
    eval_bundle, training_bundle, artifact_store, result = await _seed_trained_model(
        seed=75, scenario_count=300
    )
    clock = FixedClock(start=result.training_run.created_at)
    predictor = await _predictor_from_training_result(training_bundle, artifact_store, result)

    evaluate = EvaluateTrainedModel(
        training_bundle.model_manifests,
        eval_bundle.dataset_manifests,
        eval_bundle.benchmark_runs,
        eval_bundle.metric_results,
        eval_bundle.predictions,
        predictor,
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
    projection = await approve.execute(
        RequestModelApprovalCommand(
            model_id=result.model_manifest.model_id, actor="approver-1", rationale="approved"
        )
    )
    assert projection.current_status == ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION

    app = _build_model_api_app(eval_bundle, training_bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"/api/v1/models/{result.model_manifest.model_id}/lifecycle")

    assert response.request.method == "GET"
    assert response.status_code == 200
    body = response.json()
    assert body["current_status"] == ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION.value
    assert body["state_version"] == 3
    assert [event["state_version"] for event in body["events"]] == [0, 1, 2, 3]
    assert [event["new_state"] for event in body["events"]] == [
        ModelLifecycleState.TRAINED.value,
        ModelLifecycleState.EVALUATED.value,
        ModelLifecycleState.CANDIDATE.value,
        ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION.value,
    ]
    for event in body["events"]:
        assert isinstance(event["actor"], str) and event["actor"]
        assert isinstance(event["rationale"], str) and event["rationale"]


async def test_no_model_governance_route_exposes_a_state_changing_operation() -> None:
    """Structural confirmation that no evaluate/candidate/approve/reject/
    retire route exists over HTTP at all -- every state-changing
    model-governance operation stays CLI-only (ADR-0012 Section T). The one
    approved exception, the bounded trusted-inference endpoint, is a real
    route now (Task #7) -- its own dedicated behavior is covered by
    ``tests/api/test_model_inference_endpoint.py``, not here."""
    eval_bundle, training_bundle, _store, result = await _seed_trained_model(
        seed=76, scenario_count=300
    )
    app = _build_model_api_app(eval_bundle, training_bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    model_id = result.model_manifest.model_id
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        responses = [
            await client.post(f"/api/v1/models/{model_id}/evaluate"),
            await client.post(f"/api/v1/models/{model_id}/candidate"),
            await client.post(f"/api/v1/models/{model_id}/approve"),
            await client.post(f"/api/v1/models/{model_id}/reject"),
            await client.post(f"/api/v1/models/{model_id}/retire"),
            await client.post("/api/v1/models", json={}),
            await client.delete(f"/api/v1/models/{model_id}"),
        ]

    for response in responses:
        assert response.status_code in (404, 405), (
            f"{response.request.method} {response.request.url} unexpectedly reachable: "
            f"{response.status_code}"
        )
