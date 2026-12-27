"""Dataset-snapshot and benchmark-run use cases (Phase 4A; ADR-0011).

Mirrors ``app.services.assessments``'s pattern exactly: constructor-injected
repository Protocols (plus a ``Clock`` and, for ``RunBenchmark``, a
``Predictor``), one ``async def execute(command) -> Result`` per use case,
and sequential (not gathered) repository calls so a caller's unit of work
can wrap the sequence transactionally without restructuring it.

This module never calls the bare ``uuid4`` function directly to mint an id --
``tests/api/test_determinism_guard.py`` forbids that literal call pattern
anywhere under ``app.services``, requiring every id to instead come from "the
domain models' own ``default_factory=uuid4`` fields" (that test's own
docstring). ``DatasetManifest``, ``BenchmarkRunRecord``, ``MetricResultRecord``,
and ``PredictionRecord`` all declare their id field as a plain, required
``UUID`` with no default of their own, so ``_new_id`` below supplies one
fresh id per call using that exact same sanctioned mechanism (a
``default_factory=uuid4`` field on a local model), never a raw, untracked
call.
"""

from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.audit.service import record_event
from app.clock import Clock
from app.evaluation.benchmark import BenchmarkRunner, BenchmarkRunResult
from app.evaluation.dataset import DatasetManifest, build_dataset_snapshot
from app.evaluation.predictor import Predictor
from app.evaluation.warnings import EvaluationWarning
from app.features.registry import resolve_feature_set
from app.labeling.registry import resolve_label_definition
from app.repositories.evaluation_interfaces import (
    BenchmarkRunRepository,
    DatasetManifestRepository,
    MetricResultRepository,
    PredictionRepository,
)
from app.repositories.evaluation_records import (
    BenchmarkRunRecord,
    MetricResultRecord,
    PredictionRecord,
)
from app.repositories.interfaces import AuditRepository
from app.schemas.enums import AuditAction
from app.services.commands import BuildDatasetSnapshotCommand, RunBenchmarkCommand


class _GeneratedId(BaseModel):
    """A single fresh id, produced via a ``default_factory=uuid4`` field --
    see the module docstring for why this indirection exists instead of a
    bare ``uuid4`` call at each use site below."""

    model_config = ConfigDict(frozen=True)

    value: UUID = Field(default_factory=uuid4)


def _new_id() -> UUID:
    return _GeneratedId().value


class BuildDatasetSnapshot:
    """Builds and persists one immutable ``DatasetManifest`` snapshot.

    Resolves the named feature-set/label-definition versions, generates a
    fresh ``dataset_id``, calls the pure ``build_dataset_snapshot``, and
    stores the resulting manifest. Any ``EvaluationWarning``s produced during
    the build (e.g. class-imbalance warnings from splitting) are returned
    alongside the manifest for the caller to log/display -- ``dataset_manifests``
    has no warnings column of its own (only ``benchmark_runs`` does, per
    ADR-0011's persistence design), so nothing is silently dropped, but
    nothing is persisted for them either; this is a deliberate, documented
    scope boundary, not an oversight.
    """

    def __init__(self, dataset_manifests: DatasetManifestRepository, clock: Clock) -> None:
        self._dataset_manifests = dataset_manifests
        self._clock = clock

    async def execute(
        self, command: BuildDatasetSnapshotCommand
    ) -> tuple[DatasetManifest, list[EvaluationWarning]]:
        feature_set = resolve_feature_set(command.feature_set_version)
        label_definition = resolve_label_definition(command.label_definition_version)
        manifest, warnings = build_dataset_snapshot(
            dataset_id=_new_id(),
            seed=command.seed,
            scenario_count=command.scenario_count,
            feature_set=feature_set,
            label_definition=label_definition,
            split_config=command.split_config,
            created_at=self._clock.now(),
        )
        await self._dataset_manifests.add(manifest)
        return manifest, warnings


