"""PostgreSQL-backed repository adapters for the Phase 4A evaluation-record
tables (ADR-0011).

Sibling to ``app.adapters.postgres.repositories``, not a modification of
it: each class here implements one Protocol from
``app.repositories.evaluation_interfaces`` -- see that module's docstrings
for the full behaviour contract (ordering rules, which methods raise
``RecordNotFoundError``/``DuplicateIdentifierError`` versus return an empty
list) -- this module only supplies the Postgres mechanics for that
already-documented contract, never re-deriving it.

Every instance is constructed around one shared ``AsyncSession``. No method
here ever calls ``session.commit()`` or ``session.rollback()``: that is
exclusively ``app.adapters.postgres.evaluation_unit_of_work
.EvaluationPostgresUnitOfWork``'s responsibility.

``add_many`` on the metric-result and prediction repositories issues one
multi-row ``insert(table).values([...])`` statement rather than one insert
per record, still wrapped in ``translate_unique_violation`` so a
unique-constraint violation anywhere in the batch surfaces as one
``DuplicateIdentifierError`` and leaves nothing committed (the caller's
transaction, owned by ``EvaluationPostgresUnitOfWork``, is never partially
applied). An empty batch is a no-op: no statement is executed, matching
this codebase's existing empty-input-skips-the-query convention (see
``PostgresEntityRepository.list_by_ids``).
"""

from uuid import UUID

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.postgres.errors import translate_unique_violation
from app.adapters.postgres.evaluation_mappers import (
    benchmark_run_record_to_row,
    dataset_manifest_to_row,
    metric_result_record_to_row,
    prediction_record_to_row,
    row_to_benchmark_run_record,
    row_to_dataset_manifest,
    row_to_metric_result_record,
    row_to_prediction_record,
)
from app.db.evaluation_models import benchmark_runs, dataset_manifests, metric_results, predictions
from app.evaluation.dataset import DatasetManifest
from app.repositories.errors import RecordNotFoundError
from app.repositories.evaluation_records import (
    BenchmarkRunRecord,
    MetricResultRecord,
    PredictionRecord,
)


class PostgresDatasetManifestRepository:
    """Postgres ``DatasetManifestRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, manifest: DatasetManifest) -> None:
        message = f"DatasetManifest {manifest.dataset_id} already exists."
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(dataset_manifests).values(**dataset_manifest_to_row(manifest))
            )

    async def get(self, dataset_id: UUID) -> DatasetManifest:
        stmt = select(dataset_manifests).where(dataset_manifests.c.dataset_id == dataset_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"DatasetManifest {dataset_id} not found.")
        return row_to_dataset_manifest(row)


class PostgresBenchmarkRunRepository:
    """Postgres ``BenchmarkRunRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, record: BenchmarkRunRecord) -> None:
        message = f"BenchmarkRunRecord {record.benchmark_run_id} already exists."
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(benchmark_runs).values(**benchmark_run_record_to_row(record))
            )

    async def get(self, benchmark_run_id: UUID) -> BenchmarkRunRecord:
        stmt = select(benchmark_runs).where(
            benchmark_runs.c.benchmark_run_id == benchmark_run_id
        )
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"BenchmarkRunRecord {benchmark_run_id} not found.")
        return row_to_benchmark_run_record(row)

    async def list(self) -> list[BenchmarkRunRecord]:
        stmt = select(benchmark_runs).order_by(
            benchmark_runs.c.created_at, benchmark_runs.c.benchmark_run_id
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_benchmark_run_record(row) for row in rows]


class PostgresMetricResultRepository:
    """Postgres ``MetricResultRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour, including
    ``add_many``'s all-or-nothing batch semantics)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_many(self, results: list[MetricResultRecord]) -> None:
        if not results:
            return
        message = (
            "MetricResultRecord id(s) "
            f"{[str(result.metric_result_id) for result in results]} already exist."
        )
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(metric_results).values(
                    [metric_result_record_to_row(result) for result in results]
                )
            )

    async def list_for_run(self, benchmark_run_id: UUID) -> list[MetricResultRecord]:
        stmt = (
            select(metric_results)
            .where(metric_results.c.benchmark_run_id == benchmark_run_id)
            # `None` (the aggregate report's subgroup) must sort before
            # every string subgroup value -- Postgres's default ASC
            # ordering puts NULLs last, so NULLS FIRST is explicit here to
            # match the Protocol's documented total order.
            .order_by(
                metric_results.c.subgroup.asc().nulls_first(),
                metric_results.c.metric_result_id,
            )
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_metric_result_record(row) for row in rows]


class PostgresPredictionRepository:
    """Postgres ``PredictionRepository`` (see that Protocol's docstring for
    the behaviour contract this must honour, including ``add_many``'s
    all-or-nothing batch semantics)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_many(self, records: list[PredictionRecord]) -> None:
        if not records:
            return
        message = (
            "PredictionRecord id(s) "
            f"{[str(record.prediction_id) for record in records]} already exist."
        )
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(predictions).values(
                    [prediction_record_to_row(record) for record in records]
                )
            )

    async def list_for_run(self, benchmark_run_id: UUID) -> list[PredictionRecord]:
        stmt = (
            select(predictions)
            .where(predictions.c.benchmark_run_id == benchmark_run_id)
            .order_by(predictions.c.scenario_id, predictions.c.prediction_id)
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_prediction_record(row) for row in rows]
