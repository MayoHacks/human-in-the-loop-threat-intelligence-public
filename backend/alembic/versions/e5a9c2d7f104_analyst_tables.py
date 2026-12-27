"""analyst tables

Creates the five Phase 6 Task 6D tables (ADR-0014 D11): ``generation_attempts``,
``analyst_outputs``, ``analyst_narrative_segments``, ``verification_results``,
``verification_checks``. Matches ``app.db.analyst_models`` exactly (columns,
types, nullability, foreign keys, indexes, unique constraints, and check
constraints) -- see that module's docstring for the full column-shape
rationale, including every deliberate foreign-key omission
(``generation_attempts.analyst_output_id``/``.verification_id``,
``analyst_outputs.human_review_packet_id``) and every Task-6D-added unique
constraint (``analyst_outputs.attempt_id``,
``verification_results.analyst_output_id``,
``verification_checks(verification_id, check_id)``).

Tables are created in FK-safe dependency order: ``generation_attempts`` ->
``analyst_outputs`` -> ``analyst_narrative_segments`` -> ``verification_results``
-> ``verification_checks``. ``generation_attempts.human_review_packet_id``
references the already-migrated ``human_review_packets`` table (Task 5A-4B
migration ``b3f7c9d1e2a4``) -- the one and only Phase 6 foreign key into a
Phase 5A table (ADR-0014 D11, resolves architecture-reviewer finding AR-1).

Additionally installs the database-level append-only immutability trigger
pair (resolves test-auditor finding F-3) on ``generation_attempts`` and
``verification_results`` only, mirroring
``d692b4727a28_model_lifecycle_immutability.py``'s mechanism exactly: one
PL/pgSQL function per table that unconditionally raises, a
``BEFORE UPDATE OR DELETE FOR EACH ROW`` trigger, and a
``BEFORE TRUNCATE FOR EACH STATEMENT`` trigger. ``analyst_outputs``/
``analyst_narrative_segments``/``verification_checks`` deliberately do NOT
carry this trigger (ADR-0014 D11 does not require it for these three).

Revision ID: e5a9c2d7f104
Revises: c4a8e1f6b0d3
Create Date: 2026-08-10 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5a9c2d7f104"
down_revision: str | Sequence[str] | None = "c4a8e1f6b0d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_GENERATION_ATTEMPTS_FUNCTION_NAME = "reject_generation_attempt_mutation"
_GENERATION_ATTEMPTS_ROW_TRIGGER_NAME = "generation_attempts_reject_update_delete"
_GENERATION_ATTEMPTS_TRUNCATE_TRIGGER_NAME = "generation_attempts_reject_truncate"

_VERIFICATION_RESULTS_FUNCTION_NAME = "reject_verification_result_mutation"
_VERIFICATION_RESULTS_ROW_TRIGGER_NAME = "verification_results_reject_update_delete"
_VERIFICATION_RESULTS_TRUNCATE_TRIGGER_NAME = "verification_results_reject_truncate"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "generation_attempts",
        sa.Column("attempt_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "human_review_packet_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("human_review_packets.packet_id"),
            nullable=False,
        ),
        sa.Column("provider_id", sa.String(), nullable=False),
        sa.Column("provider_adapter_version", sa.String(), nullable=False),
        sa.Column("provider_model_id", sa.String(), nullable=True),
        sa.Column("prompt_id", sa.String(), nullable=True),
        sa.Column("prompt_version", sa.String(), nullable=True),
        sa.Column("context_builder_version", sa.String(), nullable=False),
        sa.Column("input_context_hash", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("failure_category", sa.String(), nullable=True),
        sa.Column("failure_detail", sa.String(500), nullable=True),
        sa.Column("provider_request_id", sa.String(), nullable=True),
        sa.Column("token_usage_prompt", sa.Integer(), nullable=True),
        sa.Column("token_usage_completion", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        # Deliberately NO FK on either -- see app.db.analyst_models's module
        # docstring.
        sa.Column("analyst_output_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("verification_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("disclosure", sa.Text(), nullable=False),
        sa.Column("checksum", sa.String(), nullable=False),
        sa.CheckConstraint(
            "length(checksum) = 64", name="ck_generation_attempts_checksum_length"
        ),
    )
    op.create_index(
        "ix_generation_attempts_packet_created",
        "generation_attempts",
        ["human_review_packet_id", "created_at"],
    )

    op.create_table(
        "analyst_outputs",
        sa.Column("output_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("schema_version", sa.String(), nullable=False),
        # Deliberately NO FK -- denormalized copy; see app.db.analyst_models's
        # module docstring.
        sa.Column("human_review_packet_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "attempt_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("generation_attempts.attempt_id"),
            nullable=False,
        ),
        sa.Column("should_abstain", sa.Boolean(), nullable=False),
        sa.Column("abstention_reason_codes", JSONB(), nullable=False),
        sa.Column("uncertainty_lower", sa.Float(), nullable=True),
        sa.Column("uncertainty_upper", sa.Float(), nullable=True),
        sa.Column("provider_id", sa.String(), nullable=False),
        sa.Column("provider_adapter_version", sa.String(), nullable=False),
        sa.Column("provider_model_id", sa.String(), nullable=False),
        sa.Column("prompt_id", sa.String(), nullable=False),
        sa.Column("prompt_version", sa.String(), nullable=False),
        sa.Column("context_builder_version", sa.String(), nullable=False),
        sa.Column("generator_id", sa.String(), nullable=False),
        sa.Column("generator_version", sa.String(), nullable=False),
        sa.Column("input_context_hash", sa.String(), nullable=False),
        sa.Column("normalized_output_hash", sa.String(), nullable=False),
        sa.Column("finish_reason", sa.String(), nullable=True),
        sa.Column("provider_request_id", sa.String(), nullable=True),
        sa.Column("token_usage_prompt", sa.Integer(), nullable=True),
        sa.Column("token_usage_completion", sa.Integer(), nullable=True),
        sa.Column("token_usage_total", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("diagnostic_excerpt", sa.String(500), nullable=True),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("disclosure", sa.Text(), nullable=False),
        sa.Column("checksum", sa.String(), nullable=False),
        sa.CheckConstraint("length(checksum) = 64", name="ck_analyst_outputs_checksum_length"),
        sa.UniqueConstraint("attempt_id", name="uq_analyst_outputs_attempt_id"),
    )
    op.create_index(
        "ix_analyst_outputs_packet_created",
        "analyst_outputs",
        ["human_review_packet_id", "created_at"],
    )

    op.create_table(
        "analyst_narrative_segments",
        sa.Column("segment_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "output_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("analyst_outputs.output_id"),
            nullable=False,
        ),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("segment_kind", sa.String(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("cited_citation_ids", JSONB(), nullable=False),
    )
    op.create_index(
        "ix_analyst_narrative_segments_output_order",
        "analyst_narrative_segments",
        ["output_id", "sequence_index"],
    )

    op.create_table(
        "verification_results",
        sa.Column("verification_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "analyst_output_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("analyst_outputs.output_id"),
            nullable=False,
        ),
        sa.Column("verifier_id", sa.String(), nullable=False),
        sa.Column("verifier_version", sa.String(), nullable=False),
        sa.Column("overall_status", sa.String(), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("disclosure", sa.Text(), nullable=False),
        sa.Column("checksum", sa.String(), nullable=False),
        sa.CheckConstraint(
            "length(checksum) = 64", name="ck_verification_results_checksum_length"
        ),
        sa.UniqueConstraint(
            "analyst_output_id", name="uq_verification_results_analyst_output_id"
        ),
    )

    op.create_table(
        "verification_checks",
        sa.Column("verification_check_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "verification_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("verification_results.verification_id"),
            nullable=False,
        ),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("check_id", sa.String(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("is_deterministically_checkable", sa.Boolean(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "verification_id", "check_id", name="uq_verification_checks_id_check"
        ),
    )
    op.create_index(
        "ix_verification_checks_verification_order",
        "verification_checks",
        ["verification_id", "sequence_index"],
    )

    # --- F-3: database-level append-only immutability -----------------

    op.execute(
        f"""
        CREATE FUNCTION {_GENERATION_ATTEMPTS_FUNCTION_NAME}() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'generation_attempts is append-only: % is not permitted', TG_OP;
        END;
        $$;
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {_GENERATION_ATTEMPTS_ROW_TRIGGER_NAME}
        BEFORE UPDATE OR DELETE ON generation_attempts
        FOR EACH ROW
        EXECUTE FUNCTION {_GENERATION_ATTEMPTS_FUNCTION_NAME}();
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {_GENERATION_ATTEMPTS_TRUNCATE_TRIGGER_NAME}
        BEFORE TRUNCATE ON generation_attempts
        FOR EACH STATEMENT
        EXECUTE FUNCTION {_GENERATION_ATTEMPTS_FUNCTION_NAME}();
        """
    )

    op.execute(
        f"""
        CREATE FUNCTION {_VERIFICATION_RESULTS_FUNCTION_NAME}() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'verification_results is append-only: % is not permitted', TG_OP;
        END;
        $$;
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {_VERIFICATION_RESULTS_ROW_TRIGGER_NAME}
        BEFORE UPDATE OR DELETE ON verification_results
        FOR EACH ROW
        EXECUTE FUNCTION {_VERIFICATION_RESULTS_FUNCTION_NAME}();
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {_VERIFICATION_RESULTS_TRUNCATE_TRIGGER_NAME}
        BEFORE TRUNCATE ON verification_results
        FOR EACH STATEMENT
        EXECUTE FUNCTION {_VERIFICATION_RESULTS_FUNCTION_NAME}();
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Triggers/functions dropped before the tables they're installed on.
    op.execute(
        f"DROP TRIGGER {_VERIFICATION_RESULTS_TRUNCATE_TRIGGER_NAME} ON verification_results;"
    )
    op.execute(
        f"DROP TRIGGER {_VERIFICATION_RESULTS_ROW_TRIGGER_NAME} ON verification_results;"
    )
    op.execute(f"DROP FUNCTION {_VERIFICATION_RESULTS_FUNCTION_NAME}();")

    op.execute(
        f"DROP TRIGGER {_GENERATION_ATTEMPTS_TRUNCATE_TRIGGER_NAME} ON generation_attempts;"
    )
    op.execute(
        f"DROP TRIGGER {_GENERATION_ATTEMPTS_ROW_TRIGGER_NAME} ON generation_attempts;"
    )
    op.execute(f"DROP FUNCTION {_GENERATION_ATTEMPTS_FUNCTION_NAME}();")

    # Reverse FK-safe order: drop dependents before what they reference.
    op.drop_index(
        "ix_verification_checks_verification_order", table_name="verification_checks"
    )
    op.drop_table("verification_checks")

    op.drop_table("verification_results")

    op.drop_index(
        "ix_analyst_narrative_segments_output_order",
        table_name="analyst_narrative_segments",
    )
    op.drop_table("analyst_narrative_segments")

    op.drop_index("ix_analyst_outputs_packet_created", table_name="analyst_outputs")
    op.drop_table("analyst_outputs")

    op.drop_index(
        "ix_generation_attempts_packet_created", table_name="generation_attempts"
    )
    op.drop_table("generation_attempts")
