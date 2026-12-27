"""SQLAlchemy Core table metadata for the four Phase 4A evaluation-record
tables (ADR-0011).

This module is a **sibling** addition to ``app.db.models``, not a
modification of it: ``app.db.models.metadata`` is imported and reused here
so that one future Alembic migration and one ``autogenerate`` target covers
both the six Phase 3B aggregate tables and these four evaluation-record
tables. ``app.db.models.py`` itself is never edited by this module.

These are plain Core ``Table`` objects, matching ``app.db.models``'s own
choice of Core over declarative ORM entities, for the same reason: no
SQLAlchemy type may ever appear in a repository Protocol signature (see
``app.repositories.interfaces``'s module docstring), so nothing here is a
domain model. A later persistence task's Postgres adapters convert every row
to/from the frozen Pydantic domain types in ``app.evaluation``,
``app.labeling``, and ``app.repositories.evaluation_records`` -- never
through this module directly.

Column-shape decisions reuse ``app.db.models``'s documented conventions
(plain ``String`` for ``StrEnum``/literal values, ``JSONB`` for nested
Pydantic submodels and free-form containers) with one deliberate,
new precedent:

- ``benchmark_runs.dataset_manifest_id``, ``metric_results.benchmark_run_id``,
  and ``predictions.benchmark_run_id`` DO get real foreign keys, unlike the
  deliberately-FK-less columns documented in ``app.db.models``. This is a
  genuine difference from that module's no-FK convention, not an oversight:
  those existing no-FK columns are no-FK either because they store a *list*
  of possibly-unresolvable ids (``EntityRepository.list_by_ids`` is
  documented to silently skip unresolvable ids) or because the existing
  repository contract test suite deliberately exercises each repository
  Protocol in isolation without requiring a parent row to exist first. Rows
  in these four tables, by contrast, only ever come from a ``RunBenchmark``
  service call that always holds a real, in-hand manifest/run object
  end-to-end (evaluation runs are triggered out-of-band via CLI/script, not
  per-HTTP-request, and are never exercised as isolated single-repository
  unit tests the way the six existing repositories are) -- so there is no
  documented, load-bearing behaviour a foreign key here would contradict,
  and referential integrity is worth enforcing.
- ``predictions.scenario_id`` deliberately has NO foreign key: scenarios are
  never independently persisted as their own DB rows anywhere in this
  system (a dataset snapshot is regenerated from ``(seed, scenario_count)``
  by ``BenchmarkRunner.run``, never stored row by row -- see
  ``app.evaluation.dataset`` and ``app.evaluation.benchmark``'s module
  docstrings), so there is no ``scenarios`` table for it to reference. This
  is consistent with ``app.db.models``'s existing documented
  no-FK-on-unresolvable-reference convention, not a break from it.
"""

from sqlalchemy import (
    TIMESTAMP,
    BigInteger,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.models import metadata

dataset_manifests = Table(
    "dataset_manifests",
    metadata,
    Column("dataset_id", Uuid(as_uuid=True), primary_key=True),
    Column("schema_version", String, nullable=False),
    Column("generator_name", String, nullable=False),
    Column("generator_version", String, nullable=False),
    Column("seed", BigInteger, nullable=False),
    Column("scenario_count", Integer, nullable=False),
    Column("scenario_ids", JSONB, nullable=False),
    Column("feature_set_version", String, nullable=False),
    Column("label_definition_version", String, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("row_count", Integer, nullable=False),
    Column("class_counts", JSONB, nullable=False),
    Column("split_assignments", JSONB, nullable=False),
    Column("split_config", JSONB, nullable=False),
    Column("exclusion_rules", JSONB, nullable=False),
    Column("checksum", String, nullable=False),
    Column("provenance", JSONB, nullable=False),
    Column("disclosure", Text, nullable=False),
)

benchmark_runs = Table(
    "benchmark_runs",
    metadata,
    Column("benchmark_run_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "dataset_manifest_id",
        Uuid(as_uuid=True),
        ForeignKey("dataset_manifests.dataset_id"),
        nullable=False,
    ),
    Column("predictor_name", String, nullable=False),
    Column("predictor_version", String, nullable=False),
    Column("status", String, nullable=False),
    Column("config", JSONB, nullable=False),
    Column("environment", JSONB, nullable=False),
    Column("warnings", JSONB, nullable=False),
    Column("disclosure", Text, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
)

metric_results = Table(
    "metric_results",
    metadata,
    Column("metric_result_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "benchmark_run_id",
        Uuid(as_uuid=True),
        ForeignKey("benchmark_runs.benchmark_run_id"),
        nullable=False,
    ),
    Column("subgroup", String, nullable=True),  # NULL/"__all__" = aggregate
    Column("metrics", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
)

Index(
    "ix_metric_results_list_for_run",
    metric_results.c.benchmark_run_id,
    metric_results.c.subgroup,
)

predictions = Table(
    "predictions",
    metadata,
    Column("prediction_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "benchmark_run_id",
        Uuid(as_uuid=True),
        ForeignKey("benchmark_runs.benchmark_run_id"),
        nullable=False,
    ),
    # Deliberately NO FK -- scenarios are never independently persisted as
    # their own DB rows anywhere in this system (dataset snapshots are
    # regenerated from a seed, not stored row by row); see module docstring.
    Column("scenario_id", Uuid(as_uuid=True), nullable=False),
    Column("split", String, nullable=False),
    Column("label", JSONB, nullable=False),
    Column("predicted", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
)

Index(
    "ix_predictions_list_for_run",
    predictions.c.benchmark_run_id,
    predictions.c.scenario_id,
)
