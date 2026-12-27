"""SQLAlchemy Core table metadata for the six persisted aggregates (Phase 3B;
ADR-0009).

Plain Core ``Table`` objects, not declarative ORM entities -- per
``app.repositories.interfaces``'s own module docstring, no SQLAlchemy type
may ever appear in a repository Protocol signature, so nothing here is a
domain model. ``app.adapters.postgres.repositories`` (via
``app.adapters.postgres.mappers``) explicitly converts every row to/from the
frozen Pydantic models in ``app.schemas``; ORM identity-map/session-attached
object semantics are actively unwanted for that boundary.

Column-shape decisions, so they don't need re-deriving by every reader:

- Enum-valued domain fields (e.g. ``ObservedEvent.category``,
  ``Assessment.risk_tier``) are stored as plain ``String`` columns holding
  the ``StrEnum`` member's ``.value`` -- not a native Postgres ``ENUM``
  type -- so a later Alembic migration never has to manage enum-type
  alteration alongside table alteration.
- Nested Pydantic submodels and free-form containers (``Provenance``,
  ``GenerationMetadata``, risk factors, review dispositions'
  ``revised_assessment``, ``AuditEvent.details``, id lists) are stored as
  ``JSONB`` -- they round-trip through each submodel's own
  ``model_dump(mode="json")``/``model_validate``, never through this
  module directly (see ``app.adapters.postgres.mappers``).
- No foreign key is declared on any column that stores a *list* of ids
  (``observed_events.entity_ids``, ``assessments.subject_entity_ids``,
  ``assessments.evidence_ids``): ``EntityRepository.list_by_ids`` is
  documented to silently skip unresolvable ids (an unresolved reference is
  a reported information gap, not an error -- see that Protocol's
  docstring), so enforcing referential integrity on those columns would
  contradict a documented, load-bearing domain behaviour.
- No foreign key is declared on ``audit_events.subject_id``: ``subject_id``
  can address more than one aggregate type (disambiguated at the
  application layer by the sibling ``subject_type`` free-text column), so
  there is no single table it could reference. It still gets its own index
  for ``list_for_subject``.
- No foreign key is declared on ``evidence_items.observed_event_id`` or
  ``human_reviews.assessment_id``: neither ``EvidenceRepository.add`` nor
  ``ReviewRepository.add`` (see ``app.repositories.interfaces``) documents
  a requirement that the referenced parent already exist, and the
  repository contract test suite deliberately exercises each repository
  Protocol in isolation -- enforcing referential integrity here would
  contradict that documented, load-bearing test behaviour. Both columns
  keep their existing list-query indexes
  (``ix_evidence_items_list_for_event``,
  ``ix_human_reviews_list_for_assessment``).
- The audit-immutability triggers (ADR-0010) are Alembic migration
  concerns, not table metadata, and are deliberately not defined here.
"""

