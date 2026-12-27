"""SQLAlchemy Core table metadata for the three Task 5A-2A evidence-corpus
tables (ADR-0013): ``evidence_corpus_manifests``, ``evidence_documents``, and
``evidence_chunks``.

Sibling to ``app.db.evaluation_models`` (and, one layer up, ``app.db.models``):
``app.db.models.metadata`` is imported and reused here so one future Alembic
``autogenerate`` target covers every table, but ``app.db.models.py`` and
``app.db.evaluation_models.py`` are never modified by this module. These are
plain Core ``Table`` objects, matching both siblings' choice of Core over
declarative ORM entities, for the same reason: no SQLAlchemy type may ever
appear in a repository Protocol signature (see
``app.repositories.evaluation_interfaces``'s module docstring), so nothing
here is a domain model. ``app.adapters.postgres.retrieval_mappers`` converts
every row to/from the frozen Pydantic domain types in
``app.schemas.evidence_corpus`` -- never through this module directly.

These three tables back exactly Task 5A-1's three schemas
(``EvidenceCorpusManifest``, ``EvidenceDocument``, ``EvidenceChunk``) --
nothing else. No ``is_synthetic`` column exists on any of the three tables:
mirroring ``app.db.evaluation_models``'s own convention, ``is_synthetic:
Literal[True]`` is enforced at the Pydantic domain-schema layer only, never
persisted as a redundant column here.

Column-shape decisions reuse ``app.db.models``/``app.db.evaluation_models``'s
documented conventions (plain ``String`` for ``StrEnum``/literal values,
``JSONB`` for nested Pydantic submodels and free-form containers,
``Text`` for large free-form content):

- ``evidence_documents.evidence_corpus_id`` and
  ``evidence_chunks.evidence_corpus_id``/``evidence_document_id`` DO get real
  foreign keys: rows in these three tables only ever come from a
  ``RegisterEvidenceCorpus`` service call that always holds a real, in-hand
  manifest/document set end-to-end (corpus registration is triggered
  out-of-band via CLI/internal-service call, not per-HTTP-request), so there
  is no documented, load-bearing behaviour a foreign key here would
  contradict, and referential integrity is worth enforcing -- the same
  rationale ``app.db.evaluation_models`` already documents for its own
  benchmark-run foreign keys.
- ``evidence_corpus_manifests.dataset_snapshot_id``,
  ``evidence_documents.dataset_snapshot_id``/``scenario_id``, and
  ``evidence_chunks.dataset_snapshot_id``/``scenario_id`` deliberately have
  NO foreign key: scenarios are never independently persisted as their own
  DB rows anywhere in this system (a dataset snapshot is regenerated from
  ``(seed, scenario_count)``, never stored row by row -- see
  ``app.evaluation.dataset``'s module docstring), so there is no
  ``scenarios``/``dataset_snapshots`` table for these columns to reference.
  This mirrors ``app.db.evaluation_models``'s own ``predictions.scenario_id``
  no-FK precedent, which is itself consistent with ``app.db.models``'s
  documented no-FK-on-unresolvable-reference convention.
- ``evidence_chunks`` carries a unique constraint on
  ``(evidence_document_id, chunk_index)`` (``uq_evidence_chunks_document_chunk_index``):
  a document's chunk indices must be unique -- the deterministic-ordering/
  no-duplicate-chunk invariant enforced at the database layer, not just by
  generator convention.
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
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.models import metadata

evidence_corpus_manifests = Table(
    "evidence_corpus_manifests",
    metadata,
    Column("manifest_id", Uuid(as_uuid=True), primary_key=True),
    # Deliberately NO FK -- dataset snapshots are never independently
    # persisted as their own DB rows anywhere in this system; see module
    # docstring.
    Column("dataset_snapshot_id", Uuid(as_uuid=True), nullable=False),
    Column("scenario_ids", JSONB, nullable=False),
    Column("generator_id", String, nullable=False),
    Column("generator_version", String, nullable=False),
    Column("generator_config_version", String, nullable=False),
    Column("seed", BigInteger, nullable=False),
    Column("document_count", Integer, nullable=False),
    Column("chunk_count", Integer, nullable=False),
    Column("content_checksum", String, nullable=False),
    Column("provenance", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
)

evidence_documents = Table(
    "evidence_documents",
    metadata,
    Column("evidence_document_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "evidence_corpus_id",
        Uuid(as_uuid=True),
        ForeignKey("evidence_corpus_manifests.manifest_id"),
        nullable=False,
    ),
    # Deliberately NO FK -- see module docstring.
    Column("dataset_snapshot_id", Uuid(as_uuid=True), nullable=False),
    # Deliberately NO FK -- scenarios are never independently persisted as
    # their own DB rows anywhere in this system; see module docstring.
    Column("scenario_id", Uuid(as_uuid=True), nullable=False),
    Column("document_type", String, nullable=False),
    Column("source_category", String, nullable=False),
    Column("document_timestamp", TIMESTAMP(timezone=True), nullable=False),
    Column("content", Text, nullable=False),
    Column("evidentiary_stance", String, nullable=False),
    Column("reliability", String, nullable=True),
    Column("content_checksum", String, nullable=False),
    Column("schema_version", String, nullable=False),
    Column("related_entity_ids", JSONB, nullable=False),
    Column("related_evidence_item_ids", JSONB, nullable=False),
    Column("provenance", JSONB, nullable=False),
)

Index(
    "ix_evidence_documents_list_for_corpus",
    evidence_documents.c.evidence_corpus_id,
    evidence_documents.c.document_timestamp,
    evidence_documents.c.evidence_document_id,
)

evidence_chunks = Table(
    "evidence_chunks",
    metadata,
    Column("evidence_chunk_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "evidence_document_id",
        Uuid(as_uuid=True),
        ForeignKey("evidence_documents.evidence_document_id"),
        nullable=False,
    ),
    Column(
        "evidence_corpus_id",
        Uuid(as_uuid=True),
        ForeignKey("evidence_corpus_manifests.manifest_id"),
        nullable=False,
    ),
    # Deliberately NO FK -- see module docstring.
    Column("dataset_snapshot_id", Uuid(as_uuid=True), nullable=False),
    # Deliberately NO FK -- scenarios are never independently persisted as
    # their own DB rows anywhere in this system; see module docstring.
    Column("scenario_id", Uuid(as_uuid=True), nullable=False),
    Column("chunk_index", Integer, nullable=False),
    Column("start_char", Integer, nullable=False),
    Column("end_char", Integer, nullable=False),
    Column("content", Text, nullable=False),
    Column("document_timestamp", TIMESTAMP(timezone=True), nullable=False),
    Column("source_category", String, nullable=False),
    Column("content_checksum", String, nullable=False),
    Column("schema_version", String, nullable=False),
    Column("provenance", JSONB, nullable=False),
    UniqueConstraint(
        "evidence_document_id", "chunk_index", name="uq_evidence_chunks_document_chunk_index"
    ),
)

Index(
    "ix_evidence_chunks_list_for_document",
    evidence_chunks.c.evidence_document_id,
    evidence_chunks.c.chunk_index,
)
