"""Integration tests exercising the Phase 4A application services
(``BuildDatasetSnapshot``/``RunBenchmark``) against real in-memory
repository I/O, including the audit-event side effect (ADR-0011).

Mirrors this directory's ``test_assessment_lifecycle.py`` in-process
composition convention -- real seeded/generated data, no mocks -- but
exercises the application-service *classes* themselves (via ``.execute``)
rather than the pure orchestration functions underneath. Prior Phase 4A
test tasks already covered the pure evaluation logic
(``app.evaluation.*``) and each in-memory evaluation repository adapter in
isolation; nobody had yet exercised ``BuildDatasetSnapshot``/``RunBenchmark``
themselves with real repository wiring and the audit-event side effect --
that is the specific gap this file closes.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_evaluation import (
    InMemoryEvaluationRepositoryBundle,
    build_in_memory_evaluation_repository_bundle,
)
from app.clock import FixedClock
from app.evaluation.baseline import RuleBasedPredictorAdapter
from app.evaluation.metrics import MetricsConfig
from app.evaluation.splitting import SplitConfig
from app.features.feature_set import DEFAULT_FEATURE_SET
from app.labeling.label_set import DEFAULT_LABEL_DEFINITION
from app.repositories.errors import RecordNotFoundError
from app.repositories.interfaces import AuditRepository
from app.schemas.enums import AuditAction
from app.scoring.rules import RuleBasedRiskModel
from app.services.commands import BuildDatasetSnapshotCommand, RunBenchmarkCommand
from app.services.evaluation import BuildDatasetSnapshot, RunBenchmark

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)
SCENARIO_COUNT = 40


def _snapshot_command(**overrides: Any) -> BuildDatasetSnapshotCommand:
    defaults: dict[str, Any] = {
        "seed": 7,
        "scenario_count": SCENARIO_COUNT,
        "feature_set_version": DEFAULT_FEATURE_SET.version,
        "label_definition_version": DEFAULT_LABEL_DEFINITION.version,
        "split_config": SplitConfig(),
    }
    defaults.update(overrides)
    return BuildDatasetSnapshotCommand(**defaults)


def _build_run_benchmark(
    eval_bundle: InMemoryEvaluationRepositoryBundle, audit: AuditRepository, clock: FixedClock
) -> RunBenchmark:
    return RunBenchmark(
        eval_bundle.dataset_manifests,
        eval_bundle.benchmark_runs,
        eval_bundle.metric_results,
        eval_bundle.predictions,
        audit,
        RuleBasedPredictorAdapter(RuleBasedRiskModel()),
        clock,
    )


async def test_build_dataset_snapshot_round_trips_via_repository() -> None:
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    clock = FixedClock(start=START_TIME)
    build_snapshot = BuildDatasetSnapshot(eval_bundle.dataset_manifests, clock)

    manifest, warnings = await build_snapshot.execute(_snapshot_command())

    stored = await eval_bundle.dataset_manifests.get(manifest.dataset_id)
    assert stored == manifest
    assert isinstance(warnings, list)


async def test_run_benchmark_returns_completed_result() -> None:
    bundle = build_in_memory_repository_bundle()
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    clock = FixedClock(start=START_TIME)
    build_snapshot = BuildDatasetSnapshot(eval_bundle.dataset_manifests, clock)
    manifest, _warnings = await build_snapshot.execute(_snapshot_command())
    run_benchmark = _build_run_benchmark(eval_bundle, bundle.audit, clock)

    result = await run_benchmark.execute(
        RunBenchmarkCommand(dataset_id=manifest.dataset_id, metrics_config=MetricsConfig())
    )

    assert result.status == "completed"
    assert result.dataset_id == manifest.dataset_id


async def test_run_benchmark_records_exactly_one_audit_event_with_expected_shape() -> None:
    bundle = build_in_memory_repository_bundle()
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    clock = FixedClock(start=START_TIME)
    build_snapshot = BuildDatasetSnapshot(eval_bundle.dataset_manifests, clock)
    manifest, _warnings = await build_snapshot.execute(_snapshot_command())
    run_benchmark = _build_run_benchmark(eval_bundle, bundle.audit, clock)

    result = await run_benchmark.execute(
        RunBenchmarkCommand(dataset_id=manifest.dataset_id, metrics_config=MetricsConfig())
    )

    events = await bundle.audit.list_all()
    assert len(events) == 1
    event = events[0]

    # Confirms this event's shape matches exactly what
    # ``app.audit.service.record_event`` (the single sanctioned construction
    # path for every AuditEvent -- ADR-0004) would produce for this call,
    # since "which function was called" cannot be asserted directly.
    assert event.action == AuditAction.BENCHMARK_RUN_RECORDED
    assert event.subject_type == "BenchmarkRun"
    assert event.subject_id != manifest.dataset_id
    assert event.occurred_at is not None
    assert event.occurred_at == clock.now()
    assert event.is_synthetic is True
    assert event.actor == result.predictor_name
    assert event.actor_type == "benchmark_runner"
    assert event.previous_state is None
    assert event.new_state == result.status
    assert event.ruleset_version == result.predictor_version
    assert isinstance(event.reason, str) and event.reason
    assert event.details == {
        "dataset_id": str(result.dataset_id),
        "benchmark_run_id": str(event.subject_id),
    }

    # The stored benchmark run's own id is exactly this event's subject_id.
    runs = await eval_bundle.benchmark_runs.list()
    assert len(runs) == 1
    assert runs[0].benchmark_run_id == event.subject_id


async def test_run_benchmark_persists_expected_counts_across_all_three_tables() -> None:
    bundle = build_in_memory_repository_bundle()
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    clock = FixedClock(start=START_TIME)
    build_snapshot = BuildDatasetSnapshot(eval_bundle.dataset_manifests, clock)
    manifest, _warnings = await build_snapshot.execute(_snapshot_command())
    run_benchmark = _build_run_benchmark(eval_bundle, bundle.audit, clock)

    result = await run_benchmark.execute(
        RunBenchmarkCommand(dataset_id=manifest.dataset_id, metrics_config=MetricsConfig())
    )

    runs = await eval_bundle.benchmark_runs.list()
    assert len(runs) == 1
    benchmark_run_id = runs[0].benchmark_run_id

    metrics = await eval_bundle.metric_results.list_for_run(benchmark_run_id)
    expected_metric_count = (
        1
        + len(result.metrics_by_split)
        + len(result.subgroup_by_category)
        + len(result.subgroup_by_severity)
    )
    assert len(metrics) == expected_metric_count

    predictions = await eval_bundle.predictions.list_for_run(benchmark_run_id)
    assert len(predictions) == manifest.scenario_count


async def test_run_benchmark_against_unknown_dataset_raises_record_not_found() -> None:
    bundle = build_in_memory_repository_bundle()
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    clock = FixedClock(start=START_TIME)
    run_benchmark = _build_run_benchmark(eval_bundle, bundle.audit, clock)

    with pytest.raises(RecordNotFoundError):
        await run_benchmark.execute(
            RunBenchmarkCommand(dataset_id=uuid4(), metrics_config=MetricsConfig())
        )


async def test_build_dataset_snapshot_same_inputs_yield_different_ids_identical_checksums() -> (
    None
):
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    clock = FixedClock(start=START_TIME)
    build_snapshot = BuildDatasetSnapshot(eval_bundle.dataset_manifests, clock)

    first, _first_warnings = await build_snapshot.execute(_snapshot_command())
    second, _second_warnings = await build_snapshot.execute(_snapshot_command())

    assert first.dataset_id != second.dataset_id
    assert first.checksum == second.checksum
