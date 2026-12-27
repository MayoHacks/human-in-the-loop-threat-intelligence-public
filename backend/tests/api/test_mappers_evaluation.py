"""Round-trip tests for the Phase 4A evaluation mappers (ADR-0011).

Mirrors ``test_mappers_audit.py``'s exact style -- one test per mapper
function, a ``set(type(response).model_fields) == {...}`` field-completeness
assertion, then per-field equality assertions.

**Deviation from the delegating task's literal instruction, noted here
rather than silently resolved:** the task asked for an explicit
``response.disclosure`` non-empty-string assertion "for every one of the
four mappers," including ``metric_result_record_to_response``. Reading
``app/api/v1/schemas/evaluation.py`` (not modified by this task) shows
``MetricResultResponse`` deliberately carries no ``disclosure`` field of its
own -- its own docstring states it is always returned nested inside a
``BenchmarkRunDetailResponse``, whose ``disclosure`` field covers every
metric result attached to that run. Since this task may not modify
``backend/app``, that assertion is omitted for
``metric_result_record_to_response`` alone; the other three mappers each
get the requested disclosure assertion.
"""

from typing import Any
from uuid import uuid4

from app.api.v1.mappers.evaluation import (
    benchmark_run_record_to_summary_response,
    benchmark_run_to_detail_response,
    dataset_manifest_to_response,
    metric_result_record_to_response,
)
from app.api.v1.schemas.evaluation import (
    BenchmarkRunDetailResponse,
    BenchmarkRunSummaryResponse,
    DatasetManifestResponse,
    MetricResultResponse,
)
from app.evaluation.dataset import DISCLOSURE_TEXT
from app.evaluation.metrics import MetricsConfig, MetricsReport, compute_metrics
from app.evaluation.predictor import PredictionOutcome
from app.repositories.evaluation_records import BenchmarkRunRecord, MetricResultRecord
from tests.unit.evaluation.factories import (
    SAMPLE_TIME,
    make_evaluation_case,
    make_manifest,
    make_prediction_result,
)


def _make_metrics_report() -> MetricsReport:
    """A real, non-trivial ``MetricsReport`` computed via ``compute_metrics``
    over one matched case/prediction pair -- not a hand-built stub."""
    scenario_id = uuid4()
    case = make_evaluation_case(scenario_id=scenario_id, label_overrides={"is_positive": True})
    prediction = make_prediction_result(
        scenario_id=scenario_id, outcome=PredictionOutcome.POSITIVE
    )
    return compute_metrics([case], [prediction], MetricsConfig())


def _make_metric_result_record(**overrides: Any) -> MetricResultRecord:
    defaults: dict[str, Any] = {
        "metric_result_id": uuid4(),
        "benchmark_run_id": uuid4(),
        "subgroup": "split:test",
        "metrics": _make_metrics_report(),
        "created_at": SAMPLE_TIME,
    }
    defaults.update(overrides)
    return MetricResultRecord(**defaults)


def _make_benchmark_run_record(**overrides: Any) -> BenchmarkRunRecord:
    defaults: dict[str, Any] = {
        "benchmark_run_id": uuid4(),
        "dataset_id": uuid4(),
        "predictor_name": "rule-based-baseline",
        "predictor_version": "0.1.0",
        "status": "completed",
        "config_manifest": {"decision_threshold": 0.5},
        "environment": {"python_version": "3.12.0"},
        "warnings": [],
        "disclosure": DISCLOSURE_TEXT,
        "created_at": SAMPLE_TIME,
    }
    defaults.update(overrides)
    return BenchmarkRunRecord(**defaults)


def test_dataset_manifest_to_response_exposes_exactly_intended_fields() -> None:
    manifest = make_manifest(scenario_count=10)

    response = dataset_manifest_to_response(manifest)

    assert isinstance(response, DatasetManifestResponse)
    assert set(type(response).model_fields) == {
        "dataset_id",
        "schema_version",
        "generator_name",
        "generator_version",
        "seed",
        "scenario_count",
        "feature_set_version",
        "label_definition_version",
        "created_at",
        "row_count",
        "class_counts",
        "checksum",
        "disclosure",
    }
    assert response.dataset_id == manifest.dataset_id
    assert response.schema_version == manifest.schema_version
    assert response.generator_name == manifest.generator_name
    assert response.generator_version == manifest.generator_version
    assert response.seed == manifest.seed
    assert response.scenario_count == manifest.scenario_count
    assert response.feature_set_version == manifest.feature_set_version
    assert response.label_definition_version == manifest.label_definition_version
    assert response.created_at == manifest.created_at
    assert response.row_count == manifest.row_count
    assert response.class_counts == dict(manifest.class_counts)
    assert response.checksum == manifest.checksum
    assert isinstance(response.disclosure, str) and response.disclosure
    assert response.disclosure == manifest.disclosure


def test_metric_result_record_to_response_exposes_exactly_intended_fields() -> None:
    record = _make_metric_result_record()

    response = metric_result_record_to_response(record)

    assert isinstance(response, MetricResultResponse)
    assert set(type(response).model_fields) == {"subgroup", "metrics"}
    assert response.subgroup == record.subgroup
    assert response.metrics == record.metrics.model_dump(mode="json")


def test_benchmark_run_record_to_summary_response_exposes_exactly_intended_fields() -> None:
    record = _make_benchmark_run_record()

    response = benchmark_run_record_to_summary_response(record)

    assert isinstance(response, BenchmarkRunSummaryResponse)
    assert set(type(response).model_fields) == {
        "benchmark_run_id",
        "dataset_id",
        "predictor_name",
        "predictor_version",
        "status",
        "created_at",
        "disclosure",
    }
    assert response.benchmark_run_id == record.benchmark_run_id
    assert response.dataset_id == record.dataset_id
    assert response.predictor_name == record.predictor_name
    assert response.predictor_version == record.predictor_version
    assert response.status == record.status
    assert response.created_at == record.created_at
    assert isinstance(response.disclosure, str) and response.disclosure
    assert response.disclosure == record.disclosure


def test_benchmark_run_to_detail_response_exposes_exactly_intended_fields() -> None:
    record = _make_benchmark_run_record()
    metric_results = [_make_metric_result_record(benchmark_run_id=record.benchmark_run_id)]

    response = benchmark_run_to_detail_response(record, metric_results)

    assert isinstance(response, BenchmarkRunDetailResponse)
    assert set(type(response).model_fields) == {
        "benchmark_run_id",
        "dataset_id",
        "predictor_name",
        "predictor_version",
        "status",
        "config",
        "environment",
        "warnings",
        "created_at",
        "disclosure",
        "metrics",
    }
    assert response.benchmark_run_id == record.benchmark_run_id
    assert response.dataset_id == record.dataset_id
    assert response.predictor_name == record.predictor_name
    assert response.predictor_version == record.predictor_version
    assert response.status == record.status
    assert response.config == record.config_manifest
    assert response.environment == dict(record.environment)
    assert response.warnings == [warning.model_dump(mode="json") for warning in record.warnings]
    assert response.created_at == record.created_at
    assert isinstance(response.disclosure, str) and response.disclosure
    assert response.disclosure == record.disclosure
    assert len(response.metrics) == len(metric_results)
    assert response.metrics[0].subgroup == metric_results[0].subgroup
    assert response.metrics[0].metrics == metric_results[0].metrics.model_dump(mode="json")
