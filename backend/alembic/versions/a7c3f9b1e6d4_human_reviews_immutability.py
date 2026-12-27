"""human reviews immutability

Enforces append-only semantics on ``human_reviews`` at the database layer
(Task 9B, Phase 9 audit hardening), mirroring ``audit_immutability``
(``f67b4e782d5f``), ``model_lifecycle_immutability`` (``d692b4727a28``), and
the ``generation_attempts``/``verification_results`` trigger pair installed
by ``e5a9c2d7f104`` exactly: a single PL/pgSQL function raises whenever
invoked; two triggers call it -- a row-level ``BEFORE UPDATE OR DELETE``
trigger (per-row DML) and a statement-level ``BEFORE TRUNCATE`` trigger
(``FOR EACH ROW`` is invalid for ``TRUNCATE``, which has no per-row
concept). ``human_reviews`` has no downstream foreign-key children, so its
``TRUNCATE`` case does not need ``CASCADE`` (unlike the tables protected
elsewhere in the codebase's FK graph by ``e5a9c2d7f104``'s CASCADE variant).
A restricted DB role is deliberately not introduced here, matching every
prior append-only migration; this is DB-level enforcement only.

Threat model: this trigger pair rejects ``UPDATE``, ``DELETE``, and
``TRUNCATE`` against ``human_reviews`` unconditionally while the mechanism
remains installed, with ``INSERT`` completely unaffected. It is
database-enforced append-only protection, not cryptographic immutability or
non-repudiation, and it does not protect against an operator who first
drops or disables these triggers (e.g. via a subsequent migration or direct
DDL), nor against OS- or filesystem-level compromise of the underlying
storage. It inherits the same structural property already established for
the four other append-only-protected tables (ADR-0010) -- this migration
does not itself newly verify or re-prove that property beyond what its own
tests (``tests/db/test_human_reviews_immutability.py``) exercise.

Revision ID: a7c3f9b1e6d4
Revises: f2a7c9e3b8d1
Create Date: 2026-08-25 00:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c3f9b1e6d4"
down_revision: str | Sequence[str] | None = "f2a7c9e3b8d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FUNCTION_NAME = "reject_human_review_mutation"
_ROW_TRIGGER_NAME = "human_reviews_reject_update_delete"
_TRUNCATE_TRIGGER_NAME = "human_reviews_reject_truncate"


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        f"""
        CREATE FUNCTION {_FUNCTION_NAME}() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'human_reviews is append-only: % is not permitted', TG_OP;
        END;
        $$;
        """
    )

    op.execute(
        f"""
        CREATE TRIGGER {_ROW_TRIGGER_NAME}
        BEFORE UPDATE OR DELETE ON human_reviews
        FOR EACH ROW
        EXECUTE FUNCTION {_FUNCTION_NAME}();
        """
    )

    op.execute(
        f"""
        CREATE TRIGGER {_TRUNCATE_TRIGGER_NAME}
        BEFORE TRUNCATE ON human_reviews
        FOR EACH STATEMENT
        EXECUTE FUNCTION {_FUNCTION_NAME}();
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Triggers must be dropped before the function they reference.
    op.execute(f"DROP TRIGGER {_TRUNCATE_TRIGGER_NAME} ON human_reviews;")
    op.execute(f"DROP TRIGGER {_ROW_TRIGGER_NAME} ON human_reviews;")
    op.execute(f"DROP FUNCTION {_FUNCTION_NAME}();")
