"""Async in-memory repository adapters for the Phase 4A evaluation-record
tables (ADR-0011).

Sibling to ``app.adapters.memory``, not a modification of it: each class
here implements one Protocol from ``app.repositories.evaluation_interfaces``
using the exact same conventions as that module's classes -- plain
in-process ``dict``-backed storage, no I/O, deep-copy on every write and
read (returned-object isolation), and sequential-only execution (no
operation here runs concurrently with another).

``add_many`` on ``InMemoryMetricResultRepository`` and
``InMemoryPredictionRepository`` is all-or-nothing: every id in the batch
(both against already-stored ids and against duplicates within the batch
itself) is checked *before* anything is inserted, so a colliding id anywhere
in the batch leaves the store completely unchanged rather than partially
written.
"""

from dataclasses import dataclass, field
from uuid import UUID

from app.evaluation.dataset import DatasetManifest
from app.repositories.errors import DuplicateIdentifierError, RecordNotFoundError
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


class InMemoryDatasetManifestRepository:
    """In-memory ``DatasetManifestRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour)."""

    def __init__(self) -> None:
        self._manifests: dict[UUID, DatasetManifest] = {}

    async def add(self, manifest: DatasetManifest) -> None:
        if manifest.dataset_id in self._manifests:
            raise DuplicateIdentifierError(
                f"DatasetManifest {manifest.dataset_id} already exists."
            )
        self._manifests[manifest.dataset_id] = manifest.model_copy(deep=True)

    async def get(self, dataset_id: UUID) -> DatasetManifest:
        try:
            stored = self._manifests[dataset_id]
        except KeyError:
            raise RecordNotFoundError(f"DatasetManifest {dataset_id} not found.") from None
        return stored.model_copy(deep=True)


class InMemoryBenchmarkRunRepository:
    """In-memory ``BenchmarkRunRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour)."""

    def __init__(self) -> None:
        self._runs: dict[UUID, BenchmarkRunRecord] = {}

    async def add(self, record: BenchmarkRunRecord) -> None:
        if record.benchmark_run_id in self._runs:
            raise DuplicateIdentifierError(
                f"BenchmarkRunRecord {record.benchmark_run_id} already exists."
            )
        self._runs[record.benchmark_run_id] = record.model_copy(deep=True)

    async def get(self, benchmark_run_id: UUID) -> BenchmarkRunRecord:
        try:
            stored = self._runs[benchmark_run_id]
        except KeyError:
            raise RecordNotFoundError(
                f"BenchmarkRunRecord {benchmark_run_id} not found."
            ) from None
        return stored.model_copy(deep=True)

    async def list(self) -> list[BenchmarkRunRecord]:
        ordered = sorted(
            self._runs.values(), key=lambda record: (record.created_at, record.benchmark_run_id)
        )
        return [record.model_copy(deep=True) for record in ordered]


class InMemoryMetricResultRepository:
    """In-memory ``MetricResultRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour, including ``add_many``'s
    all-or-nothing batch semantics)."""

    def __init__(self) -> None:
        self._results: dict[UUID, MetricResultRecord] = {}

    async def add_many(self, results: list[MetricResultRecord]) -> None:
        if not results:
            return
        batch_ids = [result.metric_result_id for result in results]
        duplicate_within_batch = {
            metric_result_id
            for metric_result_id in batch_ids
            if batch_ids.count(metric_result_id) > 1
        }
        if duplicate_within_batch:
            raise DuplicateIdentifierError(
                f"MetricResultRecord id(s) {sorted(duplicate_within_batch)} "
                "appear more than once in the same add_many batch."
            )
        already_present = [
            metric_result_id for metric_result_id in batch_ids if metric_result_id in self._results
        ]
        if already_present:
            raise DuplicateIdentifierError(
                f"MetricResultRecord id(s) {already_present} already exist."
            )
        for result in results:
            self._results[result.metric_result_id] = result.model_copy(deep=True)

    async def list_for_run(self, benchmark_run_id: UUID) -> list[MetricResultRecord]:
        matches = [
            result
            for result in self._results.values()
            if result.benchmark_run_id == benchmark_run_id
        ]
        # `None` (the aggregate report's subgroup) must sort before every
        # string subgroup value; Python raises TypeError comparing `None`
        # to `str` directly, so a `(has_subgroup, subgroup, id)` key is used
        # instead of the raw tuple to get the same total order without that
        # comparison ever happening.
        matches.sort(
            key=lambda result: (
                result.subgroup is not None,
                result.subgroup or "",
                result.metric_result_id,
            )
        )
        return [result.model_copy(deep=True) for result in matches]


class InMemoryPredictionRepository:
    """In-memory ``PredictionRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour, including ``add_many``'s
    all-or-nothing batch semantics)."""

    def __init__(self) -> None:
        self._predictions: dict[UUID, PredictionRecord] = {}

    async def add_many(self, records: list[PredictionRecord]) -> None:
        if not records:
            return
        batch_ids = [record.prediction_id for record in records]
        duplicate_within_batch = {
            prediction_id for prediction_id in batch_ids if batch_ids.count(prediction_id) > 1
        }
        if duplicate_within_batch:
            raise DuplicateIdentifierError(
                f"PredictionRecord id(s) {sorted(duplicate_within_batch)} "
                "appear more than once in the same add_many batch."
            )
        already_present = [
            prediction_id for prediction_id in batch_ids if prediction_id in self._predictions
        ]
        if already_present:
            raise DuplicateIdentifierError(
                f"PredictionRecord id(s) {already_present} already exist."
            )
        for record in records:
            self._predictions[record.prediction_id] = record.model_copy(deep=True)

    async def list_for_run(self, benchmark_run_id: UUID) -> list[PredictionRecord]:
        matches = [
            record
            for record in self._predictions.values()
            if record.benchmark_run_id == benchmark_run_id
        ]
        # String comparison of the UUID, matching the tie-break convention
        # used throughout `app.evaluation.metrics` and pinned by this
        # Protocol method's own docstring.
        matches.sort(key=lambda record: (str(record.scenario_id), str(record.prediction_id)))
        return [record.model_copy(deep=True) for record in matches]


@dataclass(frozen=True)
class InMemoryEvaluationRepositoryBundle:
    """One instance of each in-memory evaluation repository.

    Deliberately not a module-level singleton -- construct a fresh bundle
    via ``build_in_memory_evaluation_repository_bundle`` per isolated unit
    of work (e.g. once per test), so no two callers can observe each
    other's writes through shared storage.
    """

    dataset_manifests: DatasetManifestRepository = field(
        default_factory=InMemoryDatasetManifestRepository
    )
    benchmark_runs: BenchmarkRunRepository = field(
        default_factory=InMemoryBenchmarkRunRepository
    )
    metric_results: MetricResultRepository = field(
        default_factory=InMemoryMetricResultRepository
    )
    predictions: PredictionRepository = field(default_factory=InMemoryPredictionRepository)


def build_in_memory_evaluation_repository_bundle() -> InMemoryEvaluationRepositoryBundle:
    """Construct a fresh ``InMemoryEvaluationRepositoryBundle`` with
    independent, empty storage in every repository. Call this once per
    isolated unit of work rather than sharing one bundle across callers
    that must not see each other's writes."""
    return InMemoryEvaluationRepositoryBundle()
