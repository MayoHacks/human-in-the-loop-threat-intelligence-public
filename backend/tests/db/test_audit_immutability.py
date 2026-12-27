"""Database-level audit append-only enforcement (Phase 3B; ADR-0010).

Exercises the ``BEFORE UPDATE OR DELETE`` / ``BEFORE TRUNCATE`` triggers
installed by the ``audit_immutability`` Alembic migration directly against
a migrated database, using raw Core statements against
``app.db.models.audit_events`` -- something the in-memory adapter cannot
exercise at all, since it has no database-level enforcement to bypass.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError

from app.db.models import audit_events
from tests.db.conftest import MigratedDatabase

_OCCURRED_AT = datetime(2026, 1, 1, tzinfo=UTC)


def _audit_row(event_id: object) -> dict[str, object]:
    return {
        "event_id": event_id,
        "action": "created",
        "occurred_at": _OCCURRED_AT,
        "actor": "test-fixture",
        "actor_type": "system",
        "subject_type": "Assessment",
        "subject_id": uuid4(),
        "details": {},
        "is_synthetic": True,
    }


async def test_insert_succeeds_and_update_delete_truncate_are_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    event_id = uuid4()

    async with migrated_database.engine.connect() as conn:
        # (a) INSERT succeeds.
        await conn.execute(insert(audit_events).values(**_audit_row(event_id)))
        await conn.commit()

        # (b) UPDATE is rejected by the row-level trigger, and the row is
        # unchanged afterward. A failed statement leaves the enclosing
        # transaction unusable until rolled back, so every expected-failure
        # step below rolls back immediately and lets the next statement
        # open a fresh transaction via SQLAlchemy's autobegin.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(
                update(audit_events)
                .where(audit_events.c.event_id == event_id)
                .values(actor="someone-else")
            )
        await conn.rollback()

        row = (
            await conn.execute(select(audit_events).where(audit_events.c.event_id == event_id))
        ).mappings().one()
        assert row["actor"] == "test-fixture"

        # (c) DELETE is rejected by the same row-level trigger, and the row
        # still exists afterward.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(delete(audit_events).where(audit_events.c.event_id == event_id))
        await conn.rollback()

        count = (
            await conn.execute(
                select(func.count())
                .select_from(audit_events)
                .where(audit_events.c.event_id == event_id)
            )
        ).scalar_one()
        assert count == 1

        # (d) TRUNCATE is rejected by the statement-level trigger, and the
        # row count is unchanged.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(text("TRUNCATE audit_events"))
        await conn.rollback()

        total = (await conn.execute(select(func.count()).select_from(audit_events))).scalar_one()
        assert total == 1

        # (e) A blocked mutation, once rolled back, does not poison the
        # connection for further normal use: a subsequent INSERT succeeds.
        other_event_id = uuid4()
        await conn.execute(insert(audit_events).values(**_audit_row(other_event_id)))
        await conn.commit()

        final_total = (
            await conn.execute(select(func.count()).select_from(audit_events))
        ).scalar_one()
        assert final_total == 2