from sqlalchemy import (
    TIMESTAMP,
    Boolean,
    Column,
    Float,
    ForeignKey,
    Index,
    MetaData,
    String,
    Table,
    Text,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

observed_events = Table(
    "observed_events",
    metadata,
    Column("event_id", Uuid(as_uuid=True), primary_key=True),
    Column("category", String, nullable=False),
    Column("occurred_at", TIMESTAMP(timezone=True), nullable=False),
    Column("observed_at", TIMESTAMP(timezone=True), nullable=False),
    Column("entity_ids", JSONB, nullable=False),
    Column("source_record_id", Uuid(as_uuid=True), nullable=True),
    Column("summary", Text, nullable=False),
    Column("is_synthetic", Boolean, nullable=False),
    Column("provenance", JSONB, nullable=False),
)

evidence_items = Table(
    "evidence_items",
    metadata,
    Column("evidence_id", Uuid(as_uuid=True), primary_key=True),
    Column("evidence_type", String, nullable=False),
    Column("reliability", String, nullable=False),
    Column("corroboration_status", String, nullable=False),
    Column(
        "observed_event_id",
        Uuid(as_uuid=True),
        nullable=True,
    ),
    Column("source_record_id", Uuid(as_uuid=True), nullable=True),
    Column("content", Text, nullable=False),
    Column("collected_at", TIMESTAMP(timezone=True), nullable=False),
    Column("is_synthetic", Boolean, nullable=False),
    Column("provenance", JSONB, nullable=False),
)

Index(
    "ix_evidence_items_list_for_event",
    evidence_items.c.observed_event_id,
    evidence_items.c.collected_at,
    evidence_items.c.evidence_id,
)

entities = Table(
    "entities",
    metadata,
    Column("entity_id", Uuid(as_uuid=True), primary_key=True),
    Column("entity_type", String, nullable=False),
    Column("affiliation", String, nullable=False),
    Column("display_name", Text, nullable=False),
    Column("description", Text, nullable=True),
    Column("attributes", JSONB, nullable=False),
    Column("is_synthetic", Boolean, nullable=False),
    Column("provenance", JSONB, nullable=False),
)

assessments = Table(
    "assessments",
    metadata,
    Column("assessment_id", Uuid(as_uuid=True), primary_key=True),
    Column("subject_entity_ids", JSONB, nullable=False),
    Column("evidence_ids", JSONB, nullable=False),
    Column("risk_score", Float, nullable=False),
    Column("risk_tier", String, nullable=False),
    Column("risk_factors", JSONB, nullable=False),
    Column("confidence", JSONB, nullable=False),
    Column("uncertainty", JSONB, nullable=False),
    Column("narrative", Text, nullable=False),
    Column("information_gaps", JSONB, nullable=False),
    Column("generated_at", TIMESTAMP(timezone=True), nullable=False),
    Column("model_version", String, nullable=False),
    Column("review_status", String, nullable=False),
    Column("human_approved", Boolean, nullable=False),
    Column("is_synthetic", Boolean, nullable=False),
    Column("provenance", JSONB, nullable=False),
)

Index(
    "ix_assessments_list",
    assessments.c.generated_at,
    assessments.c.assessment_id,
)

human_reviews = Table(
    "human_reviews",
    metadata,
    Column("review_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "assessment_id",
        Uuid(as_uuid=True),
        nullable=False,
    ),
    Column("reviewer_id", String, nullable=False),
    Column("decision", String, nullable=False),
    Column("rationale", Text, nullable=False),
    Column("reviewed_at", TIMESTAMP(timezone=True), nullable=False),
    Column("revised_assessment", JSONB, nullable=True),
    Column("escalation_reason", Text, nullable=True),
    Column("is_synthetic", Boolean, nullable=False),
    # Task 8B (ADR-0016 D6/D7/D18): optional provenance reference to the
    # HumanReviewPacket a reviewer was looking at when they decided.
    # Metadata only -- never a gate on review authority. A real FK into a
    # later-phase (Phase 5A) table, the same one-directional exception to
    # the original six tables' FK-less convention ``human_review_packets
    # .assessment_id`` already established in the opposite direction (see
    # module docstring and ADR-0016 D18).
    Column(
        "reviewed_packet_id",
        Uuid(as_uuid=True),
        ForeignKey("human_review_packets.packet_id"),
        nullable=True,
    ),
)

Index(
    "ix_human_reviews_list_for_assessment",
    human_reviews.c.assessment_id,
    human_reviews.c.reviewed_at,
    human_reviews.c.review_id,
)

Index(
    "ix_human_reviews_reviewed_packet_id",
    human_reviews.c.reviewed_packet_id,
)

# Terminal-uniqueness invariant (Task 9C, ADR-0017 D2): at most one
# terminal (APPROVED/MODIFIED/REJECTED) HumanReview row per assessment_id.
# A partial unique index only constrains rows currently in one of those
# three decisions -- any number of ESCALATED rows for the same
# assessment_id, and terminal rows for different assessment_ids, are
# unaffected -- and is enforced by Postgres itself on every INSERT, closing
# the TOCTOU race disclosed in ADR-0016 D13 that the application-level
# is_finalized() pre-check alone cannot close.
Index(
    "uq_human_reviews_one_terminal_per_assessment",
    human_reviews.c.assessment_id,
    unique=True,
    postgresql_where=text("decision IN ('approved', 'modified', 'rejected')"),
)

audit_events = Table(
    "audit_events",
    metadata,
    Column("event_id", Uuid(as_uuid=True), primary_key=True),
    Column("action", String, nullable=False),
    Column("occurred_at", TIMESTAMP(timezone=True), nullable=False),
    Column("actor", String, nullable=False),
    Column("actor_type", String, nullable=False),
    Column("subject_type", String, nullable=False),
    Column("subject_id", Uuid(as_uuid=True), nullable=False),
    Column("previous_state", Text, nullable=True),
    Column("new_state", Text, nullable=True),
    Column("reason", Text, nullable=True),
    Column("ruleset_version", String, nullable=True),
    Column("details", JSONB, nullable=False),
    Column("is_synthetic", Boolean, nullable=False),
    Column("provenance", JSONB, nullable=True),
)

Index(
    "ix_audit_events_list_for_subject",
    audit_events.c.subject_id,
    audit_events.c.occurred_at,
    audit_events.c.event_id,
)
Index(
    "ix_audit_events_list_all",
    audit_events.c.occurred_at,
    audit_events.c.event_id,
)
