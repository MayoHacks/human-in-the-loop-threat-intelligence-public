"""SQLAlchemy Core table metadata for the five Phase 6 Task 6D tables
(ADR-0014 D11): ``generation_attempts``, ``analyst_outputs``,
``analyst_narrative_segments``, ``verification_results``,
``verification_checks``.

Sibling to ``app.db.claims_models``/``app.db.explanation_models``/
``app.db.retrieval_run_models`` (and, one layer up, ``app.db.models``):
``app.db.models.metadata`` is imported and reused here so one future
Alembic ``autogenerate`` target covers every table, but none of those
sibling modules is ever modified by this one. Plain Core ``Table`` objects,
matching every sibling's choice of Core over declarative ORM entities.
``app.adapters.postgres.analyst_mappers`` converts every row to/from the
frozen Pydantic domain types in ``app.schemas.analyst`` -- never through
this module directly.

**Persistence structure:** ``generation_attempts`` is an independent,
append-only per-invocation log row (one row per provider-invocation
attempt, succeeded or failed). ``analyst_outputs`` is an aggregate root;
``analyst_narrative_segments`` is its immutable, ordered child family,
addressable only through its owning ``output_id``. ``verification_results``
is a second aggregate root (one per ``AnalystOutput``, 1:1);
``verification_checks`` is its immutable, ordered child family, addressable
only through its owning ``verification_id``.

**Foreign-key shape (ADR-0014 D11, resolves architecture-reviewer finding
AR-1):**

- ``generation_attempts.human_review_packet_id`` carries a real,
  non-nullable foreign key to ``human_review_packets.packet_id`` -- the
  **one and only** Phase 6 foreign key into a Phase 5A table, matching this
  codebase's actual convention for a genuine single-parent-aggregate
  relationship (e.g. ``human_review_packets.explanation_id``/
  ``.evidence_bundle_id``, ``explanation_runs.assessment_id``, the
  Training<->Evaluation cross-bundle foreign keys), all sharing one
  unnamespaced Postgres schema.
- ``generation_attempts.analyst_output_id``/``.verification_id`` are
  deliberately **NOT** declared as foreign keys. This is what makes
  ADR-0014 D7's attempt-row-first, single-transaction insert order legal:
  both ids are pre-minted by the caller (Task 6E's ``AnalystAgent``, via its
  injected ``id_factory``) before any row is written, so the
  ``generation_attempts`` row can legally carry them before the rows they
  name exist yet -- both become valid, real rows by the end of the same
  transaction. A real foreign key here would make that insert order
  impossible.
- ``analyst_outputs.human_review_packet_id`` is deliberately **NOT** a
  foreign key -- a denormalized copy for convenient querying, exactly
  mirroring ``claims.dataset_snapshot_id``'s/``human_review_packets
  .dataset_snapshot_id``'s identical "no independently-registered row for
  this concept" precedent. ``generation_attempts.human_review_packet_id``
  (above) is the only Phase 6 foreign key into a Phase 5A table (ADR-0014
  D11 states this explicitly).
- ``analyst_outputs.attempt_id`` carries a real, non-nullable foreign key to
  ``generation_attempts.attempt_id``, **plus a UNIQUE constraint** on
  ``attempt_id``. The unique constraint is Task 6D's own well-precedented
  addition (not literal ADR-0014/plan text) -- it enforces the genuine 1:1
  parent/child relationship between one generation attempt and its (at
  most one) resulting output, exactly mirroring
  ``evidence_bundles.retrieval_run_id``'s identical unique-foreign-key-
  column pattern for a genuine 1:1 relationship
  (``app.db.retrieval_run_models``).
- ``analyst_narrative_segments.output_id`` is a table-only linkage column
  (never a domain field on ``AnalystNarrativeSegment`` itself) carrying a
  real, non-nullable foreign key to ``analyst_outputs.output_id`` --
  mirrors ``claims.packet_id``'s identical table-only-linkage-column
  precedent exactly.
- ``verification_results.analyst_output_id`` carries a real, non-nullable
  foreign key to ``analyst_outputs.output_id``, **plus a UNIQUE constraint**
  -- Task 6D's own addition, same 1:1 reasoning as ``analyst_outputs
  .attempt_id`` above: one verification per output.
- ``verification_checks.verification_id`` is a table-only linkage column
  carrying a real, non-nullable foreign key to
  ``verification_results.verification_id``, **plus a UNIQUE constraint on
  ``(verification_id, check_id)``** -- Task 6D's own addition, enforcing at
  the database level that no ``VerificationCheckId`` appears twice for the
  same ``VerificationResult`` (the plan's own nineteen-check test matrix
  requires "no duplicates per VerificationResult where prohibited").

**Database-level append-only immutability (ADR-0014 D11, resolves
test-auditor finding F-3):** the Phase 6 Alembic migration installs a
``BEFORE UPDATE OR DELETE FOR EACH ROW`` trigger and a ``BEFORE TRUNCATE FOR
EACH STATEMENT`` trigger on **``generation_attempts``** and
**``verification_results``** only, both calling one PL/pgSQL function per
table that unconditionally raises -- mirroring
``d692b4727a28_model_lifecycle_immutability.py``'s mechanism exactly.
``analyst_outputs``/``analyst_narrative_segments``/``verification_checks``
are not required to carry this trigger by ADR-0014 D11 (a future task may
extend it if warranted); this module's application layer still exposes no
``UPDATE``/``DELETE`` repository method for any of the five tables.

**``failure_detail``/``diagnostic_excerpt`` are ``VARCHAR(500)``-bounded at
the database level**, not just the Pydantic level (ADR-0014 D11's
"defense in depth" requirement) -- see ``generation_attempts.failure_detail``
and ``analyst_outputs.diagnostic_excerpt`` below.

``generation_attempts``/``analyst_outputs``/``verification_results.checksum``
each carry a ``CheckConstraint`` enforcing a 64-character (sha256 hex
digest) length, mirroring ``human_review_packets.checksum``'s/
``evidence_bundles.checksum``'s identical precedent -- PostgreSQL enforces
this structural constraint only, never independently recomputing the
cryptographic checksum.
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

generation_attempts = Table(
    "generation_attempts",
    metadata,
    Column("attempt_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "human_review_packet_id",
        Uuid(as_uuid=True),
        ForeignKey("human_review_packets.packet_id"),
        nullable=False,
    ),
    Column("provider_id", String, nullable=False),
    Column("provider_adapter_version", String, nullable=False),
    Column("provider_model_id", String, nullable=True),
    Column("prompt_id", String, nullable=True),
    Column("prompt_version", String, nullable=True),
    Column("context_builder_version", String, nullable=False),
    Column("input_context_hash", String, nullable=False),
    Column("status", String, nullable=False),
    Column("failure_category", String, nullable=True),
    Column("failure_detail", String(500), nullable=True),
    Column("provider_request_id", String, nullable=True),
    Column("token_usage_prompt", Integer, nullable=True),
    Column("token_usage_completion", Integer, nullable=True),
    Column("latency_ms", Integer, nullable=True),
    # Deliberately NO foreign key on either -- see module docstring.
    Column("analyst_output_id", Uuid(as_uuid=True), nullable=True),
    Column("verification_id", Uuid(as_uuid=True), nullable=True),
    Column("is_synthetic", Boolean, nullable=False),
    Column("provenance", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("disclosure", Text, nullable=False),
    Column("checksum", String, nullable=False),
    CheckConstraint("length(checksum) = 64", name="ck_generation_attempts_checksum_length"),
)

Index(
    "ix_generation_attempts_packet_created",
    generation_attempts.c.human_review_packet_id,
    generation_attempts.c.created_at,
)

analyst_outputs = Table(
    "analyst_outputs",
    metadata,
    Column("output_id", Uuid(as_uuid=True), primary_key=True),
    Column("schema_version", String, nullable=False),
    # Deliberately NO FK -- denormalized copy; see module docstring.
    Column("human_review_packet_id", Uuid(as_uuid=True), nullable=False),
    Column(
        "attempt_id",
        Uuid(as_uuid=True),
        ForeignKey("generation_attempts.attempt_id"),
        nullable=False,
    ),
    Column("should_abstain", Boolean, nullable=False),
    Column("abstention_reason_codes", JSONB, nullable=False),
    Column("uncertainty_lower", Float, nullable=True),
    Column("uncertainty_upper", Float, nullable=True),
    Column("provider_id", String, nullable=False),
    Column("provider_adapter_version", String, nullable=False),
    Column("provider_model_id", String, nullable=False),
    Column("prompt_id", String, nullable=False),
    Column("prompt_version", String, nullable=False),
    Column("context_builder_version", String, nullable=False),
    Column("generator_id", String, nullable=False),
    Column("generator_version", String, nullable=False),
    Column("input_context_hash", String, nullable=False),
    Column("normalized_output_hash", String, nullable=False),
    Column("finish_reason", String, nullable=True),
    Column("provider_request_id", String, nullable=True),
    Column("token_usage_prompt", Integer, nullable=True),
    Column("token_usage_completion", Integer, nullable=True),
    Column("token_usage_total", Integer, nullable=True),
    Column("latency_ms", Integer, nullable=True),
    Column("diagnostic_excerpt", String(500), nullable=True),
    Column("is_synthetic", Boolean, nullable=False),
    Column("provenance", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("disclosure", Text, nullable=False),
    Column("checksum", String, nullable=False),
    CheckConstraint("length(checksum) = 64", name="ck_analyst_outputs_checksum_length"),
    # Task 6D's own addition -- see module docstring: genuine 1:1
    # attempt/output relationship, mirroring
    # evidence_bundles.retrieval_run_id's identical unique-FK-column pattern.
    UniqueConstraint("attempt_id", name="uq_analyst_outputs_attempt_id"),
)

Index(
    "ix_analyst_outputs_packet_created",
    analyst_outputs.c.human_review_packet_id,
    analyst_outputs.c.created_at,
)

analyst_narrative_segments = Table(
    "analyst_narrative_segments",
    metadata,
    Column("segment_id", Uuid(as_uuid=True), primary_key=True),
    # Table-only linkage column -- never a field on AnalystNarrativeSegment
    # itself; see module docstring (mirrors claims.packet_id).
    Column(
        "output_id",
        Uuid(as_uuid=True),
        ForeignKey("analyst_outputs.output_id"),
        nullable=False,
    ),
    Column("sequence_index", Integer, nullable=False),
    Column("segment_kind", String, nullable=False),
    Column("text", Text, nullable=False),
    Column("cited_citation_ids", JSONB, nullable=False),
)

Index(
    "ix_analyst_narrative_segments_output_order",
    analyst_narrative_segments.c.output_id,
    analyst_narrative_segments.c.sequence_index,
)

verification_results = Table(
    "verification_results",
    metadata,
    Column("verification_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "analyst_output_id",
        Uuid(as_uuid=True),
        ForeignKey("analyst_outputs.output_id"),
        nullable=False,
    ),
    Column("verifier_id", String, nullable=False),
    Column("verifier_version", String, nullable=False),
    Column("overall_status", String, nullable=False),
    Column("is_synthetic", Boolean, nullable=False),
    Column("provenance", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("disclosure", Text, nullable=False),
    Column("checksum", String, nullable=False),
    CheckConstraint("length(checksum) = 64", name="ck_verification_results_checksum_length"),
    # Task 6D's own addition -- see module docstring: genuine 1:1
    # output/verification relationship.
    UniqueConstraint("analyst_output_id", name="uq_verification_results_analyst_output_id"),
)

verification_checks = Table(
    "verification_checks",
    metadata,
    # Synthetic primary key, minted at write time -- VerificationCheckResult
    # carries no id of its own; mirrors retrieval_results
    # .retrieval_result_id's identical precedent.
    Column("verification_check_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "verification_id",
        Uuid(as_uuid=True),
        ForeignKey("verification_results.verification_id"),
        nullable=False,
    ),
    Column("sequence_index", Integer, nullable=False),
    Column("check_id", String, nullable=False),
    Column("passed", Boolean, nullable=False),
    Column("is_deterministically_checkable", Boolean, nullable=False),
    Column("detail", Text, nullable=False),
    # Task 6D's own addition -- see module docstring: no VerificationCheckId
    # may appear twice for the same VerificationResult.
    UniqueConstraint("verification_id", "check_id", name="uq_verification_checks_id_check"),
)

Index(
    "ix_verification_checks_verification_order",
    verification_checks.c.verification_id,
    verification_checks.c.sequence_index,
)
