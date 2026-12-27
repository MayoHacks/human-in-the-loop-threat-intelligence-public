"""Database-level model-lifecycle append-only enforcement (ADR-0012).

Exercises the ``BEFORE UPDATE OR DELETE`` / ``BEFORE TRUNCATE`` triggers
installed by the ``model_lifecycle_immutability`` Alembic migration
directly against a migrated database, using raw Core statements against
``app.db.training_models.model_lifecycle_events`` -- mirrors
``test_audit_immutability.py``'s exact pattern, applied to this table
instead of ``audit_events``.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError

from app.db.training_models import model_lifecycle_events
from tests.db.conftest import MigratedDatabase, seed_model_manifest_chain

_OCCURRED_AT = datetime(2026, 1, 1, tzinfo=UTC)


def _event_row(event_id: UUID, model_id: UUID) -> dict[str, object]:
    return {
        "event_id": event_id,
        "model_id": model_id,
        "previous_state": None,
        "new_state": "trained",
        "occurred_at": _OCCURRED_AT,
        "actor": "test-fixture",
        "actor_type": "service",
        "rationale": "initial training run",
        "state_version": 0,
        "lifecycle_schema_version": "lifecycle-v1",
    }


async def test_insert_succeeds_and_update_delete_truncate_are_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    event_id = uuid4()

    async with migrated_database.engine.connect() as conn:
        model_id = await seed_model_manifest_chain(conn)
        await conn.commit()

        # (a) INSERT succeeds.
        await conn.execute(insert(model_lifecycle_events).values(**_event_row(event_id, model_id)))
        await conn.commit()

        # (b) UPDATE is rejected by the row-level trigger, and the row is
        # unchanged afterward.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(
                update(model_lifecycle_events)
                .where(model_lifecycle_events.c.event_id == event_id)
                .values(actor="someone-else")
            )
        await conn.rollback()

        row = (
            await conn.execute(
                select(model_lifecycle_events).where(model_lifecycle_events.c.event_id == event_id)
            )
        ).mappings().one()
        assert row["actor"] == "test-fixture"

        # (c) DELETE is rejected by the same row-level trigger, and the row
        # still exists afterward.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(
                delete(model_lifecycle_events).where(model_lifecycle_events.c.event_id == event_id)
            )
        await conn.rollback()

        count = (
            await conn.execute(
                select(func.count())
                .select_from(model_lifecycle_events)
                .where(model_lifecycle_events.c.event_id == event_id)
            )
        ).scalar_one()
        assert count == 1

        # (d) TRUNCATE is rejected by the statement-level trigger, and the
        # row count is unchanged.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(text("TRUNCATE model_lifecycle_events"))
        await conn.rollback()

        total = (
            await conn.execute(select(func.count()).select_from(model_lifecycle_events))
        ).scalar_one()
        assert total == 1

        # (e) A blocked mutation, once rolled back, does not poison the
        # connection for further normal use: a subsequent INSERT succeeds.
        other_event_id = uuid4()
        other_model_id = await seed_model_manifest_chain(conn)
        await conn.commit()
        await conn.execute(
            insert(model_lifecycle_events).values(**_event_row(other_event_id, other_model_id))
        )
        await conn.commit()

        final_total = (
            await conn.execute(select(func.count()).select_from(model_lifecycle_events))
        ).scalar_one()
        assert final_total == 2
