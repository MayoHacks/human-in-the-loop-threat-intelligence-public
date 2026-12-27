"""SQLAlchemy Core table metadata for the four Task 5A-2B retrieval-run and
evidence-bundle tables (ADR-0013): ``retrieval_configs``, ``retrieval_runs``,
``retrieval_results``, ``evidence_bundles``.

Sibling to ``app.db.evidence_corpus_models`` (and, one layer up,
``app.db.models``): ``app.db.models.metadata`` is imported and reused here so
one future Alembic ``autogenerate`` target covers every table, but
``app.db.models.py`` and ``app.db.evidence_corpus_models.py`` are never
modified by this module. These are plain Core ``Table`` objects, matching
every sibling's choice of Core over declarative ORM entities, for the same
reason: no SQLAlchemy type may ever appear in a repository Protocol
signature (see ``app.repositories.evaluation_interfaces``'s module
docstring), so nothing here is a domain model. A later dispatch's
``app.adapters.postgres.retrieval_mappers`` converts every row to/from the
frozen Pydantic domain types in ``app.schemas.retrieval`` -- never through
this module directly.

These four tables back exactly Task 5A-2B's domain contracts
(``RetrievalConfiguration``, ``RetrievalRun``, ``RankedEvidenceItem``,
``EvidenceBundle``, ``backend/app/schemas/retrieval.py``) -- nothing else.
No ``is_synthetic`` column exists on any of the four tables: mirroring
``app.db.evidence_corpus_models``'s own convention, ``is_synthetic:
Literal[True]`` is enforced at the Pydantic domain-schema layer only, never
persisted as a redundant column here.

Column-shape decisions reuse ``app.db.models``/``app.db.evidence_corpus_
models``'s documented conventions (plain ``String`` for ``StrEnum``/literal
values, ``JSONB`` for nested Pydantic submodels and lists, ``Text`` for
large free-form content):

- ``retrieval_runs.retrieval_configuration_id`` and
  ``retrieval_results.evidence_chunk_id``/``retrieval_run_id`` and
  ``evidence_bundles.retrieval_run_id`` DO get real foreign keys: configs,
  runs, and chunks are all real, already-persisted rows by the time a
  dependent row here is written (a config is registered before any run
  references it; a run and its results/bundle are written together inside
  one unit-of-work per plan section L's "Aggregate and transaction
  boundaries"; chunks come from Task 5A-2A's already-persisted
  ``evidence_chunks`` table) -- the same rationale
  ``app.db.evidence_corpus_models`` already documents for its own
  manifest/document/chunk foreign keys.
- ``retrieval_runs.dataset_snapshot_id``/``scenario_id``,
  ``retrieval_results.evidence_document_id``, and
  ``evidence_bundles.dataset_snapshot_id``/``scenario_id`` deliberately have
  NO foreign key:
  - ``dataset_snapshot_id``/``scenario_id`` mirror Task 5A-2A's own no-FK
    convention for those same two column names -- dataset snapshots and
    scenarios are never independently persisted as their own DB rows
    anywhere in this system.
  - ``retrieval_results.evidence_document_id`` is denormalized for
    convenience only; the real referential check is via the sibling
    ``evidence_chunk_id`` foreign key, so a second foreign key to
    ``evidence_documents`` here would be redundant.
  - ``evidence_bundles.retrieval_configuration_id`` also deliberately has
    NO separate foreign key: it is denormalized and already reachable via
    ``evidence_bundles.retrieval_run_id`` -> ``retrieval_runs
    .retrieval_configuration_id``.
- ``retrieval_results`` has no single natural primary-key field, so it gets
  its own synthetic ``retrieval_result_id`` primary key -- mirroring how
  ``metric_results``/``predictions`` (``app.db.evaluation_models``) each
  have their own dedicated UUID primary key distinct from any natural key.
  Its domain identity is ``(retrieval_run_id, rank)``, enforced by the
  ``uq_retrieval_results_run_rank`` unique constraint, with a matching
  ``ix_retrieval_results_run_rank`` index for deterministic ordered
  retrieval.
- ``evidence_bundles.retrieval_run_id`` carries a unique constraint
  (``uq_evidence_bundles_run_id``): exactly one bundle per run (plan
  section L).
- ``evidence_bundles.checksum`` carries a ``CheckConstraint``
  (``ck_evidence_bundles_checksum_length``) enforcing a 64-character
  (sha256 hex digest) length. PostgreSQL enforces this structural
  constraint only -- it never independently recomputes the cryptographic
  checksum (plan section L's "PostgreSQL enforcement scope"); that
  recomputation is exclusively a later dispatch's explicit-mapper/
  repository Python-layer responsibility.
"""

