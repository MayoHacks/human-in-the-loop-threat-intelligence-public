"""SQLAlchemy Core table metadata for the four Task 5A-4B claim/citation/
human-review-packet tables (ADR-0013): ``claims``, ``citations``,
``claim_evidence_links``, ``human_review_packets``.

Sibling to ``app.db.explanation_models``/``app.db.retrieval_run_models``
(and, one layer up, ``app.db.models``): ``app.db.models.metadata`` is
imported and reused here so one future Alembic ``autogenerate`` target
covers every table, but none of those sibling modules is ever modified by
this one. Plain Core ``Table`` objects, matching every sibling's choice of
Core over declarative ORM entities. ``app.adapters.postgres
.retrieval_mappers`` converts every row to/from the frozen Pydantic domain
types in ``app.schemas.claims`` -- never through this module directly.

These four tables back exactly Task 5A-4B's domain contracts
(``AnalysisClaim``, ``EvidenceCitation``, ``ClaimEvidenceLink``,
``HumanReviewPacket``, ``backend/app/schemas/claims.py``) -- nothing else
(``explanation_runs``/``feature_contribution_records``/
``rule_explanation_components`` are Task 5A-4A's tables, not this task's).

**Persistence structure (plan section L):** ``human_review_packets`` is the
aggregate root; ``claims``, ``citations``, and ``claim_evidence_links`` are
immutable, ordered child records, each addressable only through their
owning ``packet_id``.

**Ownership-linkage mechanism (plan section L, added 2026-08-03):**
``claims.packet_id``/``citations.packet_id``/``claim_evidence_links
.packet_id`` are ORM-table-only columns -- injected by the mapper at write
time, never a field on the ``AnalysisClaim``/``EvidenceCitation``/
``ClaimEvidenceLink`` domain schemas themselves, exactly mirroring
``retrieval_results.run_id``'s established precedent. A child row whose
resolved ``packet_id`` would disagree with the packet being persisted in
the same ``add`` call is rejected via ``OwnershipIntegrityError`` at the
repository layer, before any row is written.

Column-shape decisions:

- ``citations.chunk_id`` is a real, non-nullable foreign key to
  ``evidence_chunks.evidence_chunk_id`` (Task 5A-2A's already-persisted,
  real table) -- a citation cannot reference a nonexistent chunk.
- ``claim_evidence_links.claim_id``/``.citation_id`` are real, non-nullable
  foreign keys to ``claims.claim_id``/``citations.citation_id``.
- ``human_review_packets.assessment_id`` is a real, nullable foreign key to
  ``assessments.assessment_id`` (mirroring ``explanation_runs
  .assessment_id``'s identical nullable-FK precedent -- populated for the
  DETERMINISTIC_RULES path, NULL for LOGISTIC_REGRESSION).
  ``human_review_packets.evidence_bundle_id`` is a real, non-nullable
  foreign key to ``evidence_bundles.bundle_id``.
  ``human_review_packets.explanation_id`` is a real, non-nullable foreign
  key to ``explanation_runs.explanation_id``.
- ``human_review_packets.dataset_snapshot_id``/``.scenario_id`` deliberately
  have NO foreign key, mirroring every other Phase 5A table's documented
  convention for those two column names.
- ``human_review_packets.checksum`` carries a ``CheckConstraint``
  (``ck_human_review_packets_checksum_length``) enforcing a 64-character
  (sha256 hex digest) length, mirroring ``evidence_bundles.checksum``'s/
  ``explanation_runs.checksum``'s identical precedent -- PostgreSQL
  enforces this structural constraint only, never independently
  recomputing the cryptographic checksum (Decision 4, point 7).
- No ``UPDATE``/``DELETE`` path exists anywhere in the repository layer for
  any of these four tables -- a later human decision always produces a
  *new*, independently checksummed ``human_review_packets`` row (plus a
  fresh copy of its claims/citations/links), never an edit of the original
  (Decision 4, point 6).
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
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.models import metadata

claims = Table(
    "claims",
    metadata,
    Column("claim_id", Uuid(as_uuid=True), primary_key=True),
    # Table-only linkage column -- never a field on AnalysisClaim itself;
    # see module docstring.
    Column(
        "packet_id",
        Uuid(as_uuid=True),
        ForeignKey("human_review_packets.packet_id"),
        nullable=False,
    ),
    Column("claim_type", String, nullable=False),
    Column("claim_text", Text, nullable=False),
    Column("support_level", String, nullable=False),
    Column("supporting_citation_ids", JSONB, nullable=False),
    Column("contradicting_citation_ids", JSONB, nullable=False),
    Column("has_sufficient_support", Boolean, nullable=False),
    Column("insufficient_support_reason", Text, nullable=True),
    Column("generator_id", String, nullable=False),
    Column("generator_version", String, nullable=False),
    Column("provenance", JSONB, nullable=False),
    # Deliberately NO FK -- dataset snapshots/scenarios are never
    # independently persisted as their own DB rows anywhere in this system;
    # see app.db.evidence_corpus_models's own precedent.
    Column("dataset_snapshot_id", Uuid(as_uuid=True), nullable=False),
    Column("scenario_id", Uuid(as_uuid=True), nullable=False),
    Column("assessment_id", Uuid(as_uuid=True), nullable=True),
    Column("stable_order", Integer, nullable=False),
)

Index("ix_claims_packet_order", claims.c.packet_id, claims.c.stable_order)

citations = Table(
    "citations",
    metadata,
    Column("citation_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "packet_id",
        Uuid(as_uuid=True),
        ForeignKey("human_review_packets.packet_id"),
        nullable=False,
    ),
    Column(
        "chunk_id",
        Uuid(as_uuid=True),
        ForeignKey("evidence_chunks.evidence_chunk_id"),
        nullable=False,
    ),
    # Deliberately NO separate FK -- denormalized for convenience; the real
    # referential check is via chunk_id, mirroring
    # retrieval_results.evidence_document_id's identical precedent.
    Column("document_id", Uuid(as_uuid=True), nullable=False),
    Column("quoted_excerpt", Text, nullable=False),
    Column("source_chunk_checksum", String, nullable=False),
    Column("retrieval_score", Float, nullable=False),
    Column("classification", String, nullable=False),
    Column("provenance", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("stable_order", Integer, nullable=False),
)

Index("ix_citations_packet_order", citations.c.packet_id, citations.c.stable_order)

claim_evidence_links = Table(
    "claim_evidence_links",
    metadata,
    Column("link_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "packet_id",
        Uuid(as_uuid=True),
        ForeignKey("human_review_packets.packet_id"),
        nullable=False,
    ),
    Column("claim_id", Uuid(as_uuid=True), ForeignKey("claims.claim_id"), nullable=False),
    Column(
        "citation_id", Uuid(as_uuid=True), ForeignKey("citations.citation_id"), nullable=False
    ),
    Column("relationship", String, nullable=False),
    Column("link_version", String, nullable=False),
    Column("provenance", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("stable_order", Integer, nullable=False),
)

Index("ix_claim_evidence_links_packet_order", claim_evidence_links.c.packet_id,
      claim_evidence_links.c.stable_order)

human_review_packets = Table(
    "human_review_packets",
    metadata,
    Column("packet_id", Uuid(as_uuid=True), primary_key=True),
    Column("schema_version", String, nullable=False),
    # Deliberately NO FK -- see module docstring.
    Column("dataset_snapshot_id", Uuid(as_uuid=True), nullable=True),
    Column("scenario_id", Uuid(as_uuid=True), nullable=True),
    Column(
        "assessment_id",
        Uuid(as_uuid=True),
        ForeignKey("assessments.assessment_id"),
        nullable=True,
    ),
    Column(
        "explanation_id",
        Uuid(as_uuid=True),
        ForeignKey("explanation_runs.explanation_id"),
        nullable=False,
    ),
    Column(
        "evidence_bundle_id",
        Uuid(as_uuid=True),
        ForeignKey("evidence_bundles.bundle_id"),
        nullable=False,
    ),
    Column("explanation_kind", String, nullable=False),
    Column("raw_probability", Float, nullable=True),
    Column("calibrated_probability", Float, nullable=True),
    Column("risk_score", Float, nullable=True),
    Column("risk_tier", String, nullable=True),
    Column("threshold", Float, nullable=True),
    Column("should_abstain", Boolean, nullable=False),
    Column("abstention_reason_codes", JSONB, nullable=False),
    Column("uncertainty_lower", Float, nullable=True),
    Column("uncertainty_upper", Float, nullable=True),
    Column("supporting_evidence_count", Integer, nullable=False),
    Column("contradicting_evidence_count", Integer, nullable=False),
    Column("missing_evidence_indicators", Boolean, nullable=False),
    Column("baseline_vs_trained_comparison", JSONB, nullable=True),
    Column("model_version", String, nullable=True),
    Column("ruleset_version", String, nullable=True),
    Column("provenance", JSONB, nullable=False),
    Column("decision", String, nullable=True),
    Column("reviewer_id", String, nullable=True),
    Column("rationale", Text, nullable=True),
    Column("decided_at", TIMESTAMP(timezone=True), nullable=True),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("disclosure", Text, nullable=False),
    Column("checksum", String, nullable=False),
    CheckConstraint(
        "length(checksum) = 64", name="ck_human_review_packets_checksum_length"
    ),
)
