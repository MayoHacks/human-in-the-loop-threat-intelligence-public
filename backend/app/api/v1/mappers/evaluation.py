"""Mappers from stored Phase 4A evaluation records to their response DTOs
(ADR-0011).

Deliberate, documented exception to "never re-export a domain type
directly" (the rule ``app.api.v1.mappers.audit`` and every other mapper
module in this package otherwise follows): ``MetricResultResponse.metrics``
and ``BenchmarkRunDetailResponse.warnings`` expose
``MetricsReport``/``EvaluationWarning`` as plain JSON-safe
``dict``/``list[dict]`` structures (via ``model_dump(mode="json")``) rather
than redeclaring every one of ``MetricsReport``'s ~15 fields
(per-K, per-FPR, per-coverage-level nested dicts) as its own DTO field by
field, since that would be pure duplication with no behavioral value. What
crosses the API/domain boundary here is the *shape*, serialized to plain
JSON -- no route or DTO in this codebase ever holds a live ``MetricsReport``
or ``EvaluationWarning`` instance, so the boundary itself is still intact.
"""

from app.api.v1.schemas.evaluation import (
    BenchmarkRunDetailResponse,
    BenchmarkRunSummaryResponse,
    DatasetManifestResponse,
    MetricResultResponse,
)
from app.evaluation.dataset import DatasetManifest
from app.repositories.evaluation_records import BenchmarkRunRecord, MetricResultRecord


def dataset_manifest_to_response(manifest: DatasetManifest) -> DatasetManifestResponse:
    return DatasetManifestResponse(
        dataset_id=manifest.dataset_id,
        schema_version=manifest.schema_version,
        generator_name=manifest.generator_name,
        generator_version=manifest.generator_version,
        seed=manifest.seed,
        scenario_count=manifest.scenario_count,
        feature_set_version=manifest.feature_set_version,
        label_definition_version=manifest.label_definition_version,
        created_at=manifest.created_at,
        row_count=manifest.row_count,
        class_counts=dict(manifest.class_counts),
        checksum=manifest.checksum,
        disclosure=manifest.disclosure,
    )


def metric_result_record_to_response(record: MetricResultRecord) -> MetricResultResponse:
    return MetricResultResponse(
        subgroup=record.subgroup,
        metrics=record.metrics.model_dump(mode="json"),
    )


def benchmark_run_record_to_summary_response(
    record: BenchmarkRunRecord,
) -> BenchmarkRunSummaryResponse:
    return BenchmarkRunSummaryResponse(
        benchmark_run_id=record.benchmark_run_id,
        dataset_id=record.dataset_id,
        predictor_name=record.predictor_name,
        predictor_version=record.predictor_version,
        status=record.status,
        created_at=record.created_at,
        disclosure=record.disclosure,
    )


def benchmark_run_to_detail_response(
    record: BenchmarkRunRecord, metric_results: list[MetricResultRecord]
) -> BenchmarkRunDetailResponse:
    return BenchmarkRunDetailResponse(
        benchmark_run_id=record.benchmark_run_id,
        dataset_id=record.dataset_id,
        predictor_name=record.predictor_name,
        predictor_version=record.predictor_version,
        status=record.status,
        config=record.config_manifest,
        environment=dict(record.environment),
        warnings=[warning.model_dump(mode="json") for warning in record.warnings],
        created_at=record.created_at,
        disclosure=record.disclosure,
        metrics=[metric_result_record_to_response(result) for result in metric_results],
    )
