"""Database-level analyst append-only enforcement (Phase 6 Task 6D, ADR-0014
D11, resolves test-auditor finding F-3).

Mirrors ``tests/db/test_audit_immutability.py``/
``test_model_lifecycle_immutability.py`` exactly, applied to
``generation_attempts`` and ``verification_results`` -- the two tables the
``e5a9c2d7f104`` migration installs the ``BEFORE UPDATE OR DELETE``/
``BEFORE TRUNCATE`` trigger pair on. Also includes a trigger-negative
control case (``analyst_narrative_segments``, ``analyst_outputs``,
``verification_checks``): an ordinary INSERT succeeds, and a genuine UPDATE
also succeeds, proving the trigger is narrowly scoped to exactly
``generation_attempts``/``verification_results``, not "everything Phase 6
is immutable."

**One genuine difference from the ``audit_events``/``model_lifecycle_events``
precedent, discovered while writing this test, not a defect:** unlike those
two leaf log tables, ``generation_attempts``/``verification_results`` are
each referenced by a real downstream foreign key
(``analyst_outputs.attempt_id``, ``verification_checks.verification_id``).
A plain ``TRUNCATE generation_attempts``/``TRUNCATE verification_results``
is therefore rejected by PostgreSQL's own referential-integrity guard
(``cannot truncate a table referenced in a foreign key constraint``)
*before* the ``BEFORE TRUNCATE`` trigger installed by this migration ever
runs at all -- a different, but equally correct, rejection reason. Reaching
this migration's own trigger for the TRUNCATE case therefore requires
``TRUNCATE ... CASCADE`` (which lets PostgreSQL proceed with the statement,
at which point the trigger still fires and rejects it, aborting the whole
statement including the would-be cascade into the child table) -- this is
still a genuine, correct proof that the trigger itself rejects TRUNCATE; it
is simply reached via a different SQL statement shape than the row-level
UPDATE/DELETE cases (which are single-table operations, unaffected by this
FK-cascade nuance).
"""


import pytest
from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError

from app.db.analyst_models import (
    analyst_narrative_segments,
    analyst_outputs,
    generation_attempts,
    verification_checks,
    verification_results,
)
from tests.db.conftest import MigratedDatabase
from tests.db.test_analyst_migrations import (
    _attempt_row,
    _output_row,
    _segment_row,
    _verification_check_row,
    _verification_result_row,
)
from tests.fixtures.analyst.db_seed import seed_human_review_packet


async def test_generation_attempts_insert_succeeds_and_update_delete_truncate_are_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as conn:
        session = migrated_database.session_factory()
        try:
            await session.begin()
            packet_id = await seed_human_review_packet(session)
            await session.commit()
        finally:
            await session.close()

        row = _attempt_row(packet_id)
        attempt_id = row["attempt_id"]

        # (a) INSERT succeeds.
        await conn.execute(insert(generation_attempts).values(**row))
        await conn.commit()

        # (b) UPDATE is rejected by the row-level trigger, and the row is
        # unchanged afterward.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(
                update(generation_attempts)
                .where(generation_attempts.c.attempt_id == attempt_id)
                .values(provider_id="someone-else")
            )
        await conn.rollback()

        loaded = (
            await conn.execute(
                select(generation_attempts).where(
                    generation_attempts.c.attempt_id == attempt_id
                )
            )
        ).mappings().one()
        assert loaded["provider_id"] == "deterministic"

        # (c) DELETE is rejected, row still exists afterward.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(
                delete(generation_attempts).where(
                    generation_attempts.c.attempt_id == attempt_id
                )
            )
        await conn.rollback()

        count = (
            await conn.execute(
                select(func.count())
                .select_from(generation_attempts)
                .where(generation_attempts.c.attempt_id == attempt_id)
            )
        ).scalar_one()
        assert count == 1

        # (d) TRUNCATE is rejected, row count unchanged.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(text("TRUNCATE generation_attempts CASCADE"))
        await conn.rollback()

        total = (
            await conn.execute(select(func.count()).select_from(generation_attempts))
        ).scalar_one()
        assert total == 1

        # (e) A blocked mutation, once rolled back, does not poison the
        # connection for further normal use.
        other_row = _attempt_row(packet_id)
        await conn.execute(insert(generation_attempts).values(**other_row))
        await conn.commit()

        final_total = (
            await conn.execute(select(func.count()).select_from(generation_attempts))
        ).scalar_one()
        assert final_total == 2


