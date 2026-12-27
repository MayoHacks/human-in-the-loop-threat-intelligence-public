"""audit immutability

Enforces append-only semantics on ``audit_events`` at the database layer
(resolves the ADR-0004 deferral / the pending item in
``docs/open-questions.md``; recorded separately in ADR-0010). A single
PL/pgSQL function raises whenever invoked; two triggers call it -- a
row-level ``BEFORE UPDATE OR DELETE`` trigger (per-row DML) and a
statement-level ``BEFORE TRUNCATE`` trigger (``FOR EACH ROW`` is invalid for
``TRUNCATE``, which has no per-row concept). A restricted DB role is
deliberately not introduced here; this is DB-level enforcement only.

Revision ID: f67b4e782d5f
Revises: 6f16aee5d923
Create Date: 2026-07-21 23:20:46.282821

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f67b4e782d5f"
down_revision: str | Sequence[str] | None = "6f16aee5d923"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FUNCTION_NAME = "reject_audit_event_mutation"
_ROW_TRIGGER_NAME = "audit_events_reject_update_delete"
_TRUNCATE_TRIGGER_NAME = "audit_events_reject_truncate"


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        f"""
        CREATE FUNCTION {_FUNCTION_NAME}() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only: % is not permitted', TG_OP;
        END;
        $$;
        """
    )

    op.execute(
        f"""
        CREATE TRIGGER {_ROW_TRIGGER_NAME}
        BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW
        EXECUTE FUNCTION {_FUNCTION_NAME}();
        """
    )

    op.execute(
        f"""
        CREATE TRIGGER {_TRUNCATE_TRIGGER_NAME}
        BEFORE TRUNCATE ON audit_events
        FOR EACH STATEMENT
        EXECUTE FUNCTION {_FUNCTION_NAME}();
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Triggers must be dropped before the function they reference.
    op.execute(f"DROP TRIGGER {_TRUNCATE_TRIGGER_NAME} ON audit_events;")
    op.execute(f"DROP TRIGGER {_ROW_TRIGGER_NAME} ON audit_events;")
    op.execute(f"DROP FUNCTION {_FUNCTION_NAME}();")
