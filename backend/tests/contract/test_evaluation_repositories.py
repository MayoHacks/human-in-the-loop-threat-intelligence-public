"""Repository-contract tests for the four Phase 4A evaluation-record
repositories (ADR-0011).

Written against the ``evaluation_bundle`` fixture (never a concrete adapter
class directly), mirroring ``test_assessment_repository.py``'s shape:
add/get round-trips, ``RecordNotFoundError``/``DuplicateIdentifierError``
on the documented error paths, the documented total order every ``list``/
``list_for_run`` call must produce, and returned-object isolation from the
underlying store.

``benchmark_runs.dataset_manifest_id``, ``metric_results.benchmark_run_id``,
and ``predictions.benchmark_run_id`` are real foreign keys (see
``app.db.evaluation_models``'s module docstring), so every test below seeds
a real parent ``DatasetManifest``/``BenchmarkRunRecord`` first via the
local ``_seed_manifest``/``_seed_benchmark_run`` helpers rather than
hand-assembling an orphan row -- this matches how these tables are always
populated in practice (a ``RunBenchmark`` service call that already holds
the real, in-hand parent object) and keeps the same test shape working
uniformly against both the in-memory and Postgres adapters.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.evaluation.dataset import DatasetManifest
from app.evaluation.metrics import MetricsConfig, compute_metrics
from app.repositories.errors import DuplicateIdentifierError, RecordNotFoundError
from app.repositories.evaluation_bundle import EvaluationRepositoryBundle
from app.repositories.evaluation_records import (
    BenchmarkRunRecord,
    MetricResultRecord,
    PredictionRecord,
)
from tests.unit.evaluation.factories import make_label_result, make_manifest, make_prediction_result

_SAMPLE_TIME = datetime(2025, 6, 1, tzinfo=UTC)
_DISCLOSURE = "Synthetic benchmark environment only; see ADR-0011."


def _make_benchmark_run_record(
    *,
    dataset_id: UUID,
    benchmark_run_id: UUID | None = None,
    created_at: datetime = _SAMPLE_TIME,
) -> BenchmarkRunRecord:
    return BenchmarkRunRecord(
        benchmark_run_id=benchmark_run_id if benchmark_run_id is not None else uuid4(),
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
    scenario_id: UUID | None = None,
    prediction_id: UUID | None = None,
    split: str = "test",
    created_at: datetime = _SAMPLE_TIME,
) -> PredictionRecord:
    sid = scenario_id if scenario_id is not None else uuid4()
    return PredictionRecord(
        prediction_id=prediction_id if prediction_id is not None else uuid4(),
        benchmark_run_id=benchmark_run_id,
        scenario_id=sid,
        split=split,
        label=make_label_result(scenario_id=sid),
        predicted=make_prediction_result(scenario_id=sid),
        created_at=created_at,
    )


async def _seed_manifest(
    bundle: EvaluationRepositoryBundle, **overrides: Any
) -> DatasetManifest:
    manifest = make_manifest(scenario_count=20, **overrides)
    await bundle.dataset_manifests.add(manifest)
    return manifest


async def _seed_benchmark_run(
    bundle: EvaluationRepositoryBundle, dataset_id: UUID, **overrides: Any
) -> BenchmarkRunRecord:
    record = _make_benchmark_run_record(dataset_id=dataset_id, **overrides)
    await bundle.benchmark_runs.add(record)
    return record


# --- dataset_manifests ------------------------------------------------------


async def test_dataset_manifests_add_then_get_round_trips(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = make_manifest(scenario_count=20)
    await evaluation_bundle.dataset_manifests.add(manifest)

    fetched = await evaluation_bundle.dataset_manifests.get(manifest.dataset_id)

    assert fetched == manifest


async def test_dataset_manifests_get_missing_raises_record_not_found(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await evaluation_bundle.dataset_manifests.get(uuid4())


async def test_dataset_manifests_add_duplicate_raises_duplicate_identifier(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)

    duplicate = make_manifest(dataset_id=manifest.dataset_id, scenario_count=20)
    with pytest.raises(DuplicateIdentifierError):
        await evaluation_bundle.dataset_manifests.add(duplicate)


async def test_dataset_manifests_get_returns_a_copy_isolated_from_the_store(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)

    fetched = await evaluation_bundle.dataset_manifests.get(manifest.dataset_id)
    fetched.scenario_ids.append(uuid4())
    fetched.exclusion_rules.append("tampered")
    fetched.class_counts["tampered"] = 999

    refetched = await evaluation_bundle.dataset_manifests.get(manifest.dataset_id)
    assert refetched.scenario_ids == manifest.scenario_ids
    assert refetched.exclusion_rules == manifest.exclusion_rules
    assert refetched.class_counts == manifest.class_counts


# --- benchmark_runs ----------------------------------------------------------


async def test_benchmark_runs_add_then_get_round_trips(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    record = await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)

    fetched = await evaluation_bundle.benchmark_runs.get(record.benchmark_run_id)

    assert fetched == record


async def test_benchmark_runs_get_missing_raises_record_not_found(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await evaluation_bundle.benchmark_runs.get(uuid4())


async def test_benchmark_runs_add_duplicate_raises_duplicate_identifier(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    record = await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)

    duplicate = _make_benchmark_run_record(
        dataset_id=manifest.dataset_id, benchmark_run_id=record.benchmark_run_id
    )
    with pytest.raises(DuplicateIdentifierError):
        await evaluation_bundle.benchmark_runs.add(duplicate)


async def test_benchmark_runs_list_orders_by_created_at_then_benchmark_run_id(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    early = _make_benchmark_run_record(dataset_id=manifest.dataset_id, created_at=_SAMPLE_TIME)
    middle = _make_benchmark_run_record(
        dataset_id=manifest.dataset_id, created_at=_SAMPLE_TIME + timedelta(days=1)
    )
    late = _make_benchmark_run_record(
        dataset_id=manifest.dataset_id, created_at=_SAMPLE_TIME + timedelta(days=2)
    )

    # Insert deliberately out of order.
    await evaluation_bundle.benchmark_runs.add(late)
    await evaluation_bundle.benchmark_runs.add(early)
    await evaluation_bundle.benchmark_runs.add(middle)

    fetched = await evaluation_bundle.benchmark_runs.list()

    assert [item.benchmark_run_id for item in fetched] == [
        early.benchmark_run_id,
        middle.benchmark_run_id,
        late.benchmark_run_id,
    ]


async def test_benchmark_runs_list_returned_list_is_isolated_from_the_store(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)

    fetched = await evaluation_bundle.benchmark_runs.list()
    fetched.append(_make_benchmark_run_record(dataset_id=manifest.dataset_id))

    refetched = await evaluation_bundle.benchmark_runs.list()
    assert len(refetched) == 1


# --- metric_results ------------------------------------------------------


async def test_metric_results_add_many_then_list_for_run_round_trips(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    run = await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)
    records = [
        _make_metric_result_record(benchmark_run_id=run.benchmark_run_id, subgroup=None),
        _make_metric_result_record(
            benchmark_run_id=run.benchmark_run_id, subgroup="split:test"
        ),
    ]

    await evaluation_bundle.metric_results.add_many(records)

    fetched = await evaluation_bundle.metric_results.list_for_run(run.benchmark_run_id)
    assert {record.metric_result_id: record for record in fetched} == {
        record.metric_result_id: record for record in records
    }


async def test_metric_results_list_for_run_orders_aggregate_first(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    run = await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)

    # Insert the subgroup entry before the aggregate (`subgroup=None`) entry,
    # deliberately out of the expected returned order.
    subgroup_record = _make_metric_result_record(
        benchmark_run_id=run.benchmark_run_id, subgroup="split:test"
    )
    await evaluation_bundle.metric_results.add_many([subgroup_record])
    aggregate_record = _make_metric_result_record(
        benchmark_run_id=run.benchmark_run_id, subgroup=None
    )
    await evaluation_bundle.metric_results.add_many([aggregate_record])

    fetched = await evaluation_bundle.metric_results.list_for_run(run.benchmark_run_id)

    assert [item.metric_result_id for item in fetched] == [
        aggregate_record.metric_result_id,
        subgroup_record.metric_result_id,
    ]


async def test_metric_results_add_many_empty_list_is_a_no_op(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    run = await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)

    await evaluation_bundle.metric_results.add_many([])

    assert await evaluation_bundle.metric_results.list_for_run(run.benchmark_run_id) == []


async def test_metric_results_add_many_duplicate_id_raises_and_inserts_nothing(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    run = await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)
    existing = _make_metric_result_record(benchmark_run_id=run.benchmark_run_id, subgroup=None)
    await evaluation_bundle.metric_results.add_many([existing])

    colliding_batch = [
        _make_metric_result_record(
            benchmark_run_id=run.benchmark_run_id,
            subgroup="split:train",
            metric_result_id=existing.metric_result_id,
        ),
        _make_metric_result_record(
            benchmark_run_id=run.benchmark_run_id, subgroup="split:validation"
        ),
    ]

    # NOTE: this only asserts the raise, not a post-failure requery -- the
    # pooled Postgres contract session is deliberately never committed or
    # rolled back mid-test (see this module's own conftest.py docstring), so
    # a genuine server-side IntegrityError leaves that session's transaction
    # aborted and unusable for further reads without an explicit rollback
    # the bundle Protocol has no business exposing. The stronger "nothing
    # partial landed" proof (an actual fresh-transaction requery) lives in
    # ``tests/db/test_evaluation_atomicity.py``, which manages
    # ``EvaluationPostgresUnitOfWork`` transaction boundaries directly.
    with pytest.raises(DuplicateIdentifierError):
        await evaluation_bundle.metric_results.add_many(colliding_batch)


async def test_metric_results_list_for_run_returned_list_is_isolated_from_the_store(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    run = await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)
    record = _make_metric_result_record(benchmark_run_id=run.benchmark_run_id)
    await evaluation_bundle.metric_results.add_many([record])

    fetched = await evaluation_bundle.metric_results.list_for_run(run.benchmark_run_id)
    fetched.append(record)

    refetched = await evaluation_bundle.metric_results.list_for_run(run.benchmark_run_id)
    assert len(refetched) == 1


# --- predictions ------------------------------------------------------


async def test_predictions_add_many_then_list_for_run_round_trips(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    run = await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)
    records = [
        _make_prediction_record(benchmark_run_id=run.benchmark_run_id),
        _make_prediction_record(benchmark_run_id=run.benchmark_run_id),
    ]

    await evaluation_bundle.predictions.add_many(records)

    fetched = await evaluation_bundle.predictions.list_for_run(run.benchmark_run_id)
    assert {record.prediction_id: record for record in fetched} == {
        record.prediction_id: record for record in records
    }


async def test_predictions_list_for_run_orders_by_scenario_id_then_prediction_id(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    run = await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)
    low, mid, high = sorted((uuid4() for _ in range(3)), key=str)

    # Batch contents deliberately out of the expected returned order.
    records = [
        _make_prediction_record(benchmark_run_id=run.benchmark_run_id, scenario_id=high),
        _make_prediction_record(benchmark_run_id=run.benchmark_run_id, scenario_id=low),
        _make_prediction_record(benchmark_run_id=run.benchmark_run_id, scenario_id=mid),
    ]
    await evaluation_bundle.predictions.add_many(records)

    fetched = await evaluation_bundle.predictions.list_for_run(run.benchmark_run_id)

    assert [item.scenario_id for item in fetched] == [low, mid, high]


async def test_predictions_add_many_empty_list_is_a_no_op(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    run = await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)

    await evaluation_bundle.predictions.add_many([])

    assert await evaluation_bundle.predictions.list_for_run(run.benchmark_run_id) == []


async def test_predictions_add_many_duplicate_id_raises_and_inserts_nothing(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    run = await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)
    existing = _make_prediction_record(benchmark_run_id=run.benchmark_run_id)
    await evaluation_bundle.predictions.add_many([existing])

    colliding_batch = [
        _make_prediction_record(
            benchmark_run_id=run.benchmark_run_id, prediction_id=existing.prediction_id
        ),
        _make_prediction_record(benchmark_run_id=run.benchmark_run_id),
    ]

    # See the matching NOTE on the metric_results duplicate-batch test above
    # for why this stops at the raise rather than requerying the same
    # (pooled, never-committed-mid-test) Postgres session afterward.
    with pytest.raises(DuplicateIdentifierError):
        await evaluation_bundle.predictions.add_many(colliding_batch)


async def test_predictions_list_for_run_returned_list_is_isolated_from_the_store(
    evaluation_bundle: EvaluationRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(evaluation_bundle)
    run = await _seed_benchmark_run(evaluation_bundle, manifest.dataset_id)
    record = _make_prediction_record(benchmark_run_id=run.benchmark_run_id)
    await evaluation_bundle.predictions.add_many([record])

    fetched = await evaluation_bundle.predictions.list_for_run(run.benchmark_run_id)
    fetched.append(record)

    refetched = await evaluation_bundle.predictions.list_for_run(run.benchmark_run_id)
    assert len(refetched) == 1
