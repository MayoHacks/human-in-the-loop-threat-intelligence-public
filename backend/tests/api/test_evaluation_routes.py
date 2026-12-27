"""HTTP-level tests for the Phase 4A read-only evaluation API (ADR-0011).

Builds its own isolated ``FastAPI`` app/client per test rather than using
``tests/api/conftest.py``'s shared ``api_app``/``api_client`` fixtures --
those fixtures have no ``evaluation_repositories`` seam, and this file
deliberately does not modify that shared fixture file (see the delegating
task). ``_build_evaluation_api_app`` mirrors that conftest's own
``_build_api_app`` shape, adding the ``evaluation_repositories=...`` kwarg,
and every client is constructed the same way ``api_client`` builds its own
(``httpx.AsyncClient`` over ``ASGITransport``, ``raise_app_exceptions=False``,
no bound port).

Every route under test here is a GET; every test additionally asserts
``response.request.method == "GET"`` as a runtime confirmation (not merely
an assumption from never having typed ``.post(``) that no mutating verb was
ever issued in this file, matching the read-only routes actually exposed by
``app.api.v1.routes.evaluation``.
"""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_evaluation import (
    InMemoryEvaluationRepositoryBundle,
    build_in_memory_evaluation_repository_bundle,
)
from app.api.app import create_app
from app.clock import FixedClock
from app.evaluation.dataset import DISCLOSURE_TEXT, DatasetManifest
from app.evaluation.metrics import MetricsConfig, MetricsReport, compute_metrics
from app.evaluation.predictor import PredictionOutcome
from app.repositories.evaluation_records import BenchmarkRunRecord, MetricResultRecord
from app.scoring.rules import RuleBasedRiskModel
from tests.unit.evaluation.factories import (
    make_evaluation_case,
    make_manifest,
    make_prediction_result,
)

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)

_FORBIDDEN_ERROR_SUBSTRINGS = (
    "Traceback",
    "traceback",
    "Error'>",
    "<class '",
    "app.repositories",
    "app.services",
    "app.review",
    "app.errors",
    ".py\"",
    "line ",
)


def _build_evaluation_api_app(
    evaluation_repositories: InMemoryEvaluationRepositoryBundle,
    clock: FixedClock | None = None,
) -> FastAPI:
    return create_app(
        repositories=build_in_memory_repository_bundle(),
        evaluation_repositories=evaluation_repositories,
        clock=clock or FixedClock(start=START_TIME),
        risk_model=RuleBasedRiskModel(),
    )


def _make_metrics_report() -> MetricsReport:
    scenario_id = uuid4()
    case = make_evaluation_case(scenario_id=scenario_id, label_overrides={"is_positive": True})
    prediction = make_prediction_result(
        scenario_id=scenario_id, outcome=PredictionOutcome.POSITIVE
    )
    return compute_metrics([case], [prediction], MetricsConfig())


async def _seed_bundle() -> tuple[
    InMemoryEvaluationRepositoryBundle,
    DatasetManifest,
    BenchmarkRunRecord,
    list[MetricResultRecord],
]:
    """Seeds a fresh ``InMemoryEvaluationRepositoryBundle`` directly with one
    ``DatasetManifest``, one ``BenchmarkRunRecord``, and two
    ``MetricResultRecord``s, returning the bundle plus each seeded object so
    tests can assert the HTTP response matches exactly."""
    bundle = build_in_memory_evaluation_repository_bundle()

    manifest = make_manifest(scenario_count=5)
    await bundle.dataset_manifests.add(manifest)

    run = BenchmarkRunRecord(
        benchmark_run_id=uuid4(),
        dataset_id=manifest.dataset_id,
        predictor_name="rule-based-baseline",
        predictor_version="0.1.0",
        status="completed",
        config_manifest={"decision_threshold": 0.5},
        environment={"python_version": "3.12.0"},
        warnings=[],
        disclosure=DISCLOSURE_TEXT,
        created_at=START_TIME,
    )
    await bundle.benchmark_runs.add(run)

    metrics = [
        MetricResultRecord(
            metric_result_id=uuid4(),
            benchmark_run_id=run.benchmark_run_id,
            subgroup=None,
            metrics=_make_metrics_report(),
            created_at=START_TIME,
        ),
        MetricResultRecord(
            metric_result_id=uuid4(),
            benchmark_run_id=run.benchmark_run_id,
            subgroup="split:test",
            metrics=_make_metrics_report(),
            created_at=START_TIME,
        ),
    ]
    await bundle.metric_results.add_many(metrics)

    return bundle, manifest, run, metrics


