"""initial schema

Creates the six tables backing the persisted aggregates, matching
``app.db.models`` exactly (columns, types, indexes, foreign keys). See that
module's docstring for the column-shape rationale (enums as ``String``,
nested/free-form data as ``JSONB``, and the documented cases where a
foreign key is deliberately *not* declared).

Revision ID: 6f16aee5d923
Revises:
Create Date: 2026-07-21 23:20:45.365297

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "6f16aee5d923"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "observed_events",
        sa.Column("event_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("occurred_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("observed_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("entity_ids", JSONB(), nullable=False),
        sa.Column("source_record_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
    )

    op.create_table(
        "entities",
        sa.Column("entity_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("entity_type", sa.String(), nullable=False),
        sa.Column("affiliation", sa.String(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("attributes", JSONB(), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
    )

    op.create_table(
        "evidence_items",
        sa.Column("evidence_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("evidence_type", sa.String(), nullable=False),
        sa.Column("reliability", sa.String(), nullable=False),
        sa.Column("corroboration_status", sa.String(), nullable=False),
        sa.Column(
            "observed_event_id",
            sa.Uuid(as_uuid=True),
            nullable=True,
        ),
        sa.Column("source_record_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("collected_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
    )
    op.create_index(
        "ix_evidence_items_list_for_event",
        "evidence_items",
        ["observed_event_id", "collected_at", "evidence_id"],
    )

    op.create_table(
        "assessments",
        sa.Column("assessment_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("subject_entity_ids", JSONB(), nullable=False),
        sa.Column("evidence_ids", JSONB(), nullable=False),
        sa.Column("risk_score", sa.Float(), nullable=False),
        sa.Column("risk_tier", sa.String(), nullable=False),
        sa.Column("risk_factors", JSONB(), nullable=False),
        sa.Column("confidence", JSONB(), nullable=False),
        sa.Column("uncertainty", JSONB(), nullable=False),
        sa.Column("narrative", sa.Text(), nullable=False),
        sa.Column("information_gaps", JSONB(), nullable=False),
        sa.Column("generated_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("model_version", sa.String(), nullable=False),
        sa.Column("review_status", sa.String(), nullable=False),
        sa.Column("human_approved", sa.Boolean(), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
    )
    op.create_index(
        "ix_assessments_list",
        "assessments",
        ["generated_at", "assessment_id"],
    )

    op.create_table(
        "human_reviews",
        sa.Column("review_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "assessment_id",
            sa.Uuid(as_uuid=True),
            nullable=False,
        ),
        sa.Column("reviewer_id", sa.String(), nullable=False),
        sa.Column("decision", sa.String(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("reviewed_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("revised_assessment", JSONB(), nullable=True),
        sa.Column("escalation_reason", sa.Text(), nullable=True),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
    )
    op.create_index(
        "ix_human_reviews_list_for_assessment",
        "human_reviews",
        ["assessment_id", "reviewed_at", "review_id"],
    )

    op.create_table(
        "audit_events",
        sa.Column("event_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("occurred_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("actor_type", sa.String(), nullable=False),
        sa.Column("subject_type", sa.String(), nullable=False),
        sa.Column("subject_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("previous_state", sa.Text(), nullable=True),
        sa.Column("new_state", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("ruleset_version", sa.String(), nullable=True),
        sa.Column("details", JSONB(), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=True),
    )
    op.create_index(
        "ix_audit_events_list_for_subject",
        "audit_events",
        ["subject_id", "occurred_at", "event_id"],
    )
    op.create_index(
        "ix_audit_events_list_all",
        "audit_events",
        ["occurred_at", "event_id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Reverse FK-safe order: drop dependents before what they reference.
    op.drop_index("ix_audit_events_list_all", table_name="audit_events")
    op.drop_index("ix_audit_events_list_for_subject", table_name="audit_events")
    op.drop_table("audit_events")

    op.drop_index("ix_human_reviews_list_for_assessment", table_name="human_reviews")
    op.drop_table("human_reviews")

    op.drop_index("ix_assessments_list", table_name="assessments")
    op.drop_table("assessments")

    op.drop_index("ix_evidence_items_list_for_event", table_name="evidence_items")
    op.drop_table("evidence_items")

    op.drop_table("entities")

    op.drop_table("observed_events")
