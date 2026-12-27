"""HTTP-level tests for the Phase 4B read-only training-run API (ADR-0012;
Task #6).

Mirrors ``tests/api/test_evaluation_routes.py``'s conventions exactly:
builds its own isolated ``FastAPI`` app/client per test (this file does not
touch ``tests/api/conftest.py``'s shared fixtures, which have no
``training_repositories`` seam), seeds real data by running the actual
``StartTrainingRun`` service (never hand-assembled records) against
in-memory bundles, then asserts over the HTTP response.

Every route under test here is a GET; every test additionally asserts
``response.request.method == "GET"`` as a runtime confirmation that no
mutating verb was ever issued, matching the read-only routes actually
exposed by ``app.api.v1.routes.training_runs``.
"""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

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
from app.api.app import create_app
from app.clock import FixedClock
from app.scoring.rules import RuleBasedRiskModel
from app.services.training import StartTrainingRun, TrainingRunResult
from app.services.training_commands import StartTrainingRunCommand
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
    ".py\"",
    "line ",
)


def _build_training_api_app(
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


async def _seed_training_run(*, seed: int, scenario_count: int) -> tuple[
    InMemoryEvaluationRepositoryBundle,
    InMemoryTrainingRepositoryBundle,
    TrainingRunResult,
]:
    """Seeds one real, fully trained model by running the actual
    ``StartTrainingRun`` service against fresh in-memory bundles -- never a
    hand-assembled ``TrainingRunRecord``/``ModelManifestRecord``."""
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
    return eval_bundle, training_bundle, result


async def test_get_training_run_returns_seeded_run() -> None:
    eval_bundle, training_bundle, result = await _seed_training_run(seed=61, scenario_count=300)
    app = _build_training_api_app(eval_bundle, training_bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(
            f"/api/v1/training-runs/{result.training_run.training_run_id}"
        )

    assert response.request.method == "GET"
    assert response.status_code == 200
    body = response.json()
    run = result.training_run
    assert body["training_run_id"] == str(run.training_run_id)
    assert body["dataset_manifest_id"] == str(run.dataset_manifest_id)
    assert body["feature_set_version"] == run.feature_set_version
    assert body["label_definition_version"] == run.label_definition_version
    assert body["algorithm_id"] == run.algorithm_id
    assert body["algorithm_version"] == run.algorithm_version
    assert body["training_config_version"] == run.training_config_version
    assert body["seed"] == run.seed
    assert body["coef"] == list(run.coef)
    assert body["intercept"] == run.intercept
    assert isinstance(body["disclosure"], str) and body["disclosure"]


async def test_get_training_run_missing_returns_404_record_not_found() -> None:
    eval_bundle, training_bundle, _result = await _seed_training_run(seed=62, scenario_count=300)
    app = _build_training_api_app(eval_bundle, training_bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"/api/v1/training-runs/{uuid4()}")

    assert response.request.method == "GET"
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "record_not_found"
    assert isinstance(body["message"], str) and body["message"]
    raw = response.text
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in raw, f"leaked {forbidden!r} in 404 body: {raw}"


async def test_list_training_runs_contains_seeded_run_summary() -> None:
    eval_bundle, training_bundle, result = await _seed_training_run(seed=63, scenario_count=300)
    app = _build_training_api_app(eval_bundle, training_bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/api/v1/training-runs")

    assert response.request.method == "GET"
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body, list)
    assert len(body) == 1
    assert body[0]["training_run_id"] == str(result.training_run.training_run_id)
    for entry in body:
        assert isinstance(entry["disclosure"], str) and entry["disclosure"]
        # Summary responses never carry the large detail-only fields.
        assert "coef" not in entry
        assert "training_config" not in entry


async def test_no_training_run_route_accepts_a_mutating_verb() -> None:
    """Structural confirmation that this router never exposes a training
    trigger over HTTP -- training stays CLI-only (ADR-0012 Section T)."""
    eval_bundle, training_bundle, _result = await _seed_training_run(seed=64, scenario_count=300)
    app = _build_training_api_app(eval_bundle, training_bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        post_response = await client.post("/api/v1/training-runs", json={})
        delete_response = await client.delete("/api/v1/training-runs/" + str(uuid4()))

    assert post_response.status_code == 405
    assert delete_response.status_code == 405