async def test_get_dataset_manifest_returns_seeded_manifest() -> None:
    bundle, manifest, _run, _metrics = await _seed_bundle()
    app = _build_evaluation_api_app(bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"/api/v1/evaluation/dataset-manifests/{manifest.dataset_id}")

    assert response.request.method == "GET"
    assert response.status_code == 200
    body = response.json()
    assert body["dataset_id"] == str(manifest.dataset_id)
    assert body["schema_version"] == manifest.schema_version
    assert body["generator_name"] == manifest.generator_name
    assert body["generator_version"] == manifest.generator_version
    assert body["seed"] == manifest.seed
    assert body["scenario_count"] == manifest.scenario_count
    assert body["feature_set_version"] == manifest.feature_set_version
    assert body["label_definition_version"] == manifest.label_definition_version
    assert body["row_count"] == manifest.row_count
    assert body["class_counts"] == dict(manifest.class_counts)
    assert body["checksum"] == manifest.checksum
    assert isinstance(body["disclosure"], str) and body["disclosure"]


async def test_get_dataset_manifest_missing_returns_404_record_not_found() -> None:
    bundle, _manifest, _run, _metrics = await _seed_bundle()
    app = _build_evaluation_api_app(bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"/api/v1/evaluation/dataset-manifests/{uuid4()}")

    assert response.request.method == "GET"
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "record_not_found"
    assert isinstance(body["message"], str) and body["message"]
    raw = response.text
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in raw, f"leaked {forbidden!r} in 404 body: {raw}"


async def test_get_benchmark_run_returns_seeded_run_with_metrics() -> None:
    bundle, _manifest, run, metrics = await _seed_bundle()
    app = _build_evaluation_api_app(bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"/api/v1/evaluation/benchmark-runs/{run.benchmark_run_id}")

    assert response.request.method == "GET"
    assert response.status_code == 200
    body = response.json()
    assert body["benchmark_run_id"] == str(run.benchmark_run_id)
    assert body["dataset_id"] == str(run.dataset_id)
    assert body["predictor_name"] == run.predictor_name
    assert body["predictor_version"] == run.predictor_version
    assert body["status"] == run.status
    assert len(body["metrics"]) == len(metrics)
    assert isinstance(body["disclosure"], str) and body["disclosure"]


async def test_get_benchmark_run_missing_returns_404_record_not_found() -> None:
    bundle, _manifest, _run, _metrics = await _seed_bundle()
    app = _build_evaluation_api_app(bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"/api/v1/evaluation/benchmark-runs/{uuid4()}")

    assert response.request.method == "GET"
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "record_not_found"
    raw = response.text
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in raw, f"leaked {forbidden!r} in 404 body: {raw}"


async def test_list_benchmark_runs_contains_seeded_run_summary() -> None:
    bundle, _manifest, run, _metrics = await _seed_bundle()
    app = _build_evaluation_api_app(bundle)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/api/v1/evaluation/benchmark-runs")

    assert response.request.method == "GET"
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body, list)
    assert len(body) == 1
    assert body[0]["benchmark_run_id"] == str(run.benchmark_run_id)
    for entry in body:
        assert isinstance(entry["disclosure"], str) and entry["disclosure"]
