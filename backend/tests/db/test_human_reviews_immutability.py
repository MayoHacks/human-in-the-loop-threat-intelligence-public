"""Database-level human-review append-only enforcement (Task 9B; ADR-0010).

Exercises the ``BEFORE UPDATE OR DELETE`` / ``BEFORE TRUNCATE`` triggers
installed by the ``human_reviews_immutability`` Alembic migration directly
against a migrated database, using raw Core statements against
``app.db.models.human_reviews`` -- something the in-memory adapter cannot
exercise at all, since it has no database-level enforcement to bypass. A
second test proves the real, unmodified ``PostgresReviewRepository.add``
application write path is unaffected by the trigger.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError

from app.adapters.postgres.repositories import PostgresReviewRepository
from app.db.models import human_reviews
from tests.db.conftest import MigratedDatabase
from tests.unit.schemas.factories import make_human_review

_REVIEWED_AT = datetime(2026, 1, 1, tzinfo=UTC)


def _human_review_row(review_id: object) -> dict[str, object]:
    return {
        "review_id": review_id,
        "assessment_id": uuid4(),
        "reviewer_id": "test-fixture",
        "decision": "approved",
        "rationale": "Fixture rationale.",
        "reviewed_at": _REVIEWED_AT,
        "revised_assessment": None,
        "escalation_reason": None,
        "is_synthetic": True,
        "reviewed_packet_id": None,
    }


async def test_insert_succeeds_and_update_delete_truncate_are_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    review_id = uuid4()

    async with migrated_database.engine.connect() as conn:
        # (a) INSERT succeeds.
        await conn.execute(insert(human_reviews).values(**_human_review_row(review_id)))
        await conn.commit()

        # (b) UPDATE is rejected by the row-level trigger, and the row is
        # unchanged afterward. A failed statement leaves the enclosing
        # transaction unusable until rolled back, so every expected-failure
        # step below rolls back immediately and lets the next statement
        # open a fresh transaction via SQLAlchemy's autobegin.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(
                update(human_reviews)
                .where(human_reviews.c.review_id == review_id)
                .values(reviewer_id="someone-else")
            )
        await conn.rollback()

        row = (
            await conn.execute(
                select(human_reviews).where(human_reviews.c.review_id == review_id)
            )
        ).mappings().one()
        assert row["reviewer_id"] == "test-fixture"

        # (c) DELETE is rejected by the same row-level trigger, and the row
        # still exists afterward.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(delete(human_reviews).where(human_reviews.c.review_id == review_id))
        await conn.rollback()

        count = (
            await conn.execute(
                select(func.count())
                .select_from(human_reviews)
                .where(human_reviews.c.review_id == review_id)
            )
        ).scalar_one()
        assert count == 1

        # (d) TRUNCATE is rejected by the statement-level trigger, and the
        # row count is unchanged.
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(text("TRUNCATE human_reviews"))
        await conn.rollback()

        total = (
            await conn.execute(select(func.count()).select_from(human_reviews))
        ).scalar_one()
        assert total == 1

        # (e) A blocked mutation, once rolled back, does not poison the
        # connection for further normal use: a subsequent INSERT succeeds.
        other_review_id = uuid4()
        await conn.execute(insert(human_reviews).values(**_human_review_row(other_review_id)))
        await conn.commit()

        final_total = (
            await conn.execute(select(func.count()).select_from(human_reviews))
        ).scalar_one()
        assert final_total == 2


async def test_repository_add_insert_path_is_unaffected(
    migrated_database: MigratedDatabase,
) -> None:
    """The real application write path (``PostgresReviewRepository.add``)
    still succeeds with the trigger pair installed -- proving enforcement
    targets UPDATE/DELETE/TRUNCATE only, never INSERT."""
    session = migrated_database.session_factory()
    try:
        await session.begin()
        review = make_human_review()
        await PostgresReviewRepository(session).add(review)

        fetched = await PostgresReviewRepository(session).list_for_assessment(
            review.assessment_id
        )

        assert len(fetched) == 1
        assert fetched[0] == review
    finally:
        await session.close()
