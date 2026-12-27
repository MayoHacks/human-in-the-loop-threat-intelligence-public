"""PostgreSQL-backed tests for Task 9C's (ADR-0017 D2) terminal-uniqueness
partial unique index on ``human_reviews``
(``uq_human_reviews_one_terminal_per_assessment``) -- the hard gate closing
the TOCTOU race disclosed in ADR-0016 D13.

Covers: index-introspection (name/shape/predicate), targeted downgrade,
the DB-permissiveness matrix (ESCALATED repeatability, ESCALATED-then-
terminal, cross-terminal-decision conflict, different-assessment success),
and the real deterministic concurrency proof
(``test_concurrent_terminal_completions_yield_exactly_one_winner``), which
drives two independent ``PostgresUnitOfWork`` sessions through the real,
unmodified ``CompleteAssessmentReview.execute`` and uses Postgres's own
native lock-queueing (observed via ``pg_stat_activity``) as the
deterministic synchronization primitive -- never a sleep, never an
application-level barrier.

Every DB-shape test below (first-insert-succeeds, same-terminal-conflict,
cross-terminal-conflict, different-assessment-success, ESCALATED
repeatability, ESCALATED-then-terminal) uses raw Core inserts against
``human_reviews`` directly, deliberately bypassing
``PostgresReviewRepository.add``'s translation layer -- these tests isolate
the index's own shape from the repository-layer translation, which the
supplementary unit tests
(``tests/unit/adapters/test_postgres_review_repository_errors.py``) and
this file's own concurrency test already separately prove.
"""

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import command
from app.adapters.postgres.mappers import human_review_to_row
from app.adapters.postgres.repositories import PostgresReviewRepository
from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.clock import FixedClock
from app.db.models import human_reviews
from app.repositories.errors import TerminalReviewConflictError
from app.schemas.enums import ReviewStatus
from app.services.commands import CompleteAssessmentReviewCommand
from app.services.reviews import CompleteAssessmentReview
from tests.conftest import (
    build_test_database_url,
    create_test_database,
    drop_test_database,
    run_alembic_command,
)
from tests.db.conftest import MigratedDatabase
from tests.unit.schemas.factories import make_assessment, make_human_review

_INDEX_NAME = "uq_human_reviews_one_terminal_per_assessment"
_PRIOR_REVISION = "a7c3f9b1e6d4"
_REVIEWED_AT = datetime(2026, 1, 1, tzinfo=UTC)


# --- index-introspection -----------------------------------------------------


