"""evaluation dataset and benchmark tables

Creates the four Phase 4A evaluation-record tables (ADR-0011):
``dataset_manifests``, ``benchmark_runs``, ``metric_results``, and
``predictions``. Matches ``app.db.models.evaluation_models`` exactly
(columns, types, nullability, foreign keys, and the two indexes) -- see
that module's docstring for the full column-shape rationale, including
the genuine new precedent here: ``benchmark_runs.dataset_manifest_id``,
``metric_results.benchmark_run_id``, and ``predictions.benchmark_run_id``
get real foreign keys, unlike the deliberately FK-less columns documented
in ``app.db.models`` (and unlike ``predictions.scenario_id`` here, which
also deliberately has no foreign key -- scenarios are never independently
persisted as their own DB rows).

Revision ID: 9fbf1973b63c
Revises: f67b4e782d5f
Create Date: 2026-07-24 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9fbf1973b63c"
down_revision: str | Sequence[str] | None = "f67b4e782d5f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "dataset_manifests",
        sa.Column("dataset_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("schema_version", sa.String(), nullable=False),
        sa.Column("generator_name", sa.String(), nullable=False),
        sa.Column("generator_version", sa.String(), nullable=False),
        sa.Column("seed", sa.BigInteger(), nullable=False),
        sa.Column("scenario_count", sa.Integer(), nullable=False),
        sa.Column("scenario_ids", JSONB(), nullable=False),
        sa.Column("feature_set_version", sa.String(), nullable=False),
        sa.Column("label_definition_version", sa.String(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("class_counts", JSONB(), nullable=False),
        sa.Column("split_assignments", JSONB(), nullable=False),
        sa.Column("split_config", JSONB(), nullable=False),
        sa.Column("exclusion_rules", JSONB(), nullable=False),
        sa.Column("checksum", sa.String(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("disclosure", sa.Text(), nullable=False),
    )

    op.create_table(
        "benchmark_runs",
        sa.Column("benchmark_run_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "dataset_manifest_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("dataset_manifests.dataset_id"),
            nullable=False,
        ),
        sa.Column("predictor_name", sa.String(), nullable=False),
        sa.Column("predictor_version", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("config", JSONB(), nullable=False),
        sa.Column("environment", JSONB(), nullable=False),
        sa.Column("warnings", JSONB(), nullable=False),
        sa.Column("disclosure", sa.Text(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
    )

    op.create_table(
        "metric_results",
        sa.Column("metric_result_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "benchmark_run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("benchmark_runs.benchmark_run_id"),
            nullable=False,
        ),
        sa.Column("subgroup", sa.String(), nullable=True),  # NULL/"__all__" = aggregate
        sa.Column("metrics", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_metric_results_list_for_run",
        "metric_results",
        ["benchmark_run_id", "subgroup"],
    )

    op.create_table(
        "predictions",
        sa.Column("prediction_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "benchmark_run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("benchmark_runs.benchmark_run_id"),
            nullable=False,
        ),
        # Deliberately NO FK -- scenarios are never independently persisted
        # as their own DB rows anywhere in this system (dataset snapshots
        # are regenerated from a seed, not stored row by row); see module
        # docstring.
        sa.Column("scenario_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("split", sa.String(), nullable=False),
        sa.Column("label", JSONB(), nullable=False),
        sa.Column("predicted", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_predictions_list_for_run",
        "predictions",
        ["benchmark_run_id", "scenario_id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Reverse FK-safe order: drop dependents before what they reference.
    op.drop_index("ix_predictions_list_for_run", table_name="predictions")
    op.drop_table("predictions")

    op.drop_index("ix_metric_results_list_for_run", table_name="metric_results")
    op.drop_table("metric_results")

    op.drop_table("benchmark_runs")

    op.drop_table("dataset_manifests")
