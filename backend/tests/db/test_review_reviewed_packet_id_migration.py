"""PostgreSQL-backed tests for Task 8B's (combined 8B+8C, ADR-0016 D6/D7/
D18) ``human_reviews.reviewed_packet_id`` column/FK/index -- proving the
mapper/table/migration widening actually closes the silent-persistence-loss
gap identified during planning, not merely documents that it once existed.

Uses ``tests/db/conftest.py``'s ``migrated_database`` fixture plus
``tests/fixtures/analyst/db_seed.py``'s ``seed_human_review_packet`` --
**not** ``tests/contract/conftest.py``'s pooled ``bundle``/``bundle_factory``
fixture, which provisions no ``HumanReviewPacketRepository`` and exposes no
session test code can use to seed the parent ``human_review_packets`` row
this FK requires (test-auditor ROUND 2 correction, folded into the plan).
"""

from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import command
from app.adapters.postgres.repositories import PostgresReviewRepository
from tests.conftest import (
    build_test_database_url,
    create_test_database,
    drop_test_database,
    run_alembic_command,
)
from tests.db.conftest import MigratedDatabase
from tests.fixtures.analyst.db_seed import seed_human_review_packet
from tests.unit.schemas.factories import make_human_review

_FOREIGN_KEY_QUERY = text(
    """
    SELECT ccu.table_name AS foreign_table_name, ccu.column_name AS foreign_column_name
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
      ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
    JOIN information_schema.constraint_column_usage ccu
      ON ccu.constraint_name = tc.constraint_name AND ccu.table_schema = tc.table_schema
    WHERE tc.constraint_type = 'FOREIGN KEY'
      AND tc.table_schema = 'public'
      AND tc.table_name = :table_name
      AND kcu.column_name = :column_name
    """
)

_COLUMN_QUERY = text(
    """
    SELECT column_name FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = :table_name AND column_name = :column_name
    """
)

_PRIOR_REVISION = "e5a9c2d7f104"


# --- item 13: round-trip via PostgresReviewRepository ----------------------


async def test_reviewed_packet_id_round_trips_through_postgres_review_repository(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)

        review = make_human_review(reviewed_packet_id=packet_id)
        await PostgresReviewRepository(session).add(review)

        fetched = await PostgresReviewRepository(session).list_for_assessment(
            review.assessment_id
        )

        assert len(fetched) == 1
        assert fetched[0] == review
        assert fetched[0].reviewed_packet_id == packet_id
    finally:
        await session.close()


async def test_reviewed_packet_id_none_round_trips_as_none(
    migrated_database: MigratedDatabase,
) -> None:
    """Regression: a HumanReview with no reviewed_packet_id still round-trips
    with the column NULL, exactly as before this column existed."""
    session = migrated_database.session_factory()
    try:
        await session.begin()
        review = make_human_review()
        await PostgresReviewRepository(session).add(review)

        fetched = await PostgresReviewRepository(session).list_for_assessment(
            review.assessment_id
        )

        assert fetched[0].reviewed_packet_id is None
    finally:
        await session.close()


# --- item 15: migration schema-shape, present after upgrade ----------------


async def test_reviewed_packet_id_column_exists_after_upgrade(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                _COLUMN_QUERY,
                {"table_name": "human_reviews", "column_name": "reviewed_packet_id"},
            )
        ).scalars().all()
    assert rows == ["reviewed_packet_id"]


async def test_reviewed_packet_id_foreign_key_exists_after_upgrade(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                _FOREIGN_KEY_QUERY,
                {"table_name": "human_reviews", "column_name": "reviewed_packet_id"},
            )
        ).all()
    assert [(row.foreign_table_name, row.foreign_column_name) for row in rows] == [
        ("human_review_packets", "packet_id")
    ]


async def test_reviewed_packet_id_index_exists_after_upgrade(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' "
                    "AND tablename = 'human_reviews'"
                )
            )
        ).scalars().all()
    assert "ix_human_reviews_reviewed_packet_id" in rows


# --- item 15: migration schema-shape, absent after targeted downgrade ------


async def test_reviewed_packet_id_column_fk_index_absent_after_downgrade(
    postgres_admin_url: str,
) -> None:
    """Provisions a fresh database, upgrades to head, then downgrades
    exactly one revision (back to this migration's own ``down_revision``,
    ``e5a9c2d7f104``) -- verifying the column, its FK, and its index are all
    genuinely removed, not merely never having been checked. Deliberately
    does not use the pooled ``migrated_database`` fixture (which only
    upgrades) -- mirrors ``test_training_migrations.py``'s
    ``test_upgrade_from_phase_4a_revision_to_head``'s manual-provisioning
    pattern for a scoped, non-``base`` migration boundary."""
    db_name = await create_test_database(postgres_admin_url)
    db_url = build_test_database_url(postgres_admin_url, db_name)
    try:
        await run_alembic_command(db_url, lambda cfg: command.upgrade(cfg, "head"))
        await run_alembic_command(db_url, lambda cfg: command.downgrade(cfg, _PRIOR_REVISION))

        engine = create_async_engine(db_url)
        try:
            async with engine.connect() as connection:
                column_rows = (
                    await connection.execute(
                        _COLUMN_QUERY,
                        {"table_name": "human_reviews", "column_name": "reviewed_packet_id"},
                    )
                ).scalars().all()
                assert column_rows == []

                fk_rows = (
                    await connection.execute(
                        _FOREIGN_KEY_QUERY,
                        {"table_name": "human_reviews", "column_name": "reviewed_packet_id"},
                    )
                ).all()
                assert fk_rows == []

                index_rows = (
                    await connection.execute(
                        text(
                            "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' "
                            "AND tablename = 'human_reviews'"
                        )
                    )
                ).scalars().all()
                assert "ix_human_reviews_reviewed_packet_id" not in index_rows
        finally:
            await engine.dispose()
    finally:
        await drop_test_database(postgres_admin_url, db_name)


# --- item 16: live FK-violation ---------------------------------------------


async def test_live_fk_violation_reviewed_packet_id(
    migrated_database: MigratedDatabase,
) -> None:
    """A ``reviewed_packet_id`` referencing a non-existent
    ``human_review_packets`` row raises ``IntegrityError`` unchanged --
    this FK's violations are NOT intercepted by
    ``adapters.postgres.errors.translate_unique_violation`` (SQLSTATE
    ``23505`` only), so a raw ``IntegrityError`` is the correct, expected
    outcome here, not a bug."""
    session = migrated_database.session_factory()
    try:
        await session.begin()
        review = make_human_review(reviewed_packet_id=uuid4())
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await PostgresReviewRepository(session).add(review)
    finally:
        await session.close()
