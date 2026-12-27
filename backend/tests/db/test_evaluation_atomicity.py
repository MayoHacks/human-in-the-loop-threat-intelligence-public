"""Transaction-boundary atomicity for ``EvaluationPostgresUnitOfWork``
(Phase 4A; ADR-0011).

Mirrors ``tests/db/test_transaction_atomicity.py``'s exact pattern, applied
to ``RunBenchmark.execute``'s (``app.services.evaluation``) realistic
three-table write sequence: ``benchmark_runs.add``, then
``metric_results.add_many``, then ``predictions.add_many``, all inside one
``EvaluationPostgresUnitOfWork`` context that must commit or roll back
together. The in-memory adapter has no transaction concept to test this
against; this is Postgres-only.

A real ``dataset_manifests`` row must exist first, since
``benchmark_runs.dataset_manifest_id`` is a real foreign key (see
``app.db.evaluation_models``'s module docstring) -- ``_seed_manifest``
inserts and commits one via its own, separate
``EvaluationPostgresUnitOfWork`` context before either test below opens the
context actually under test.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.adapters.postgres.evaluation_unit_of_work import EvaluationPostgresUnitOfWork
from app.evaluation.dataset import DatasetManifest
from app.evaluation.metrics import MetricsConfig, compute_metrics
from app.repositories.errors import DuplicateIdentifierError, RecordNotFoundError
from app.repositories.evaluation_records import (
    BenchmarkRunRecord,
    MetricResultRecord,
    PredictionRecord,
)
from tests.db.conftest import MigratedDatabase
from tests.unit.evaluation.factories import make_label_result, make_manifest, make_prediction_result

_SAMPLE_TIME = datetime(2025, 6, 1, tzinfo=UTC)
_DISCLOSURE = "Synthetic benchmark environment only; see ADR-0011."


class _DeliberateFailure(Exception):
    """Raised mid-use-case to simulate a failure between two sequential
    repository writes that must share one transaction."""


def _make_benchmark_run_record(
    *, dataset_id: UUID, created_at: datetime = _SAMPLE_TIME
) -> BenchmarkRunRecord:
    return BenchmarkRunRecord(
        benchmark_run_id=uuid4(),
        dataset_id=dataset_id,
        predictor_name="test-predictor",
        predictor_version="test-1",
        status="completed",
        config_manifest={},
        environment={},
        warnings=[],
        disclosure=_DISCLOSURE,
        created_at=created_at,
    )


def _make_metric_result_record(
    *,
    benchmark_run_id: UUID,
    subgroup: str | None = None,
    metric_result_id: UUID | None = None,
    created_at: datetime = _SAMPLE_TIME,
) -> MetricResultRecord:
    return MetricResultRecord(
        metric_result_id=metric_result_id if metric_result_id is not None else uuid4(),
        benchmark_run_id=benchmark_run_id,
        subgroup=subgroup,
        metrics=compute_metrics([], [], MetricsConfig()),
        created_at=created_at,
    )


def _make_prediction_record(
    *,
    benchmark_run_id: UUID,
    split: str = "test",
    prediction_id: UUID | None = None,
    created_at: datetime = _SAMPLE_TIME,
) -> PredictionRecord:
    scenario_id = uuid4()
    return PredictionRecord(
        prediction_id=prediction_id if prediction_id is not None else uuid4(),
        benchmark_run_id=benchmark_run_id,
        scenario_id=scenario_id,
        split=split,
        label=make_label_result(scenario_id=scenario_id),
        predicted=make_prediction_result(scenario_id=scenario_id),
        created_at=created_at,
    )


async def _seed_manifest(migrated_database: MigratedDatabase) -> DatasetManifest:
    manifest = make_manifest(scenario_count=20)
    async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.dataset_manifests.add(manifest)
    return manifest


async def test_exception_between_metric_results_and_predictions_commits_nothing(
    migrated_database: MigratedDatabase,
) -> None:
    manifest = await _seed_manifest(migrated_database)
    run_record = _make_benchmark_run_record(dataset_id=manifest.dataset_id)
    metric_record = _make_metric_result_record(benchmark_run_id=run_record.benchmark_run_id)

    with pytest.raises(_DeliberateFailure):
        async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.benchmark_runs.add(run_record)
            await bundle.metric_results.add_many([metric_record])
            # In the real use case (RunBenchmark.execute) the next call
            # would be `await bundle.predictions.add_many(...)` -- raising
            # here simulates a failure before that third write ever happens.
            raise _DeliberateFailure("simulated failure before predictions.add_many")

    async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(RecordNotFoundError):
            await bundle.benchmark_runs.get(run_record.benchmark_run_id)
        assert await bundle.metric_results.list_for_run(run_record.benchmark_run_id) == []
        assert await bundle.predictions.list_for_run(run_record.benchmark_run_id) == []
        # The pre-seeded parent manifest itself is untouched by the rollback.
        assert await bundle.dataset_manifests.get(manifest.dataset_id) == manifest


async def test_clean_exit_commits_every_write_in_the_use_case(
    migrated_database: MigratedDatabase,
) -> None:
    manifest = await _seed_manifest(migrated_database)
    run_record = _make_benchmark_run_record(dataset_id=manifest.dataset_id)
    metric_record = _make_metric_result_record(benchmark_run_id=run_record.benchmark_run_id)
    prediction_record = _make_prediction_record(benchmark_run_id=run_record.benchmark_run_id)

    async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.benchmark_runs.add(run_record)
        await bundle.metric_results.add_many([metric_record])
        await bundle.predictions.add_many([prediction_record])

    async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        stored_run = await bundle.benchmark_runs.get(run_record.benchmark_run_id)
        assert stored_run == run_record

        stored_metrics = await bundle.metric_results.list_for_run(run_record.benchmark_run_id)
        assert [item.metric_result_id for item in stored_metrics] == [
            metric_record.metric_result_id
        ]

        stored_predictions = await bundle.predictions.list_for_run(run_record.benchmark_run_id)
        assert [item.prediction_id for item in stored_predictions] == [
            prediction_record.prediction_id
        ]


# --- add_many batch-collision atomicity ------------------------------------
#
# ``PostgresMetricResultRepository.add_many``/``PostgresPredictionRepository
# .add_many`` issue one multi-row INSERT per batch, so a colliding id
# anywhere in the batch must leave the WHOLE batch uncommitted. The pooled
# session `contract/test_evaluation_repositories.py` uses for its own
# duplicate-batch tests is deliberately never committed or rolled back
# mid-test, so a genuine server-side IntegrityError there leaves that
# session's transaction aborted and unusable for a post-failure requery
# (Postgres itself refuses further statements in an aborted transaction
# block until a ROLLBACK). ``EvaluationPostgresUnitOfWork`` manages that
# transaction boundary explicitly (``__aexit__`` rolls back on any
# exception), so the two tests below prove the same "nothing partial
# landed" guarantee the way ``test_exception_between_metric_results_and_
# predictions_commits_nothing`` above does: a failing attempt inside one
# ``async with`` block, then a fresh context confirming nothing from that
# attempt persisted.


async def test_metric_results_add_many_batch_collision_leaves_nothing_from_that_batch(
    migrated_database: MigratedDatabase,
) -> None:
    manifest = await _seed_manifest(migrated_database)
    run_record = _make_benchmark_run_record(dataset_id=manifest.dataset_id)
    existing = _make_metric_result_record(benchmark_run_id=run_record.benchmark_run_id)

    async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.benchmark_runs.add(run_record)
        await bundle.metric_results.add_many([existing])

    colliding_batch = [
        _make_metric_result_record(
            benchmark_run_id=run_record.benchmark_run_id,
            subgroup="split:train",
            metric_result_id=existing.metric_result_id,
        ),
        _make_metric_result_record(
            benchmark_run_id=run_record.benchmark_run_id, subgroup="split:validation"
        ),
    ]
    with pytest.raises(DuplicateIdentifierError):
        async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.metric_results.add_many(colliding_batch)

    async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        remaining = await bundle.metric_results.list_for_run(run_record.benchmark_run_id)
        assert [item.metric_result_id for item in remaining] == [existing.metric_result_id]


async def test_predictions_add_many_batch_collision_leaves_nothing_from_that_batch(
    migrated_database: MigratedDatabase,
) -> None:
    manifest = await _seed_manifest(migrated_database)
    run_record = _make_benchmark_run_record(dataset_id=manifest.dataset_id)
    existing = _make_prediction_record(benchmark_run_id=run_record.benchmark_run_id)

    async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.benchmark_runs.add(run_record)
        await bundle.predictions.add_many([existing])

    colliding_batch = [
        _make_prediction_record(
            benchmark_run_id=run_record.benchmark_run_id, prediction_id=existing.prediction_id
        ),
        _make_prediction_record(benchmark_run_id=run_record.benchmark_run_id),
    ]
    with pytest.raises(DuplicateIdentifierError):
        async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.predictions.add_many(colliding_batch)

    async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        remaining = await bundle.predictions.list_for_run(run_record.benchmark_run_id)
        assert [item.prediction_id for item in remaining] == [existing.prediction_id]
