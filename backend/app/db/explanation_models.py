"""SQLAlchemy Core table metadata for the three Task 5A-4A explanation
tables (ADR-0013): ``explanation_runs``, ``feature_contribution_records``,
``rule_explanation_components``.

Sibling to ``app.db.evidence_corpus_models``/``app.db.retrieval_run_models``
(and, one layer up, ``app.db.models``): ``app.db.models.metadata`` is
imported and reused here so one future Alembic ``autogenerate`` target
covers every table, but neither of those sibling modules is ever modified
by this one. Plain Core ``Table`` objects, matching every sibling's choice
of Core over declarative ORM entities -- no SQLAlchemy type may ever appear
in a repository Protocol signature (``app.repositories.retrieval_interfaces``'s
own module docstring), so nothing here is a domain model.
``app.adapters.postgres.retrieval_mappers`` converts every row to/from the
frozen Pydantic domain types in ``app.schemas.explanation`` -- never through
this module directly.

These three tables back exactly Task 5A-4A's domain contracts
(``ExplanationPacket``, ``FeatureContribution``, ``RuleExplanationComponent``,
``backend/app/schemas/explanation.py``) -- nothing else (plan section L's
Blocker-1 resolution: built in this same task, not deferred to Task 5A-4B).
No ``is_synthetic`` column exists on ``explanation_runs``: mirroring every
other Phase 5A table's convention, ``is_synthetic: Literal[True]`` is
enforced at the Pydantic domain-schema layer only, never persisted as a
redundant column here.

Column-shape decisions:

- ``explanation_runs.assessment_id`` is a real, nullable foreign key to
  ``assessments.assessment_id`` (Phase 2's already-persisted, real table --
  unlike ``dataset_snapshot_id``/``scenario_id``, which are never
  independently persisted anywhere in this system and therefore carry no
  foreign key, mirroring every other Phase 5A table's documented no-FK
  convention for those two column names).
- ``explanation_runs.model_id``/``training_run_id`` are real, nullable
  foreign keys to ``model_manifests.model_id``/``training_runs
  .training_run_id`` (Phase 4B's already-persisted, real tables) -- for the
  identical reason.
- **Exactly one of the two pairs (``assessment_id`` alone, or
  ``model_id``+``training_run_id`` together) is populated per row.** This is
  *primarily* enforced by ``ExplanationPacket``'s schema-construction-time
  ``model_validator`` (``app.schemas.explanation``, checked well before any
  row reaches this table); the ``ck_explanation_runs_kind_pairing`` ``CHECK``
  constraint below is defense-in-depth against a hypothetical direct-SQL
  bypass, not the primary enforcement layer.
- ``explanation_runs.dataset_snapshot_id``/``scenario_id`` deliberately have
  NO foreign key, mirroring every other Phase 5A table's documented
  convention for those two column names.
- ``explanation_runs.retrieval_run_id``/``evidence_bundle_id`` deliberately
  have NO foreign key: Task 5A-4A explicitly does not cross-validate these
  optional linkage fields against Task 5A-2B's retrieval tables (plan
  section H's Retrieval/EvidenceBundle linkage note, deferred to Task
  5A-4B) -- carried verbatim, unvalidated, exactly as that note describes.
- ``feature_contribution_records``/``rule_explanation_components`` each get
  their own dedicated UUID primary key (``feature_contribution_id``/
  ``rule_component_id``) distinct from any natural key, mirroring
  ``retrieval_results.retrieval_result_id``'s identical precedent. Both are
  addressable only through their owning ``explanation_id`` foreign key --
  neither has any other lookup path.
- ``explanation_runs.checksum`` carries a ``CheckConstraint``
  (``ck_explanation_runs_checksum_length``) enforcing a 64-character (sha256
  hex digest) length, mirroring ``evidence_bundles.checksum``'s identical
  precedent -- PostgreSQL enforces this structural constraint only, never
  independently recomputing the cryptographic checksum (plan section L's
  updated Decision 3's "PostgreSQL enforcement scope").
- No ``UPDATE``/``DELETE`` path exists anywhere in the repository layer for
  any of these three tables -- regenerating an explanation for the same
  identity always inserts a new versioned ``explanation_runs`` row (plus its
  own fresh child rows), never overwrites or reuses a prior child row under
  a new root.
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

explanation_runs = Table(
    "explanation_runs",
    metadata,
    Column("explanation_id", Uuid(as_uuid=True), primary_key=True),
    Column("schema_version", String, nullable=False),
    Column("explanation_kind", String, nullable=False),
    Column("explanation_generator_id", String, nullable=False),
    Column("explanation_generator_version", String, nullable=False),
    # Deliberately NO FK -- dataset snapshots/scenarios are never
    # independently persisted as their own DB rows anywhere in this system;
    # see module docstring. Nullable (deviation, documented in
    # app.schemas.explanation.ExplanationPacket's own field-level note):
    # populated for LOGISTIC_REGRESSION, correctly NULL for
    # DETERMINISTIC_RULES since a Phase 2 Assessment carries no
    # dataset-snapshot/scenario concept at all.
    Column("dataset_snapshot_id", Uuid(as_uuid=True), nullable=True),
    Column("scenario_id", Uuid(as_uuid=True), nullable=True),
    Column(
        "assessment_id",
        Uuid(as_uuid=True),
        ForeignKey("assessments.assessment_id"),
        nullable=True,
    ),
    Column(
        "model_id",
        Uuid(as_uuid=True),
        ForeignKey("model_manifests.model_id"),
        nullable=True,
    ),
    Column("model_version", String, nullable=True),
    Column(
        "training_run_id",
        Uuid(as_uuid=True),
        ForeignKey("training_runs.training_run_id"),
        nullable=True,
    ),
    Column("ruleset_id", String, nullable=True),
    Column("ruleset_version", String, nullable=True),
    # Deliberately NO FK -- unvalidated, optional linkage carried verbatim;
    # see module docstring.
    Column("retrieval_run_id", Uuid(as_uuid=True), nullable=True),
    Column("evidence_bundle_id", Uuid(as_uuid=True), nullable=True),
    Column("raw_probability", Float, nullable=True),
    Column("calibrated_probability", Float, nullable=True),
    Column("threshold", Float, nullable=True),
    Column("calibration_present", Boolean, nullable=True),
    Column("uncertainty_lower", Float, nullable=True),
    Column("uncertainty_upper", Float, nullable=True),
    Column("should_abstain", Boolean, nullable=False),
    Column("abstention_reason_codes", JSONB, nullable=False),
    Column("abstention_rationale", Text, nullable=True),
    Column("warnings", JSONB, nullable=False),
    Column("provenance", JSONB, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("disclosure", Text, nullable=False),
    Column("checksum", String, nullable=False),
    CheckConstraint(
        "("
        "explanation_kind = 'logistic_regression' AND model_id IS NOT NULL AND "
        "training_run_id IS NOT NULL AND model_version IS NOT NULL AND "
        "assessment_id IS NULL AND ruleset_id IS NULL AND ruleset_version IS NULL"
        ") OR ("
        "explanation_kind = 'deterministic_rules' AND assessment_id IS NOT NULL AND "
        "ruleset_id IS NOT NULL AND ruleset_version IS NOT NULL AND "
        "model_id IS NULL AND training_run_id IS NULL AND model_version IS NULL"
        ")",
        name="ck_explanation_runs_kind_pairing",
    ),
    CheckConstraint("length(checksum) = 64", name="ck_explanation_runs_checksum_length"),
)

feature_contribution_records = Table(
    "feature_contribution_records",
    metadata,
    Column("feature_contribution_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "explanation_id",
        Uuid(as_uuid=True),
        ForeignKey("explanation_runs.explanation_id"),
        nullable=False,
    ),
    Column("feature_position", Integer, nullable=False),
    Column("feature_name", String, nullable=False),
    Column("feature_set_version", String, nullable=False),
    Column("raw_value", Float, nullable=False),
    Column("preprocessed_value", Float, nullable=False),
    Column("coefficient", Float, nullable=False),
    Column("contribution", Float, nullable=False),
)

Index(
    "ix_feature_contribution_records_explanation_position",
    feature_contribution_records.c.explanation_id,
    feature_contribution_records.c.feature_position,
)

rule_explanation_components = Table(
    "rule_explanation_components",
    metadata,
    Column("rule_component_id", Uuid(as_uuid=True), primary_key=True),
    Column(
        "explanation_id",
        Uuid(as_uuid=True),
        ForeignKey("explanation_runs.explanation_id"),
        nullable=False,
    ),
    Column("rule_id", String, nullable=False),
    Column("rule_version", String, nullable=False),
    Column("stable_order", Integer, nullable=False),
    Column("triggered", Boolean, nullable=False),
    Column("contribution", Float, nullable=False),
    Column("supporting_evidence_ids", JSONB, nullable=False),
    Column("description", Text, nullable=False),
    Column("warning", Text, nullable=True),
)

Index(
    "ix_rule_explanation_components_explanation_order",
    rule_explanation_components.c.explanation_id,
    rule_explanation_components.c.stable_order,
)
