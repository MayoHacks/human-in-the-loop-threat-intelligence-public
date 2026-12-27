"""training and model governance tables

Creates the six Phase 4B training/model-governance tables (ADR-0012):
``training_runs``, ``hyperparameter_trials``, ``calibration_results``,
``model_manifests``, ``model_artifacts``, and ``model_lifecycle_events``.
Matches ``app.db.training_models`` exactly (columns, types, nullability,
foreign keys, check constraints, unique constraints, and indexes) -- see
that module's docstring for the full column-shape rationale, including why
``model_manifests.artifact_id`` deliberately has no foreign key and why the
``current_status``/``new_state``/``previous_state`` check constraints pin
the exact ``ModelLifecycleState`` value set at the database layer (no
production/deployment status can ever be inserted).

The append-only immutability trigger on ``model_lifecycle_events`` is a
separate migration (``d692b4727a28``), mirroring how the ``audit_events``
triggers (``f67b4e782d5f``) were added in their own migration after
``audit_events`` itself already existed.

Revision ID: efc8366b9b4b
Revises: 9fbf1973b63c
Create Date: 2026-07-25 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "efc8366b9b4b"
down_revision: str | Sequence[str] | None = "9fbf1973b63c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LIFECYCLE_STATES = (
    "trained",
    "evaluated",
    "candidate",
    "approved_for_synthetic_evaluation",
    "rejected",
    "retired",
)
_LIFECYCLE_STATES_SQL_LIST = ", ".join(f"'{state}'" for state in _LIFECYCLE_STATES)
_APPROVED_STATUS_VALUE = "approved_for_synthetic_evaluation"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "training_runs",
        sa.Column("training_run_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "dataset_manifest_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("dataset_manifests.dataset_id"),
            nullable=False,
        ),
        sa.Column("feature_set_version", sa.String(), nullable=False),
        sa.Column("label_definition_version", sa.String(), nullable=False),
        sa.Column("algorithm_id", sa.String(), nullable=False),
        sa.Column("algorithm_version", sa.String(), nullable=False),
        sa.Column("training_config_version", sa.String(), nullable=False),
        sa.Column("training_config", JSONB(), nullable=False),
        sa.Column("seed", sa.BigInteger(), nullable=False),
        sa.Column("validation_subsplit_counts", JSONB(), nullable=False),
        sa.Column("preprocessing_spec", JSONB(), nullable=False),
        sa.Column("selected_hyperparameters", JSONB(), nullable=False),
        sa.Column("coef", JSONB(), nullable=False),
        sa.Column("intercept", sa.Float(), nullable=False),
        sa.Column("warnings", JSONB(), nullable=False),
        sa.Column("environment", JSONB(), nullable=False),
        sa.Column("disclosure", sa.Text(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_training_runs_list", "training_runs", ["created_at", "training_run_id"]
    )

    op.create_table(
        "hyperparameter_trials",
        sa.Column("trial_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "training_run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("training_runs.training_run_id"),
            nullable=False,
        ),
        sa.Column("candidate_index", sa.Integer(), nullable=False),
        sa.Column("hyperparameters", JSONB(), nullable=False),
        sa.Column("pr_auc", sa.Float(), nullable=False),
        sa.Column("pr_auc_undefined_reason", sa.Text(), nullable=True),
        sa.Column("is_selected", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.CheckConstraint(
            "pr_auc >= 0.0 AND pr_auc <= 1.0", name="ck_hyperparameter_trials_pr_auc_range"
        ),
        sa.CheckConstraint(
            "candidate_index >= 0", name="ck_hyperparameter_trials_candidate_index_non_negative"
        ),
        sa.UniqueConstraint(
            "training_run_id", "candidate_index", name="uq_hyperparameter_trials_run_candidate"
        ),
    )
    op.create_index(
        "ix_hyperparameter_trials_list_for_run",
        "hyperparameter_trials",
        ["training_run_id", "candidate_index"],
    )

    op.create_table(
        "model_manifests",
        sa.Column("model_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "training_run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("training_runs.training_run_id"),
            nullable=False,
        ),
        sa.Column(
            "dataset_manifest_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("dataset_manifests.dataset_id"),
            nullable=False,
        ),
        sa.Column("dataset_checksum", sa.String(), nullable=False),
        sa.Column("feature_set_version", sa.String(), nullable=False),
        sa.Column("label_definition_version", sa.String(), nullable=False),
        sa.Column("algorithm_id", sa.String(), nullable=False),
        sa.Column("algorithm_version", sa.String(), nullable=False),
        sa.Column("decision_policy_version", sa.String(), nullable=False),
        sa.Column("hyperparameters", JSONB(), nullable=False),
        sa.Column("calibration_method", sa.String(), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("threshold_objective", sa.String(), nullable=False),
        sa.Column("threshold_candidate_sweep", JSONB(), nullable=False),
        sa.Column("abstention_config", JSONB(), nullable=False),
        # Deliberately NO FK -- pre-generated and inserted before the
        # corresponding model_artifacts row exists; see app.db.training_models.
        sa.Column("artifact_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("artifact_format", sa.String(), nullable=False),
        sa.Column("artifact_checksum", sa.String(), nullable=False),
        sa.Column(
            "evaluation_linkage",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("benchmark_runs.benchmark_run_id"),
            nullable=True,
        ),
        sa.Column("model_card", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("disclosure", sa.Text(), nullable=False),
        sa.Column("current_status", sa.String(), nullable=False),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.CheckConstraint(
            f"current_status IN ({_LIFECYCLE_STATES_SQL_LIST})",
            name="ck_model_manifests_current_status_known_value",
        ),
        sa.CheckConstraint(
            "state_version >= 0", name="ck_model_manifests_state_version_non_negative"
        ),
        sa.CheckConstraint(
            "threshold >= 0.0 AND threshold <= 1.0", name="ck_model_manifests_threshold_range"
        ),
    )
    op.create_index("ix_model_manifests_list", "model_manifests", ["created_at", "model_id"])
    # Single-approved-model invariant (ADR-0012): a partial unique index so
    # at most one model may hold APPROVED_FOR_SYNTHETIC_EVALUATION per
    # (feature_set_version, label_definition_version) contract, enforced by
    # Postgres itself on every UPDATE, not just at row creation. See
    # app.db.training_models's module docstring for the full rationale.
    op.create_index(
        "uq_model_manifests_one_approved_per_contract",
        "model_manifests",
        ["feature_set_version", "label_definition_version"],
        unique=True,
        postgresql_where=sa.text(f"current_status = '{_APPROVED_STATUS_VALUE}'"),
    )

    op.create_table(
        "model_artifacts",
        sa.Column("artifact_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "model_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("model_manifests.model_id"),
            nullable=False,
        ),
        sa.Column("format", sa.String(), nullable=False),
        sa.Column("relative_path", sa.Text(), nullable=False),
        sa.Column("checksum", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.CheckConstraint("length(checksum) > 0", name="ck_model_artifacts_checksum_non_empty"),
        sa.CheckConstraint("size_bytes >= 0", name="ck_model_artifacts_size_bytes_non_negative"),
        sa.UniqueConstraint("model_id", name="uq_model_artifacts_model_id"),
    )

    op.create_table(
        "calibration_results",
        sa.Column("calibration_result_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "model_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("model_manifests.model_id"),
            nullable=False,
        ),
        sa.Column("method", sa.String(), nullable=False),
        sa.Column("subsplit", sa.String(), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("positive_count", sa.Integer(), nullable=False),
        sa.Column("negative_count", sa.Integer(), nullable=False),
        sa.Column("scenario_count", sa.Integer(), nullable=False),
        sa.Column("gate_passed", sa.Boolean(), nullable=False),
        sa.Column("brier_before", sa.Float(), nullable=True),
        sa.Column("brier_after", sa.Float(), nullable=True),
        sa.Column("ece_before", sa.Float(), nullable=True),
        sa.Column("ece_after", sa.Float(), nullable=True),
        sa.Column("calibration_bins_before", JSONB(), nullable=False),
        sa.Column("calibration_bins_after", JSONB(), nullable=True),
        sa.Column("warnings", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.UniqueConstraint("model_id", name="uq_calibration_results_model_id"),
    )

    op.create_table(
        "model_lifecycle_events",
        sa.Column("event_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "model_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("model_manifests.model_id"),
            nullable=False,
        ),
        sa.Column("previous_state", sa.String(), nullable=True),
        sa.Column("new_state", sa.String(), nullable=False),
        sa.Column("occurred_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("actor_type", sa.String(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.Column("lifecycle_schema_version", sa.String(), nullable=False),
        sa.CheckConstraint(
            f"previous_state IS NULL OR previous_state IN ({_LIFECYCLE_STATES_SQL_LIST})",
            name="ck_model_lifecycle_events_previous_state_known_value",
        ),
        sa.CheckConstraint(
            f"new_state IN ({_LIFECYCLE_STATES_SQL_LIST})",
            name="ck_model_lifecycle_events_new_state_known_value",
        ),
        sa.CheckConstraint(
            "state_version >= 0", name="ck_model_lifecycle_events_state_version_non_negative"
        ),
        sa.UniqueConstraint(
            "model_id", "state_version", name="uq_model_lifecycle_events_model_state_version"
        ),
    )
    op.create_index(
        "ix_model_lifecycle_events_for_model",
        "model_lifecycle_events",
        ["model_id", "state_version"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Reverse FK-safe order: drop dependents before what they reference.
    op.drop_index("ix_model_lifecycle_events_for_model", table_name="model_lifecycle_events")
    op.drop_table("model_lifecycle_events")

    op.drop_table("calibration_results")

    op.drop_table("model_artifacts")

    op.drop_index(
        "uq_model_manifests_one_approved_per_contract", table_name="model_manifests"
    )
    op.drop_index("ix_model_manifests_list", table_name="model_manifests")
    op.drop_table("model_manifests")

    op.drop_index("ix_hyperparameter_trials_list_for_run", table_name="hyperparameter_trials")
    op.drop_table("hyperparameter_trials")

    op.drop_index("ix_training_runs_list", table_name="training_runs")
    op.drop_table("training_runs")