async def test_terminal_uniqueness_index_exists_after_upgrade(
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
    assert _INDEX_NAME in rows


async def test_terminal_uniqueness_index_is_partial_and_unique_on_assessment_id(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        row = (
            await connection.execute(
                text(
                    "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' "
                    f"AND indexname = '{_INDEX_NAME}'"
                )
            )
        ).mappings().one()
    indexdef = row["indexdef"]
    assert "UNIQUE INDEX" in indexdef
    assert "(assessment_id)" in indexdef
    assert "'approved'" in indexdef
    assert "'modified'" in indexdef
    assert "'rejected'" in indexdef
    assert "'escalated'" not in indexdef


async def test_terminal_uniqueness_index_absent_after_downgrade(
    postgres_admin_url: str,
) -> None:
    """Mirrors ``test_reviewed_packet_id_column_fk_index_absent_after_downgrade``'s
    manual-provisioning pattern: upgrade to head, downgrade exactly one
    revision (back to this migration's own ``down_revision``,
    ``a7c3f9b1e6d4``), and confirm only this index is gone."""
    db_name = await create_test_database(postgres_admin_url)
    db_url = build_test_database_url(postgres_admin_url, db_name)
    try:
        await run_alembic_command(db_url, lambda cfg: command.upgrade(cfg, "head"))
        await run_alembic_command(db_url, lambda cfg: command.downgrade(cfg, _PRIOR_REVISION))

        engine = create_async_engine(db_url)
        try:
            async with engine.connect() as connection:
                index_rows = (
                    await connection.execute(
                        text(
                            "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' "
                            "AND tablename = 'human_reviews'"
                        )
                    )
                ).scalars().all()
                assert _INDEX_NAME not in index_rows
        finally:
            await engine.dispose()
    finally:
        await drop_test_database(postgres_admin_url, db_name)


# --- DB-permissiveness / invariant-shape matrix (raw Core inserts) ----------


async def test_first_terminal_insert_succeeds(migrated_database: MigratedDatabase) -> None:
    review = make_human_review(decision=ReviewStatus.APPROVED, reviewed_at=_REVIEWED_AT)
    async with migrated_database.engine.connect() as connection:
        await connection.execute(insert(human_reviews).values(**human_review_to_row(review)))
        await connection.commit()


async def test_same_terminal_decision_twice_for_one_assessment_conflicts(
    migrated_database: MigratedDatabase,
) -> None:
    assessment_id = uuid4()
    first = make_human_review(
        assessment_id=assessment_id, decision=ReviewStatus.APPROVED, reviewed_at=_REVIEWED_AT
    )
    second = make_human_review(
        assessment_id=assessment_id, decision=ReviewStatus.APPROVED, reviewed_at=_REVIEWED_AT
    )
    async with migrated_database.engine.connect() as connection:
        await connection.execute(insert(human_reviews).values(**human_review_to_row(first)))
        await connection.commit()

        with pytest.raises(IntegrityError):
            await connection.execute(insert(human_reviews).values(**human_review_to_row(second)))
        await connection.rollback()


async def test_different_terminal_decisions_for_same_assessment_conflict(
    migrated_database: MigratedDatabase,
) -> None:
    """Proves the invariant is "one terminal total", not "one terminal per
    distinct decision value" -- an APPROVED row followed by a REJECTED row
    for the same assessment still conflicts."""
    assessment_id = uuid4()
    approved = make_human_review(
        assessment_id=assessment_id, decision=ReviewStatus.APPROVED, reviewed_at=_REVIEWED_AT
    )
    rejected = make_human_review(
        assessment_id=assessment_id,
        decision=ReviewStatus.REJECTED,
        rationale="Changed decision.",
        reviewed_at=_REVIEWED_AT,
    )
    async with migrated_database.engine.connect() as connection:
        await connection.execute(insert(human_reviews).values(**human_review_to_row(approved)))
        await connection.commit()

        with pytest.raises(IntegrityError):
            await connection.execute(insert(human_reviews).values(**human_review_to_row(rejected)))
        await connection.rollback()


async def test_terminal_reviews_for_different_assessments_do_not_conflict(
    migrated_database: MigratedDatabase,
) -> None:
    first = make_human_review(decision=ReviewStatus.APPROVED, reviewed_at=_REVIEWED_AT)
    second = make_human_review(decision=ReviewStatus.REJECTED, reviewed_at=_REVIEWED_AT)
    async with migrated_database.engine.connect() as connection:
        await connection.execute(insert(human_reviews).values(**human_review_to_row(first)))
        await connection.execute(insert(human_reviews).values(**human_review_to_row(second)))
        await connection.commit()


async def test_multiple_escalated_reviews_for_same_assessment_are_allowed(
    migrated_database: MigratedDatabase,
) -> None:
    assessment_id = uuid4()
    first = make_human_review(
        assessment_id=assessment_id,
        decision=ReviewStatus.ESCALATED,
        escalation_reason="Needs senior review.",
        reviewed_at=_REVIEWED_AT,
    )
    second = make_human_review(
        assessment_id=assessment_id,
        decision=ReviewStatus.ESCALATED,
        escalation_reason="Still ambiguous after first escalation.",
        reviewed_at=_REVIEWED_AT,
    )
    async with migrated_database.engine.connect() as connection:
        await connection.execute(insert(human_reviews).values(**human_review_to_row(first)))
        await connection.execute(insert(human_reviews).values(**human_review_to_row(second)))
        await connection.commit()


async def test_escalated_then_terminal_is_allowed(migrated_database: MigratedDatabase) -> None:
    assessment_id = uuid4()
    escalated = make_human_review(
        assessment_id=assessment_id,
        decision=ReviewStatus.ESCALATED,
        escalation_reason="Needs senior review.",
        reviewed_at=_REVIEWED_AT,
    )
    approved = make_human_review(
        assessment_id=assessment_id, decision=ReviewStatus.APPROVED, reviewed_at=_REVIEWED_AT
    )
    async with migrated_database.engine.connect() as connection:
        await connection.execute(insert(human_reviews).values(**human_review_to_row(escalated)))
        await connection.execute(insert(human_reviews).values(**human_review_to_row(approved)))
        await connection.commit()


# --- real deterministic concurrency proof -----------------------------------


async def test_concurrent_terminal_completions_yield_exactly_one_winner(
    migrated_database: MigratedDatabase,
) -> None:
    """Two independent ``PostgresUnitOfWork`` sessions race to complete a
    terminal review for the same assessment through the real,
    unmodified ``CompleteAssessmentReview.execute``. Session A's INSERT
    commits first; session B's conflicting INSERT blocks at the database
    level (Postgres's own native lock-queueing on the new partial unique
    index) until A resolves, then loses once A commits --
    ``TerminalReviewConflictError`` propagates out of ``execute`` UNCAUGHT
    (it is never caught or translated there). Deterministic: the
    synchronization point is a real, observed ``pg_stat_activity``
    ``wait_event_type = 'Lock'`` row for B's backend pid, never a sleep.
    The bounded ``asyncio.wait_for`` around the poll loop exists purely to
    fail fast if that lock-wait state is never reached -- it is not the
    proof itself.
    """
    assessment = make_assessment()
    async with PostgresUnitOfWork(migrated_database.session_factory) as seed_bundle:
        await seed_bundle.assessments.add(assessment)

    command_a = CompleteAssessmentReviewCommand(
        assessment_id=assessment.assessment_id,
        reviewer_id="analyst-a",
        decision=ReviewStatus.APPROVED,
        rationale="Approving after review.",
    )
    command_b = CompleteAssessmentReviewCommand(
        assessment_id=assessment.assessment_id,
        reviewer_id="analyst-b",
        decision=ReviewStatus.REJECTED,
        rationale="Rejecting after review.",
    )

    uow_a = PostgresUnitOfWork(migrated_database.session_factory)
    bundle_a = await uow_a.__aenter__()
    service_a = CompleteAssessmentReview(
        bundle_a.assessments, bundle_a.reviews, bundle_a.audit, FixedClock(start=_REVIEWED_AT)
    )
    # Runs inside A's own open, still-uncommitted transaction. Nothing
    # durable yet -- A is deliberately not committed via `async with` here,
    # so the test controls exactly when it commits.
    await service_a.execute(command_a)

    loop = asyncio.get_running_loop()
    pid_future: asyncio.Future[int] = loop.create_future()

    async def _loser() -> None:
        async with PostgresUnitOfWork(migrated_database.session_factory) as bundle_b:
            assert isinstance(bundle_b.reviews, PostgresReviewRepository)
            session_b = bundle_b.reviews._session
            pid = (await session_b.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            pid_future.set_result(pid)

            service_b = CompleteAssessmentReview(
                bundle_b.assessments,
                bundle_b.reviews,
                bundle_b.audit,
                FixedClock(start=_REVIEWED_AT),
            )
            await service_b.execute(command_b)

    task_b = asyncio.create_task(_loser())

    async def _wait_for_lock_wait(pid: int) -> None:
        async with migrated_database.engine.connect() as observer:
            while True:
                row = (
                    await observer.execute(
                        text(
                            "SELECT wait_event_type FROM pg_stat_activity WHERE pid = :pid"
                        ),
                        {"pid": pid},
                    )
                ).mappings().one_or_none()
                if row is not None and row["wait_event_type"] == "Lock":
                    return
                await asyncio.sleep(0.05)

    try:
        pid = await asyncio.wait_for(pid_future, timeout=5.0)
        await asyncio.wait_for(_wait_for_lock_wait(pid), timeout=5.0)
    except TimeoutError:
        # Hang-guard only, per the plan: fail loudly and clearly rather
        # than let the test hang or silently pass. Clean up both sides
        # before re-raising so this test doesn't leak open connections.
        await uow_a.__aexit__(None, None, None)
        task_b.cancel()
        raise AssertionError(
            "session B never reached the expected 'Lock' wait_event_type -- "
            "the concurrency test's synchronization assumption was not observed"
        ) from None

    # B is now provably blocked on the DB-level conflict-resolution wait.
    # Commit A: its terminal HumanReview and matching audit event become
    # durable, and B's blocked INSERT can now resolve against them.
    await uow_a.__aexit__(None, None, None)

    with pytest.raises(TerminalReviewConflictError):
        await task_b

    async with PostgresUnitOfWork(migrated_database.session_factory) as check_bundle:
        reviews = await check_bundle.reviews.list_for_assessment(assessment.assessment_id)
        assert len(reviews) == 1
        assert reviews[0].decision == ReviewStatus.APPROVED
        assert reviews[0].reviewer_id == "analyst-a"

        audit_events = await check_bundle.audit.list_for_subject(assessment.assessment_id)
        assert len(audit_events) == 1
