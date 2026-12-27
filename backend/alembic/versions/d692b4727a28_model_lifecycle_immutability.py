"""model lifecycle immutability

Enforces append-only semantics on ``model_lifecycle_events`` at the
database layer (ADR-0012), mirroring the ``audit_immutability`` migration
(``f67b4e782d5f``) exactly: a single PL/pgSQL function raises whenever
invoked; two triggers call it -- a row-level ``BEFORE UPDATE OR DELETE``
trigger and a statement-level ``BEFORE TRUNCATE`` trigger (``FOR EACH ROW``
is invalid for ``TRUNCATE``). A restricted DB role is deliberately not
introduced here, matching the audit-immutability precedent; this is
DB-level enforcement only.

Revision ID: d692b4727a28
Revises: efc8366b9b4b
Create Date: 2026-07-25 00:05:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d692b4727a28"
down_revision: str | Sequence[str] | None = "efc8366b9b4b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FUNCTION_NAME = "reject_model_lifecycle_event_mutation"
_ROW_TRIGGER_NAME = "model_lifecycle_events_reject_update_delete"
_TRUNCATE_TRIGGER_NAME = "model_lifecycle_events_reject_truncate"


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        f"""
        CREATE FUNCTION {_FUNCTION_NAME}() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'model_lifecycle_events is append-only: % is not permitted', TG_OP;
        END;
        $$;
        """
    )

    op.execute(
        f"""
        CREATE TRIGGER {_ROW_TRIGGER_NAME}
        BEFORE UPDATE OR DELETE ON model_lifecycle_events
        FOR EACH ROW
        EXECUTE FUNCTION {_FUNCTION_NAME}();
        """
    )

    op.execute(
        f"""
        CREATE TRIGGER {_TRUNCATE_TRIGGER_NAME}
        BEFORE TRUNCATE ON model_lifecycle_events
        FOR EACH STATEMENT
        EXECUTE FUNCTION {_FUNCTION_NAME}();
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Triggers must be dropped before the function they reference.
    op.execute(f"DROP TRIGGER {_TRUNCATE_TRIGGER_NAME} ON model_lifecycle_events;")
    op.execute(f"DROP TRIGGER {_ROW_TRIGGER_NAME} ON model_lifecycle_events;")
    op.execute(f"DROP FUNCTION {_FUNCTION_NAME}();")
