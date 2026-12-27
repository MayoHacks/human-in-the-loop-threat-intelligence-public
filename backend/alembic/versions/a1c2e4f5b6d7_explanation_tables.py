"""explanation tables

Creates the three Task 5A-4A explanation tables (ADR-0013):
``explanation_runs``, ``feature_contribution_records``,
``rule_explanation_components``. Matches ``app.db.explanation_models``
exactly (columns, types, nullability, foreign keys, indexes, and check
constraints) -- see that module's docstring for the full column-shape
rationale, including which columns deliberately have no foreign key
(``dataset_snapshot_id``/``scenario_id``/``retrieval_run_id``/
``evidence_bundle_id``) versus which columns deliberately do
(``assessment_id`` -> ``assessments.assessment_id``, ``model_id`` ->
``model_manifests.model_id``, ``training_run_id`` ->
``training_runs.training_run_id``, both child tables' ``explanation_id`` ->
``explanation_runs.explanation_id``).

Tables are created in dependency order: ``explanation_runs`` ->
``feature_contribution_records`` -> ``rule_explanation_components``.
``explanation_runs.assessment_id``/``model_id``/``training_run_id``
reference already-migrated tables from the initial schema
(``6f16aee5d923``) and the Task 5A/ADR-0012 training-governance migration
(``efc8366b9b4b``).

Revision ID: a1c2e4f5b6d7
Revises: d4566293efd2
Create Date: 2026-08-01 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1c2e4f5b6d7"
down_revision: str | Sequence[str] | None = "d4566293efd2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "explanation_runs",
        sa.Column("explanation_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("schema_version", sa.String(), nullable=False),
        sa.Column("explanation_kind", sa.String(), nullable=False),
        sa.Column("explanation_generator_id", sa.String(), nullable=False),
        sa.Column("explanation_generator_version", sa.String(), nullable=False),
        # Deliberately NO FK -- see app.db.explanation_models's module
        # docstring. Nullable: populated for LOGISTIC_REGRESSION, NULL for
        # DETERMINISTIC_RULES (a Phase 2 Assessment carries no
        # dataset-snapshot/scenario concept).
        sa.Column("dataset_snapshot_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("scenario_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "assessment_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("assessments.assessment_id"),
            nullable=True,
        ),
        sa.Column(
            "model_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("model_manifests.model_id"),
            nullable=True,
        ),
        sa.Column("model_version", sa.String(), nullable=True),
        sa.Column(
            "training_run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("training_runs.training_run_id"),
            nullable=True,
        ),
        sa.Column("ruleset_id", sa.String(), nullable=True),
        sa.Column("ruleset_version", sa.String(), nullable=True),
        # Deliberately NO FK -- unvalidated, optional linkage carried
        # verbatim; see app.db.explanation_models's module docstring.
        sa.Column("retrieval_run_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("evidence_bundle_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("raw_probability", sa.Float(), nullable=True),
        sa.Column("calibrated_probability", sa.Float(), nullable=True),
        sa.Column("threshold", sa.Float(), nullable=True),
        sa.Column("calibration_present", sa.Boolean(), nullable=True),
        sa.Column("uncertainty_lower", sa.Float(), nullable=True),
        sa.Column("uncertainty_upper", sa.Float(), nullable=True),
        sa.Column("should_abstain", sa.Boolean(), nullable=False),
        sa.Column("abstention_reason_codes", JSONB(), nullable=False),
        sa.Column("abstention_rationale", sa.Text(), nullable=True),
        sa.Column("warnings", JSONB(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("disclosure", sa.Text(), nullable=False),
        sa.Column("checksum", sa.String(), nullable=False),
        sa.CheckConstraint(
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
        sa.CheckConstraint(
            "length(checksum) = 64", name="ck_explanation_runs_checksum_length"
        ),
    )

    op.create_table(
        "feature_contribution_records",
        sa.Column("feature_contribution_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "explanation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("explanation_runs.explanation_id"),
            nullable=False,
        ),
        sa.Column("feature_position", sa.Integer(), nullable=False),
        sa.Column("feature_name", sa.String(), nullable=False),
        sa.Column("feature_set_version", sa.String(), nullable=False),
        sa.Column("raw_value", sa.Float(), nullable=False),
        sa.Column("preprocessed_value", sa.Float(), nullable=False),
        sa.Column("coefficient", sa.Float(), nullable=False),
        sa.Column("contribution", sa.Float(), nullable=False),
    )
    op.create_index(
        "ix_feature_contribution_records_explanation_position",
        "feature_contribution_records",
        ["explanation_id", "feature_position"],
    )

    op.create_table(
        "rule_explanation_components",
        sa.Column("rule_component_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "explanation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("explanation_runs.explanation_id"),
            nullable=False,
        ),
        sa.Column("rule_id", sa.String(), nullable=False),
        sa.Column("rule_version", sa.String(), nullable=False),
        sa.Column("stable_order", sa.Integer(), nullable=False),
        sa.Column("triggered", sa.Boolean(), nullable=False),
        sa.Column("contribution", sa.Float(), nullable=False),
        sa.Column("supporting_evidence_ids", JSONB(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("warning", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_rule_explanation_components_explanation_order",
        "rule_explanation_components",
        ["explanation_id", "stable_order"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Reverse FK-safe order: drop dependents before what they reference.
    op.drop_index(
        "ix_rule_explanation_components_explanation_order",
        table_name="rule_explanation_components",
    )
    op.drop_table("rule_explanation_components")

    op.drop_index(
        "ix_feature_contribution_records_explanation_position",
        table_name="feature_contribution_records",
    )
    op.drop_table("feature_contribution_records")

    op.drop_table("explanation_runs")