async def test_verification_results_insert_succeeds_and_update_delete_truncate_are_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)
        attempt_row = _attempt_row(packet_id)
        await session.execute(insert(generation_attempts).values(**attempt_row))
        output_row = _output_row(packet_id, attempt_row["attempt_id"])
        await session.execute(insert(analyst_outputs).values(**output_row))
        await session.commit()
    finally:
        await session.close()

    async with migrated_database.engine.connect() as conn:
        row = _verification_result_row(output_row["output_id"])
        verification_id = row["verification_id"]

        # (a) INSERT succeeds.
        await conn.execute(insert(verification_results).values(**row))
        await conn.commit()

        # (b) UPDATE is rejected, row unchanged.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(
                update(verification_results)
                .where(verification_results.c.verification_id == verification_id)
                .values(overall_status="failed")
            )
        await conn.rollback()

        loaded = (
            await conn.execute(
                select(verification_results).where(
                    verification_results.c.verification_id == verification_id
                )
            )
        ).mappings().one()
        assert loaded["overall_status"] == "passed"

        # (c) DELETE is rejected, row still exists.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(
                delete(verification_results).where(
                    verification_results.c.verification_id == verification_id
                )
            )
        await conn.rollback()

        count = (
            await conn.execute(
                select(func.count())
                .select_from(verification_results)
                .where(verification_results.c.verification_id == verification_id)
            )
        ).scalar_one()
        assert count == 1

        # (d) TRUNCATE is rejected, row count unchanged.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(text("TRUNCATE verification_results CASCADE"))
        await conn.rollback()

        total = (
            await conn.execute(select(func.count()).select_from(verification_results))
        ).scalar_one()
        assert total == 1

        # (e) A blocked mutation, once rolled back, does not poison the
        # connection for further normal use.
        other_output_row = _output_row(packet_id, attempt_row["attempt_id"])
        session2 = migrated_database.session_factory()
        try:
            await session2.begin()
            other_attempt_row = _attempt_row(packet_id)
            await session2.execute(insert(generation_attempts).values(**other_attempt_row))
            other_output_row = _output_row(packet_id, other_attempt_row["attempt_id"])
            await session2.execute(insert(analyst_outputs).values(**other_output_row))
            await session2.commit()
        finally:
            await session2.close()

        other_row = _verification_result_row(other_output_row["output_id"])
        await conn.execute(insert(verification_results).values(**other_row))
        await conn.commit()

        final_total = (
            await conn.execute(select(func.count()).select_from(verification_results))
        ).scalar_one()
        assert final_total == 2


async def test_trigger_negative_control_analyst_outputs_insert_and_update_succeed(
    migrated_database: MigratedDatabase,
) -> None:
    """Trigger-negative control: ``analyst_outputs`` carries no append-only
    trigger -- an ordinary INSERT, and a genuine UPDATE, both succeed."""
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)
        attempt_row = _attempt_row(packet_id)
        await session.execute(insert(generation_attempts).values(**attempt_row))
        await session.commit()
    finally:
        await session.close()

    async with migrated_database.engine.connect() as conn:
        row = _output_row(packet_id, attempt_row["attempt_id"])
        output_id = row["output_id"]

        await conn.execute(insert(analyst_outputs).values(**row))
        await conn.commit()

        await conn.execute(
            update(analyst_outputs)
            .where(analyst_outputs.c.output_id == output_id)
            .values(finish_reason="updated_for_control_test")
        )
        await conn.commit()

        loaded = (
            await conn.execute(
                select(analyst_outputs).where(analyst_outputs.c.output_id == output_id)
            )
        ).mappings().one()
        assert loaded["finish_reason"] == "updated_for_control_test"


async def test_trigger_negative_control_analyst_narrative_segments_insert_and_update_succeed(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)
        attempt_row = _attempt_row(packet_id)
        await session.execute(insert(generation_attempts).values(**attempt_row))
        output_row = _output_row(packet_id, attempt_row["attempt_id"])
        await session.execute(insert(analyst_outputs).values(**output_row))
        await session.commit()
    finally:
        await session.close()

    async with migrated_database.engine.connect() as conn:
        row = _segment_row(output_row["output_id"])
        segment_id = row["segment_id"]

        await conn.execute(insert(analyst_narrative_segments).values(**row))
        await conn.commit()

        await conn.execute(
            update(analyst_narrative_segments)
            .where(analyst_narrative_segments.c.segment_id == segment_id)
            .values(text="Updated fixture segment text.")
        )
        await conn.commit()

        loaded = (
            await conn.execute(
                select(analyst_narrative_segments).where(
                    analyst_narrative_segments.c.segment_id == segment_id
                )
            )
        ).mappings().one()
        assert loaded["text"] == "Updated fixture segment text."


async def test_trigger_negative_control_verification_checks_insert_and_update_succeed(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)
        attempt_row = _attempt_row(packet_id)
        await session.execute(insert(generation_attempts).values(**attempt_row))
        output_row = _output_row(packet_id, attempt_row["attempt_id"])
        await session.execute(insert(analyst_outputs).values(**output_row))
        result_row = _verification_result_row(output_row["output_id"])
        await session.execute(insert(verification_results).values(**result_row))
        await session.commit()
    finally:
        await session.close()

    async with migrated_database.engine.connect() as conn:
        row = _verification_check_row(result_row["verification_id"])
        check_id = row["verification_check_id"]

        await conn.execute(insert(verification_checks).values(**row))
        await conn.commit()

        await conn.execute(
            update(verification_checks)
            .where(verification_checks.c.verification_check_id == check_id)
            .values(detail="Updated fixture detail.")
        )
        await conn.commit()

        loaded = (
            await conn.execute(
                select(verification_checks).where(
                    verification_checks.c.verification_check_id == check_id
                )
            )
        ).mappings().one()
        assert loaded["detail"] == "Updated fixture detail."
