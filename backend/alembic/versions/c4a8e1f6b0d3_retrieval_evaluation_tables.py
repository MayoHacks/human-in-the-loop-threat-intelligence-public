"""retrieval evaluation tables

Creates the two Task 5A-5 retrieval-evaluation tables (ADR-0013):
``retrieval_evaluation_results``, ``retrieval_ground_truth_labels``. Matches
``app.db.retrieval_evaluation_models`` exactly (columns, types, nullability,
foreign keys, indexes) -- see that module's docstring for the full
column-shape rationale, including Decision 5's checksum-free design.

``retrieval_ground_truth_labels.evidence_chunk_id`` references the Task
5A-2A ``evidence_chunks`` table (``8e14824a3461``).
``retrieval_evaluation_results.run_id``/``scenario_id`` and
``retrieval_ground_truth_labels.scenario_id`` deliberately carry no foreign
key -- see the model module's docstring.

Revision ID: c4a8e1f6b0d3
Revises: b3f7c9d1e2a4
Create Date: 2026-08-06 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4a8e1f6b0d3"
down_revision: str | Sequence[str] | None = "b3f7c9d1e2a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "retrieval_evaluation_results",
        sa.Column("result_id", sa.Uuid(as_uuid=True), primary_key=True),
        # Deliberately NO FK -- see app.db.retrieval_evaluation_models's
        # module docstring.
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=False),
        # Deliberately NO FK -- see module docstring.
        sa.Column("scenario_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("metric_name", sa.String(), nullable=False),
        sa.Column("metric_value", sa.Float(), nullable=True),
        sa.Column("undefined_reason", sa.Text(), nullable=True),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("disclosure", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "run_id",
            "scenario_id",
            "metric_name",
            name="uq_retrieval_evaluation_results_run_scenario_metric",
        ),
    )
    op.create_index(
        "ix_retrieval_evaluation_results_run_scenario",
        "retrieval_evaluation_results",
        ["run_id", "scenario_id"],
    )

    op.create_table(
        "retrieval_ground_truth_labels",
        sa.Column("label_id", sa.Uuid(as_uuid=True), primary_key=True),
        # Deliberately NO FK -- see module docstring.
        sa.Column("scenario_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "evidence_chunk_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("evidence_chunks.evidence_chunk_id"),
            nullable=False,
        ),
        sa.Column("relevance_label", sa.String(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
    )
    op.create_index(
        "ix_retrieval_ground_truth_labels_scenario",
        "retrieval_ground_truth_labels",
        ["scenario_id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Reverse FK-safe order: drop dependents before what they reference.
    op.drop_index(
        "ix_retrieval_ground_truth_labels_scenario", table_name="retrieval_ground_truth_labels"
    )
    op.drop_table("retrieval_ground_truth_labels")

    op.drop_index(
        "ix_retrieval_evaluation_results_run_scenario", table_name="retrieval_evaluation_results"
    )
    op.drop_table("retrieval_evaluation_results")
