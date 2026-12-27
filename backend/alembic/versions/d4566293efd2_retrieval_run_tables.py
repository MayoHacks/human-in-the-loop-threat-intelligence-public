"""retrieval run tables

Creates the four Task 5A-2B retrieval-run and evidence-bundle tables
(ADR-0013): ``retrieval_configs``, ``retrieval_runs``, ``retrieval_results``,
``evidence_bundles``. Matches ``app.db.retrieval_run_models`` exactly
(columns, types, nullability, foreign keys, indexes, unique constraints, and
the checksum-length check constraint) -- see that module's docstring for the
full column-shape rationale, including which columns deliberately have no
foreign key (``retrieval_runs.dataset_snapshot_id``/``scenario_id``,
``retrieval_results.evidence_document_id``,
``evidence_bundles.retrieval_configuration_id``/``dataset_snapshot_id``/
``scenario_id``) versus which columns deliberately do
(``retrieval_runs.retrieval_configuration_id``,
``retrieval_results.retrieval_run_id``/``evidence_chunk_id``,
``evidence_bundles.retrieval_run_id``).

Tables are created in dependency order: ``retrieval_configs`` ->
``retrieval_runs`` -> ``retrieval_results`` -> ``evidence_bundles``.
``retrieval_results.evidence_chunk_id`` references Task 5A-2A's
already-migrated ``evidence_chunks`` table (migration ``8e14824a3461``).

Revision ID: d4566293efd2
Revises: 8e14824a3461
Create Date: 2026-07-29 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4566293efd2"
down_revision: str | Sequence[str] | None = "8e14824a3461"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "retrieval_configs",
        sa.Column("retrieval_configuration_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("schema_version", sa.String(), nullable=False),
        sa.Column("retriever_name", sa.String(), nullable=False),
        sa.Column("retriever_version", sa.String(), nullable=False),
        sa.Column("query_construction_version", sa.String(), nullable=False),
        sa.Column("top_k", sa.Integer(), nullable=False),
        sa.Column("filter_specification", JSONB(), nullable=False),
        sa.Column("tie_break_strategy", sa.String(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
    )

    op.create_table(
        "retrieval_runs",
        sa.Column("retrieval_run_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "retrieval_configuration_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("retrieval_configs.retrieval_configuration_id"),
            nullable=False,
        ),
        # Deliberately NO FK -- dataset snapshots are never independently
        # persisted as their own DB rows anywhere in this system; see
        # app.db.retrieval_run_models's module docstring.
        sa.Column("dataset_snapshot_id", sa.Uuid(as_uuid=True), nullable=False),
        # Deliberately NO FK -- scenarios are never independently persisted
        # as their own DB rows anywhere in this system; see
        # app.db.retrieval_run_models's module docstring.
        sa.Column("scenario_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("schema_version", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("query_manifest", JSONB(), nullable=False),
        sa.Column("warnings", JSONB(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
    )

    op.create_table(
        "retrieval_results",
        sa.Column("retrieval_result_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "retrieval_run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("retrieval_runs.retrieval_run_id"),
            nullable=False,
        ),
        sa.Column(
            "evidence_chunk_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("evidence_chunks.evidence_chunk_id"),
            nullable=False,
        ),
        # Deliberately NO FK -- denormalized for convenience; the real
        # referential check is via evidence_chunk_id; see
        # app.db.retrieval_run_models's module docstring.
        sa.Column("evidence_document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("classification", sa.String(), nullable=False),
        sa.UniqueConstraint(
            "retrieval_run_id", "rank", name="uq_retrieval_results_run_rank"
        ),
    )
    op.create_index(
        "ix_retrieval_results_run_rank",
        "retrieval_results",
        ["retrieval_run_id", "rank"],
    )

    op.create_table(
        "evidence_bundles",
        sa.Column("bundle_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "retrieval_run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("retrieval_runs.retrieval_run_id"),
            nullable=False,
        ),
        # Deliberately NO FK -- denormalized, already reachable via
        # retrieval_run_id -> retrieval_runs.retrieval_configuration_id; see
        # app.db.retrieval_run_models's module docstring.
        sa.Column("retrieval_configuration_id", sa.Uuid(as_uuid=True), nullable=False),
        # Deliberately NO FK -- see app.db.retrieval_run_models's module
        # docstring.
        sa.Column("dataset_snapshot_id", sa.Uuid(as_uuid=True), nullable=False),
        # Deliberately NO FK -- see app.db.retrieval_run_models's module
        # docstring.
        sa.Column("scenario_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("schema_version", sa.String(), nullable=False),
        sa.Column("warnings", JSONB(), nullable=False),
        sa.Column("missing_evidence_indicators", sa.Boolean(), nullable=False),
        sa.Column("checksum", sa.String(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("disclosure", sa.Text(), nullable=False),
        sa.UniqueConstraint("retrieval_run_id", name="uq_evidence_bundles_run_id"),
        sa.CheckConstraint(
            "length(checksum) = 64", name="ck_evidence_bundles_checksum_length"
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Reverse FK-safe order: drop dependents before what they reference.
    op.drop_table("evidence_bundles")

    op.drop_index("ix_retrieval_results_run_rank", table_name="retrieval_results")
    op.drop_table("retrieval_results")

    op.drop_table("retrieval_runs")

    op.drop_table("retrieval_configs")
