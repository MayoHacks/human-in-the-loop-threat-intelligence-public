"""Pure domain-model <-> row conversions for the four Phase 4A
evaluation-record tables (ADR-0011).

Sibling to ``app.adapters.postgres.mappers``, not a modification of it:
same style, same rules, applied to the ``dataset_manifests``,
``benchmark_runs``, ``metric_results``, and ``predictions`` tables in
``app.db.evaluation_models`` instead of the six Phase 3B aggregate tables.
No I/O here -- every function is a plain, synchronous transformation.
``*_to_row`` builds the ``dict[str, Any]`` passed to ``sqlalchemy.insert(...)
.values(**row)``/``.values([...])``; ``row_to_*`` rebuilds the frozen
Pydantic domain type from a ``sqlalchemy.RowMapping``.

Top-level scalar columns (a primary-key ``UUID``, a ``TIMESTAMP(timezone=
True)``) are passed as native Python ``uuid.UUID``/``datetime.datetime``
objects in both directions. Nested Pydantic submodels and free-form
containers stored in a ``JSONB`` column go through that submodel's own
``model_dump(mode="json")`` on write and ``SubModel.model_validate(...)``
on read -- never a manual field-by-field string conversion of a whole
nested structure. Two fields need more than that:

- ``DatasetManifest.split_assignments`` (``dict[UUID, SplitName]``) has
  non-JSON-safe ``UUID`` keys, so it is written as
  ``{str(k): v.value for k, v in ...}`` and read back as
  ``{UUID(k): SplitName(v) for k, v in ...}``, rather than routed through a
  submodel's own ``model_dump``/``model_validate`` (there is no submodel
  here -- this is a bare ``dict``).
- ``BenchmarkRunRecord.dataset_id`` is the domain field name, but the
  column is ``dataset_manifest_id`` (see ``app.db.evaluation_models``'s
  module docstring on why this table gets a real foreign key); both
  directions map the name explicitly rather than relying on identical
  naming.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import RowMapping

from app.evaluation.dataset import DatasetManifest
from app.evaluation.metrics import MetricsReport
from app.evaluation.predictor import PredictionResult
from app.evaluation.splitting import SplitConfig, SplitName
from app.evaluation.warnings import EvaluationWarning
from app.labeling.labels import LabelResult
from app.repositories.evaluation_records import (
    BenchmarkRunRecord,
    MetricResultRecord,
    PredictionRecord,
)
from app.schemas.provenance import Provenance


def dataset_manifest_to_row(manifest: DatasetManifest) -> dict[str, Any]:
    return {
        "dataset_id": manifest.dataset_id,
        "schema_version": manifest.schema_version,
        "generator_name": manifest.generator_name,
        "generator_version": manifest.generator_version,
        "seed": manifest.seed,
        "scenario_count": manifest.scenario_count,
        "scenario_ids": [str(sid) for sid in manifest.scenario_ids],
        "feature_set_version": manifest.feature_set_version,
        "label_definition_version": manifest.label_definition_version,
        "created_at": manifest.created_at,
        "row_count": manifest.row_count,
        "class_counts": dict(manifest.class_counts),
        "split_assignments": {
            str(scenario_id): split_name.value
            for scenario_id, split_name in manifest.split_assignments.items()
        },
        "split_config": manifest.split_config.model_dump(mode="json"),
        "exclusion_rules": list(manifest.exclusion_rules),
        "checksum": manifest.checksum,
        "provenance": manifest.provenance.model_dump(mode="json"),
        "disclosure": manifest.disclosure,
    }


def row_to_dataset_manifest(row: RowMapping) -> DatasetManifest:
    return DatasetManifest(
        dataset_id=row["dataset_id"],
        schema_version=row["schema_version"],
        generator_name=row["generator_name"],
        generator_version=row["generator_version"],
        seed=row["seed"],
        scenario_count=row["scenario_count"],
        scenario_ids=[UUID(sid) for sid in row["scenario_ids"]],
        feature_set_version=row["feature_set_version"],
        label_definition_version=row["label_definition_version"],
        created_at=row["created_at"],
        row_count=row["row_count"],
        class_counts=dict(row["class_counts"]),
        split_assignments={
            UUID(scenario_id): SplitName(split_name)
            for scenario_id, split_name in row["split_assignments"].items()
        },
        split_config=SplitConfig.model_validate(row["split_config"]),
        exclusion_rules=list(row["exclusion_rules"]),
        checksum=row["checksum"],
        provenance=Provenance.model_validate(row["provenance"]),
        disclosure=row["disclosure"],
    )


def benchmark_run_record_to_row(record: BenchmarkRunRecord) -> dict[str, Any]:
    return {
        "benchmark_run_id": record.benchmark_run_id,
        "dataset_manifest_id": record.dataset_id,
        "predictor_name": record.predictor_name,
        "predictor_version": record.predictor_version,
        "status": record.status,
        "config": dict(record.config_manifest),
        "environment": dict(record.environment),
        "warnings": [warning.model_dump(mode="json") for warning in record.warnings],
        "disclosure": record.disclosure,
        "created_at": record.created_at,
    }


def row_to_benchmark_run_record(row: RowMapping) -> BenchmarkRunRecord:
    return BenchmarkRunRecord(
        benchmark_run_id=row["benchmark_run_id"],
        dataset_id=row["dataset_manifest_id"],
        predictor_name=row["predictor_name"],
        predictor_version=row["predictor_version"],
        status=row["status"],
        config_manifest=dict(row["config"]),
        environment=dict(row["environment"]),
        warnings=[EvaluationWarning.model_validate(warning) for warning in row["warnings"]],
        disclosure=row["disclosure"],
        created_at=row["created_at"],
    )


def metric_result_record_to_row(record: MetricResultRecord) -> dict[str, Any]:
    return {
        "metric_result_id": record.metric_result_id,
        "benchmark_run_id": record.benchmark_run_id,
        "subgroup": record.subgroup,
        "metrics": record.metrics.model_dump(mode="json"),
        "created_at": record.created_at,
    }


def row_to_metric_result_record(row: RowMapping) -> MetricResultRecord:
    return MetricResultRecord(
        metric_result_id=row["metric_result_id"],
        benchmark_run_id=row["benchmark_run_id"],
        subgroup=row["subgroup"],
        metrics=MetricsReport.model_validate(row["metrics"]),
        created_at=row["created_at"],
    )


def prediction_record_to_row(record: PredictionRecord) -> dict[str, Any]:
    return {
        "prediction_id": record.prediction_id,
        "benchmark_run_id": record.benchmark_run_id,
        "scenario_id": record.scenario_id,
        "split": record.split,
        "label": record.label.model_dump(mode="json"),
        "predicted": record.predicted.model_dump(mode="json"),
        "created_at": record.created_at,
    }


def row_to_prediction_record(row: RowMapping) -> PredictionRecord:
    return PredictionRecord(
        prediction_id=row["prediction_id"],
        benchmark_run_id=row["benchmark_run_id"],
        scenario_id=row["scenario_id"],
        split=row["split"],
        label=LabelResult.model_validate(row["label"]),
        predicted=PredictionResult.model_validate(row["predicted"]),
        created_at=row["created_at"],
    )
