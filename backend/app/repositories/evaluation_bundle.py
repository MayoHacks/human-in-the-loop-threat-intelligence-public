"""A structural seam between concrete evaluation repository bundles
(ADR-0011).

Deliberately a **sibling** to ``app.repositories.bundle.RepositoryBundle``,
not merged into it. ``app.repositories.bundle.RepositoryBundle`` is
satisfied today by two frozen-dataclass implementations
(``app.adapters.memory.InMemoryRepositoryBundle`` and
``app.adapters.postgres.unit_of_work.PostgresRepositoryBundle``) with
exactly two direct construction call sites; extending it in place to also
cover the four Phase 4A evaluation repositories would break both call sites
immediately and add four unused repository objects to every unrelated
per-request Postgres unit of work opened by the existing API -- evaluation
runs are triggered out-of-band (CLI/script), not per-HTTP-request, unlike
the existing six repositories. See ADR-0011's persistence-boundary section
for the full rationale.
"""

from typing import Protocol

from app.repositories.evaluation_interfaces import (
    BenchmarkRunRepository,
    DatasetManifestRepository,
    MetricResultRepository,
    PredictionRepository,
)


class EvaluationRepositoryBundle(Protocol):
    """One instance of each of the four Phase 4A evaluation repository
    Protocols.

    Read-only by convention (callers read ``.dataset_manifests``,
    ``.benchmark_runs``, etc. and never reassign them); a frozen dataclass
    is the expected concrete shape, but this Protocol only requires
    attribute presence and type, not the enforcement mechanism a given
    implementation uses -- the same structural-typing seam
    ``app.repositories.bundle.RepositoryBundle`` establishes for the
    existing six repositories.
    """

    @property
    def dataset_manifests(self) -> DatasetManifestRepository: ...

    @property
    def benchmark_runs(self) -> BenchmarkRunRepository: ...

    @property
    def metric_results(self) -> MetricResultRepository: ...

    @property
    def predictions(self) -> PredictionRepository: ...
