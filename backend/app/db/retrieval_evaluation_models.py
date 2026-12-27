"""SQLAlchemy Core table metadata for the two Task 5A-5 retrieval-evaluation
tables (ADR-0013): ``retrieval_evaluation_results``,
``retrieval_ground_truth_labels``.

Sibling to ``app.db.claims_models``/``app.db.retrieval_run_models`` (and,
one layer up, ``app.db.models``): ``app.db.models.metadata`` is imported and
reused here so one future Alembic ``autogenerate`` target covers every
table, but no sibling module is ever modified by this one. Plain Core
``Table`` objects, matching every sibling's choice of Core over declarative
ORM entities. ``app.adapters.postgres.retrieval_mappers`` converts every row
to/from the frozen Pydantic domain types in
``app.schemas.retrieval_evaluation`` -- never through this module directly.

These two tables back exactly ``RetrievalEvaluationResult`` (new, this task)
and ``RetrievalGroundTruthLabel`` (Task 5A-1's already-defined schema, whose
persistence layer this task adds) -- nothing else. This is **exactly two new
tables, deliberately, no more** (plan section L's Decision 5, point 4's scope
note; the task's own controlling authorization).

**Decision 5 -- checksum-free design (deliberate asymmetry from every other
Phase 5A aggregate, plan section L):** neither table carries a ``checksum``
column or any per-row checksum-verification code, mirroring Phase 4A's own
``benchmark_runs``/``metric_results`` tables (``app.db.evaluation_models``),
which carry no checksum column either. Both tables are append-only: no
``UPDATE``/``DELETE`` path exists anywhere in the repository layer;
regenerating a benchmark run or re-registering a ground-truth label always
inserts a new row, never overwrites.

Column-shape decisions:

- ``retrieval_evaluation_results.run_id`` deliberately carries **no foreign
  key** to ``retrieval_runs`` -- a plain grouping identifier minted fresh by
  one ``RunRetrievalBenchmark`` call. Per plan section M's 2026-08-06
  data-flow clarification (and this task's own controlling instruction),
  that service calls the non-persisting ``RetrieveEvidenceForScenario``
  (never ``CreateEvidenceBundleForScenario``) and creates no new
  ``retrieval_runs``/``evidence_bundles`` row of its own -- so no
  ``retrieval_runs`` row exists for this column to reference. (An earlier
  reading of Decision 5 point 3's illustrative FK example suggested a real
  FK here; that reading is not achievable given the pinned, non-persisting
  data flow -- ``RetrievalResult``, the query's transient return value,
  carries no ``retrieval_run_id`` field at all, see
  ``app.retrieval.interfaces.RetrievalResult`` -- so this module resolves
  that internal tension in the plan text in favor of the data-flow
  constraint, which is stated three times, independently, across sections
  M/S and this task's own authorization.)
- ``retrieval_evaluation_results.scenario_id`` deliberately carries no
  foreign key, mirroring every other Phase 5A table's documented convention
  for that column name -- scenarios are never independently persisted as
  their own DB rows anywhere in this system.
- ``retrieval_ground_truth_labels.evidence_chunk_id`` DOES get a real
  foreign key to ``evidence_chunks.evidence_chunk_id`` (Task 5A-2A's
  already-persisted, real table) -- confirmed by Decision 5 point 3's
  2026-08-06 correction. ``retrieval_ground_truth_labels.scenario_id``
  deliberately carries no foreign key (same no-FK convention) and, per
  Decision 5 point 3's own "accepted, undetected risk" note, is **not**
  ownership-checked against the chunk's real, registered scenario -- an
  accepted, documented risk (a wrong benchmark number in a diagnostic
  report, never a claim reaching a human reviewer), not an oversight.
- A unique constraint on ``retrieval_evaluation_results``
  (``run_id``, ``scenario_id``, ``metric_name``) prevents one benchmark
  invocation from producing two rows for the same scenario/metric pair.
"""

from sqlalchemy import (
    TIMESTAMP,
    Column,
    Float,
    ForeignKey,
    Index,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.models import metadata

retrieval_evaluation_results = Table(
    "retrieval_evaluation_results",
    metadata,
    Column("result_id", Uuid(as_uuid=True), primary_key=True),
    # Deliberately NO FK -- see module docstring.
    Column("run_id", Uuid(as_uuid=True), nullable=False),
    # Deliberately NO FK -- see module docstring.
    Column("scenario_id", Uuid(as_uuid=True), nullable=False),
    Column("metric_name", String, nullable=False),
    Column("metric_value", Float, nullable=True),
    Column("undefined_reason", Text, nullable=True),
    Column("provenance", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("disclosure", Text, nullable=False),
    UniqueConstraint(
        "run_id",
        "scenario_id",
        "metric_name",
        name="uq_retrieval_evaluation_results_run_scenario_metric",
    ),
)

Index(
    "ix_retrieval_evaluation_results_run_scenario",
    retrieval_evaluation_results.c.run_id,
    retrieval_evaluation_results.c.scenario_id,
)

retrieval_ground_truth_labels = Table(
    "retrieval_ground_truth_labels",
    metadata,
    Column("label_id", Uuid(as_uuid=True), primary_key=True),
    # Deliberately NO FK -- see module docstring.
    Column("scenario_id", Uuid(as_uuid=True), nullable=False),
    Column(
        "evidence_chunk_id",
        Uuid(as_uuid=True),
        ForeignKey("evidence_chunks.evidence_chunk_id"),
        nullable=False,
    ),
    Column("relevance_label", String, nullable=False),
    Column("rationale", Text, nullable=False),
    Column("provenance", JSONB, nullable=False),
)

Index(
    "ix_retrieval_ground_truth_labels_scenario",
    retrieval_ground_truth_labels.c.scenario_id,
)