from sqlalchemy import (
    TIMESTAMP,
    Boolean,
    CheckConstraint,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.models import metadata

retrieval_configs = Table(
    "retrieval_configs",
    metadata,
    Column("retrieval_configuration_id", Uuid(as_uuid=True), primary_key=True),
    Column("schema_version", String, nullable=False),
    Column("retriever_name", String, nullable=False),
    Column("retriever_version", String, nullable=False),
    Column("query_construction_version", String, nullable=False),
    Column("top_k", Integer, nullable=False),
    Column("filter_specification", JSONB, nullable=False),
    Column("tie_break_strategy", String, nullable=False),
    Column("provenance", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
)

retrieval_runs = Table(
    "retrieval_runs",
    metadata,
    Column("retrieval_run_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "retrieval_configuration_id",
        Uuid(as_uuid=True),
        ForeignKey("retrieval_configs.retrieval_configuration_id"),
        nullable=False,
    ),
    # Deliberately NO FK -- dataset snapshots are never independently
    # persisted as their own DB rows anywhere in this system; see module
    # docstring and app.db.evidence_corpus_models's own precedent.
    Column("dataset_snapshot_id", Uuid(as_uuid=True), nullable=False),
    # Deliberately NO FK -- scenarios are never independently persisted as
    # their own DB rows anywhere in this system; see module docstring.
    Column("scenario_id", Uuid(as_uuid=True), nullable=False),
    Column("schema_version", String, nullable=False),
    Column("status", String, nullable=False),
    Column("query_manifest", JSONB, nullable=False),
    Column("warnings", JSONB, nullable=False),
    Column("provenance", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
)

retrieval_results = Table(
    "retrieval_results",
    metadata,
    Column("retrieval_result_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "retrieval_run_id",
        Uuid(as_uuid=True),
        ForeignKey("retrieval_runs.retrieval_run_id"),
        nullable=False,
    ),
    Column(
        "evidence_chunk_id",
        Uuid(as_uuid=True),
        ForeignKey("evidence_chunks.evidence_chunk_id"),
        nullable=False,
    ),
    # Deliberately NO FK -- denormalized for convenience; the real
    # referential check is via evidence_chunk_id, so a separate FK to
    # evidence_documents here would be redundant; see module docstring.
    Column("evidence_document_id", Uuid(as_uuid=True), nullable=False),
    Column("rank", Integer, nullable=False),
    Column("score", Float, nullable=False),
    Column("classification", String, nullable=False),
    UniqueConstraint("retrieval_run_id", "rank", name="uq_retrieval_results_run_rank"),
)

Index(
    "ix_retrieval_results_run_rank",
    retrieval_results.c.retrieval_run_id,
    retrieval_results.c.rank,
)

evidence_bundles = Table(
    "evidence_bundles",
    metadata,
    Column("bundle_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "retrieval_run_id",
        Uuid(as_uuid=True),
        ForeignKey("retrieval_runs.retrieval_run_id"),
        nullable=False,
    ),
    # Deliberately NO FK -- denormalized, already reachable via
    # retrieval_run_id -> retrieval_runs.retrieval_configuration_id; see
    # module docstring.
    Column("retrieval_configuration_id", Uuid(as_uuid=True), nullable=False),
    # Deliberately NO FK -- see module docstring.
    Column("dataset_snapshot_id", Uuid(as_uuid=True), nullable=False),
    # Deliberately NO FK -- see module docstring.
    Column("scenario_id", Uuid(as_uuid=True), nullable=False),
    Column("schema_version", String, nullable=False),
    Column("warnings", JSONB, nullable=False),
    Column("missing_evidence_indicators", Boolean, nullable=False),
    Column("checksum", String, nullable=False),
    Column("provenance", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("disclosure", Text, nullable=False),
    UniqueConstraint("retrieval_run_id", name="uq_evidence_bundles_run_id"),
    CheckConstraint("length(checksum) = 64", name="ck_evidence_bundles_checksum_length"),
)
