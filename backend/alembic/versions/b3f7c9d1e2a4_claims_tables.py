"""claims tables

Creates the four Task 5A-4B claim/citation/human-review-packet tables
(ADR-0013): ``claims``, ``citations``, ``claim_evidence_links``,
``human_review_packets``. Matches ``app.db.claims_models`` exactly
(columns, types, nullability, foreign keys, indexes, and check constraints)
-- see that module's docstring for the full column-shape rationale.

Tables are created in dependency order: ``human_review_packets`` ->
``claims`` -> ``citations`` -> ``claim_evidence_links`` (``claims``/
``citations``/``claim_evidence_links`` each reference
``human_review_packets.packet_id``; ``claim_evidence_links`` additionally
references ``claims.claim_id``/``citations.citation_id``).
``human_review_packets.assessment_id``/``.explanation_id``/
``.evidence_bundle_id`` reference already-migrated tables from the initial
schema (``6f16aee5d923``), the Task 5A-4A explanation migration
(``a1c2e4f5b6d7``), and the Task 5A-2B retrieval-run migration
(``d4566293efd2``). ``citations.chunk_id`` references the Task 5A-2A
``evidence_chunks`` table (``8e14824a3461``).

Revision ID: b3f7c9d1e2a4
Revises: a1c2e4f5b6d7
Create Date: 2026-08-04 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b3f7c9d1e2a4"
down_revision: str | Sequence[str] | None = "a1c2e4f5b6d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "human_review_packets",
        sa.Column("packet_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("schema_version", sa.String(), nullable=False),
        # Deliberately NO FK -- see app.db.claims_models's module docstring.
        sa.Column("dataset_snapshot_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("scenario_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "assessment_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("assessments.assessment_id"),
            nullable=True,
        ),
        sa.Column(
            "explanation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("explanation_runs.explanation_id"),
            nullable=False,
        ),
        sa.Column(
            "evidence_bundle_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("evidence_bundles.bundle_id"),
            nullable=False,
        ),
        sa.Column("explanation_kind", sa.String(), nullable=False),
        sa.Column("raw_probability", sa.Float(), nullable=True),
        sa.Column("calibrated_probability", sa.Float(), nullable=True),
        sa.Column("risk_score", sa.Float(), nullable=True),
        sa.Column("risk_tier", sa.String(), nullable=True),
        sa.Column("threshold", sa.Float(), nullable=True),
        sa.Column("should_abstain", sa.Boolean(), nullable=False),
        sa.Column("abstention_reason_codes", JSONB(), nullable=False),
        sa.Column("uncertainty_lower", sa.Float(), nullable=True),
        sa.Column("uncertainty_upper", sa.Float(), nullable=True),
        sa.Column("supporting_evidence_count", sa.Integer(), nullable=False),
        sa.Column("contradicting_evidence_count", sa.Integer(), nullable=False),
        sa.Column("missing_evidence_indicators", sa.Boolean(), nullable=False),
        sa.Column("baseline_vs_trained_comparison", JSONB(), nullable=True),
        sa.Column("model_version", sa.String(), nullable=True),
        sa.Column("ruleset_version", sa.String(), nullable=True),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("decision", sa.String(), nullable=True),
        sa.Column("reviewer_id", sa.String(), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("disclosure", sa.Text(), nullable=False),
        sa.Column("checksum", sa.String(), nullable=False),
        sa.CheckConstraint(
            "length(checksum) = 64", name="ck_human_review_packets_checksum_length"
        ),
    )

    op.create_table(
        "claims",
        sa.Column("claim_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "packet_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("human_review_packets.packet_id"),
            nullable=False,
        ),
        sa.Column("claim_type", sa.String(), nullable=False),
        sa.Column("claim_text", sa.Text(), nullable=False),
        sa.Column("support_level", sa.String(), nullable=False),
        sa.Column("supporting_citation_ids", JSONB(), nullable=False),
        sa.Column("contradicting_citation_ids", JSONB(), nullable=False),
        sa.Column("has_sufficient_support", sa.Boolean(), nullable=False),
        sa.Column("insufficient_support_reason", sa.Text(), nullable=True),
        sa.Column("generator_id", sa.String(), nullable=False),
        sa.Column("generator_version", sa.String(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        # Deliberately NO FK -- see app.db.claims_models's module docstring.
        sa.Column("dataset_snapshot_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("scenario_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("assessment_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("stable_order", sa.Integer(), nullable=False),
    )
    op.create_index("ix_claims_packet_order", "claims", ["packet_id", "stable_order"])

    op.create_table(
        "citations",
        sa.Column("citation_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "packet_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("human_review_packets.packet_id"),
            nullable=False,
        ),
        sa.Column(
            "chunk_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("evidence_chunks.evidence_chunk_id"),
            nullable=False,
        ),
        # Deliberately NO separate FK -- denormalized for convenience; see
        # app.db.claims_models's module docstring.
        sa.Column("document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("quoted_excerpt", sa.Text(), nullable=False),
        sa.Column("source_chunk_checksum", sa.String(), nullable=False),
        sa.Column("retrieval_score", sa.Float(), nullable=False),
        sa.Column("classification", sa.String(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("stable_order", sa.Integer(), nullable=False),
    )
    op.create_index("ix_citations_packet_order", "citations", ["packet_id", "stable_order"])

    op.create_table(
        "claim_evidence_links",
        sa.Column("link_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "packet_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("human_review_packets.packet_id"),
            nullable=False,
        ),
        sa.Column(
            "claim_id", sa.Uuid(as_uuid=True), sa.ForeignKey("claims.claim_id"), nullable=False
        ),
        sa.Column(
            "citation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("citations.citation_id"),
            nullable=False,
        ),
        sa.Column("relationship", sa.String(), nullable=False),
        sa.Column("link_version", sa.String(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("stable_order", sa.Integer(), nullable=False),
    )
    op.create_index(
        "ix_claim_evidence_links_packet_order",
        "claim_evidence_links",
        ["packet_id", "stable_order"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Reverse FK-safe order: drop dependents before what they reference.
    op.drop_index("ix_claim_evidence_links_packet_order", table_name="claim_evidence_links")
    op.drop_table("claim_evidence_links")

    op.drop_index("ix_citations_packet_order", table_name="citations")
    op.drop_table("citations")

    op.drop_index("ix_claims_packet_order", table_name="claims")
    op.drop_table("claims")

    op.drop_table("human_review_packets")
