"""Async repository Protocols for the Phase 4A evaluation-record tables
(ADR-0011).

Sibling to ``app.repositories.interfaces``, not a modification of it or an
addition to it: these four Protocols cover the ``dataset_manifests``,
``benchmark_runs``, ``metric_results``, and ``predictions`` tables defined
in ``app.db.evaluation_models``, mirroring that module's six-table Protocols
but declared separately -- see ``app.repositories.evaluation_bundle`` for
why the bundling them together is also deliberately a separate Protocol
rather than an extension of ``app.repositories.bundle.RepositoryBundle``.

Every method here is ``async def`` and speaks only in domain types --
``app.evaluation.dataset.DatasetManifest`` and the row-shaped records from
``app.repositories.evaluation_records`` -- and raises only
``app.repositories.errors.{RecordNotFoundError,DuplicateIdentifierError}``,
the same two error types the existing six repository Protocols use. No
adapter-specific type may ever appear in one of these signatures, for the
same reason stated in ``app.repositories.interfaces``'s own module
docstring.
"""

from typing import Protocol
from uuid import UUID

from app.evaluation.dataset import DatasetManifest
from app.repositories.evaluation_records import (
    BenchmarkRunRecord,
    MetricResultRecord,
    PredictionRecord,
)


class DatasetManifestRepository(Protocol):
    """Stores ``DatasetManifest`` records, addressed by ``dataset_id``.

    ``add`` raises ``DuplicateIdentifierError`` if ``manifest.dataset_id``
    is already present. ``get`` raises ``RecordNotFoundError`` if no
    manifest with the given id exists.
    """

    async def add(self, manifest: DatasetManifest) -> None: ...

    async def get(self, dataset_id: UUID) -> DatasetManifest: ...


class BenchmarkRunRepository(Protocol):
    """Stores ``BenchmarkRunRecord`` records, addressed by
    ``benchmark_run_id``.

    ``add`` raises ``DuplicateIdentifierError`` if
    ``record.benchmark_run_id`` is already present. ``get`` raises
    ``RecordNotFoundError`` if no run with the given id exists. ``list``
    returns every stored run ordered by ``(created_at, benchmark_run_id)``
    -- the explicit total order every adapter must produce, never insertion
    or adapter-native order.
    """

    async def add(self, record: BenchmarkRunRecord) -> None: ...

    async def get(self, benchmark_run_id: UUID) -> BenchmarkRunRecord: ...

    async def list(self) -> list[BenchmarkRunRecord]: ...


class MetricResultRepository(Protocol):
    """Stores ``MetricResultRecord`` records, queried by the benchmark run
    they belong to.

    Each record already carries its own ``benchmark_run_id``, so ``add_many``
    takes no separate id parameter; it raises ``DuplicateIdentifierError`` if
    any record's ``metric_result_id`` is already present (no partial write:
    an adapter must either persist every record in the batch or none of
    them). ``list_for_run`` returns every record whose ``benchmark_run_id``
    matches, ordered by ``(subgroup, metric_result_id)`` -- the explicit
    total order every adapter must produce, never insertion or
    adapter-native order. ``subgroup`` is ``None`` for the aggregate report
    and a string subgroup key otherwise; ``None`` sorts before every string
    value in this ordering, so the aggregate report is always listed first.
    A ``benchmark_run_id`` with no matching records returns an empty list;
    this is a query by foreign key, not a lookup by primary identifier, so
    it never raises ``RecordNotFoundError``.
    """

    async def add_many(self, results: list[MetricResultRecord]) -> None: ...

    async def list_for_run(self, benchmark_run_id: UUID) -> list[MetricResultRecord]: ...


class PredictionRepository(Protocol):
    """Stores ``PredictionRecord`` records, queried by the benchmark run
    they belong to.

    Each record already carries its own ``benchmark_run_id``, so
    ``add_many`` takes no separate id parameter; it raises
    ``DuplicateIdentifierError`` if any record's ``prediction_id`` is
    already present (no partial write: an adapter must either persist every
    record in the batch or none of them). ``list_for_run`` returns every
    record whose ``benchmark_run_id`` matches, ordered by
    ``(scenario_id, prediction_id)`` -- the explicit total order every
    adapter must produce, never insertion or adapter-native order (string
    comparison of the UUID, matching the tie-break convention used
    throughout ``app.evaluation.metrics``). A ``benchmark_run_id`` with no
    matching records returns an empty list; this is a query by foreign key,
    not a lookup by primary identifier, so it never raises
    ``RecordNotFoundError``.
    """

    async def add_many(self, records: list[PredictionRecord]) -> None: ...

    async def list_for_run(self, benchmark_run_id: UUID) -> list[PredictionRecord]: ...