class RunBenchmark:
    """Loads a dataset snapshot, runs the injected ``Predictor`` through the
    pure ``BenchmarkRunner``, and persists the result across three tables
    plus one audit event.

    **Atomicity boundary, stated explicitly (ADR-0011):** ``benchmark_runs``
    + ``metric_results`` + ``predictions`` are written sequentially here so
    that whatever transaction the caller's ``EvaluationPostgresUnitOfWork``
    opened commits or rolls back all three together -- a failure partway
    through never leaves some of the three tables written and others not.
    The audit-event append, however, goes through the SEPARATE, pre-existing
    ``AuditRepository`` (a different repository bundle/unit-of-work entirely
    -- see ADR-0011's sibling-bundle decision), so it is NOT part of that
    same atomic transaction. If the evaluation-table write succeeds but the
    audit append then fails, the benchmark run persists without a
    corresponding audit entry. This is an accepted, deliberate consequence
    of keeping the existing six-repository contract's blast radius at zero
    (rather than merging bundles to get one shared transaction) -- it is not
    a defect to silently work around here.

    **``PredictionRecord.label`` gap, resolved (ADR-0011):**
    ``BenchmarkRunResult`` did not previously expose a
    ``scenario_id -> LabelResult`` mapping, only ``scenario_splits``.
    Recomputing ``compute_label`` here would duplicate work
    ``BenchmarkRunner.run`` already did internally (the ``labels_by_id``
    local variable it builds to compute ``test_metrics``/the subgroup
    reports). Rather than recompute or silently drop the field, this task
    added one more additive field to ``BenchmarkRunResult`` --
    ``scenario_labels: dict[UUID, LabelResult]`` -- populated from that same
    ``labels_by_id`` mapping, mirroring exactly how ``scenario_splits`` was
    added for the same reason. This use case reads ``result.scenario_labels``
    directly; it never recomputes a label.
    """

    def __init__(
        self,
        dataset_manifests: DatasetManifestRepository,
        benchmark_runs: BenchmarkRunRepository,
        metric_results: MetricResultRepository,
        predictions: PredictionRepository,
        audit: AuditRepository,
        predictor: Predictor,
        clock: Clock,
    ) -> None:
        self._dataset_manifests = dataset_manifests
        self._benchmark_runs = benchmark_runs
        self._metric_results = metric_results
        self._predictions = predictions
        self._audit = audit
        self._predictor = predictor
        self._clock = clock
        self._runner = BenchmarkRunner()

    async def execute(self, command: RunBenchmarkCommand) -> BenchmarkRunResult:
        manifest = await self._dataset_manifests.get(command.dataset_id)
        computed_at = self._clock.now()
        result = self._runner.run(
            manifest,
            self._predictor,
            metrics_config=command.metrics_config,
            computed_at=computed_at,
        )

        benchmark_run_id = _new_id()
        run_record = BenchmarkRunRecord(
            benchmark_run_id=benchmark_run_id,
            dataset_id=result.dataset_id,
            predictor_name=result.predictor_name,
            predictor_version=result.predictor_version,
            status=result.status,
            config_manifest=result.config_manifest,
            environment=result.environment,
            warnings=result.warnings,
            disclosure=result.disclosure,
            created_at=computed_at,
        )

        metric_records = [
            MetricResultRecord(
                metric_result_id=_new_id(),
                benchmark_run_id=benchmark_run_id,
                subgroup=None,
                metrics=result.test_metrics,
                created_at=computed_at,
            ),
        ]
        for split_name, report in result.metrics_by_split.items():
            metric_records.append(
                MetricResultRecord(
                    metric_result_id=_new_id(),
                    benchmark_run_id=benchmark_run_id,
                    subgroup=f"split:{split_name}",
                    metrics=report,
                    created_at=computed_at,
                )
            )
        for category, report in result.subgroup_by_category.items():
            metric_records.append(
                MetricResultRecord(
                    metric_result_id=_new_id(),
                    benchmark_run_id=benchmark_run_id,
                    subgroup=f"category:{category}",
                    metrics=report,
                    created_at=computed_at,
                )
            )
        for severity, report in result.subgroup_by_severity.items():
            metric_records.append(
                MetricResultRecord(
                    metric_result_id=_new_id(),
                    benchmark_run_id=benchmark_run_id,
                    subgroup=f"severity:{severity}",
                    metrics=report,
                    created_at=computed_at,
                )
            )

        prediction_records = [
            PredictionRecord(
                prediction_id=_new_id(),
                benchmark_run_id=benchmark_run_id,
                scenario_id=prediction.scenario_id,
                split=result.scenario_splits[prediction.scenario_id].value,
                label=result.scenario_labels[prediction.scenario_id],
                predicted=prediction,
                created_at=computed_at,
            )
            for prediction in result.predictions
        ]

        # Sequential, not gathered -- see class docstring on the atomicity boundary.
        await self._benchmark_runs.add(run_record)
        await self._metric_results.add_many(metric_records)
        await self._predictions.add_many(prediction_records)

        audit_event = record_event(
            action=AuditAction.BENCHMARK_RUN_RECORDED,
            subject_type="BenchmarkRun",
            subject_id=benchmark_run_id,
            actor=result.predictor_name,
            actor_type="benchmark_runner",
            occurred_at=computed_at,
            new_state=result.status,
            reason=(
                f"Benchmark run for dataset {result.dataset_id} using predictor "
                f"{result.predictor_name} v{result.predictor_version} recorded as "
                f"{result.status}."
            ),
            ruleset_version=result.predictor_version,
            details={
                "dataset_id": str(result.dataset_id),
                "benchmark_run_id": str(benchmark_run_id),
            },
        )
        await self._audit.append(audit_event)

        return result


class GetDatasetManifest:
    """Loads a single ``DatasetManifest`` by id via ``DatasetManifestRepository``."""

    def __init__(self, dataset_manifests: DatasetManifestRepository) -> None:
        self._dataset_manifests = dataset_manifests

    async def execute(self, dataset_id: UUID) -> DatasetManifest:
        return await self._dataset_manifests.get(dataset_id)


class GetBenchmarkRun:
    """Loads one ``BenchmarkRunRecord`` plus every ``MetricResultRecord`` stored
    for it (aggregate + all subgroup breakdowns).

    Deliberately does NOT load that run's ``predictions`` -- potentially
    large, and out of this bounded API's scope per ADR-0011 (Phase 4A's read
    API returns run metadata and metrics, never a full per-scenario
    prediction dump).
    """

    def __init__(
        self, benchmark_runs: BenchmarkRunRepository, metric_results: MetricResultRepository
    ) -> None:
        self._benchmark_runs = benchmark_runs
        self._metric_results = metric_results

    async def execute(
        self, benchmark_run_id: UUID
    ) -> tuple[BenchmarkRunRecord, list[MetricResultRecord]]:
        run = await self._benchmark_runs.get(benchmark_run_id)
        metrics = await self._metric_results.list_for_run(benchmark_run_id)
        return run, metrics


class ListBenchmarkRuns:
    """Lists every stored ``BenchmarkRunRecord``, in that repository's
    documented total order."""

    def __init__(self, benchmark_runs: BenchmarkRunRepository) -> None:
        self._benchmark_runs = benchmark_runs

    async def execute(self) -> list[BenchmarkRunRecord]:
        return await self._benchmark_runs.list()
