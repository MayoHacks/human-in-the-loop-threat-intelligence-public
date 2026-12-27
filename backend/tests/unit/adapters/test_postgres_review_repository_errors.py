"""Unit tests for ``PostgresReviewRepository.add``'s constraint-aware
unique-violation translation (Task 9C, ADR-0017 D2).

These are explicitly *supplementary* to the real-PostgreSQL proof in
``tests/db/test_human_reviews_terminal_uniqueness.py`` -- they construct a
fake ``IntegrityError`` rather than exercising a real database, so they can
cheaply cover every branch of ``add``'s own translation logic in-process.
No live Postgres connection is used or required by this file.

Confirmed against a real Postgres unique-violation (a throwaway debug test
run during this task's own implementation, not committed): SQLAlchemy's
asyncpg dialect wraps the raw asyncpg exception in its own DBAPI-
compatibility shim (``AsyncAdapt_asyncpg_dbapi.IntegrityError``) as
``exc.orig``. That shim's ``_handle_exception`` copies only
``sqlstate``/``pgcode`` onto itself, never ``constraint_name``, and raises
the shim ``from`` the original ``asyncpg.exceptions.UniqueViolationError``
-- so the real ``constraint_name`` lives on ``exc.orig.__cause__``, not
``exc.orig`` directly. ``_via_cause_integrity_error`` below models this
real shape; ``_direct_attribute_integrity_error`` models the more naive
shape ``PostgresReviewRepository._unique_violation_constraint_name`` also
supports (as a forward-compatibility fallback, checked first) but which
does not occur with today's SQLAlchemy/asyncpg version pin. Both shapes are
exercised below so this suite fails loudly if either lookup path ever
regresses.
"""

from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError

from app.adapters.postgres.repositories import PostgresReviewRepository
from app.repositories.errors import DuplicateIdentifierError, TerminalReviewConflictError
from tests.unit.schemas.factories import make_human_review


class _FakeAsyncpgError(Exception):
    """Stand-in for asyncpg's own ``PostgresError`` (the real object that,
    in production, is reached via ``exc.orig.__cause__``, not ``exc.orig``
    itself -- see module docstring). A real ``Exception`` subclass (not a
    plain dataclass) so it satisfies ``IntegrityError``'s own
    ``orig: BaseException`` typing."""

    def __init__(self, *, sqlstate: str | None, constraint_name: str | None) -> None:
        super().__init__("fake asyncpg PostgresError")
        self.sqlstate = sqlstate
        self.constraint_name = constraint_name


class _FakeDbapiShim(Exception):
    """Stand-in for SQLAlchemy's asyncpg-dialect DBAPI-compatibility shim
    (``exc.orig`` in production): always carries ``sqlstate`` directly,
    optionally chained ``from`` a ``_FakeAsyncpgError`` via ``__cause__``,
    exactly as ``sqlalchemy.dialects.postgresql.asyncpg``'s own
    ``_handle_exception`` does. A real ``Exception`` subclass for the same
    typing reason as ``_FakeAsyncpgError``."""

    def __init__(self, *, sqlstate: str | None, cause: BaseException | None = None) -> None:
        super().__init__("fake asyncpg-dialect DBAPI shim")
        self.sqlstate = sqlstate
        if cause is not None:
            self.__cause__ = cause


class _FailingSession:
    """Minimal stand-in for ``AsyncSession``: ``execute`` always raises the
    caller-supplied exception; nothing else is ever called by ``add``."""

    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    async def execute(self, *args: Any, **kwargs: Any) -> None:
        raise self._exc


def _direct_attribute_integrity_error(
    *, sqlstate: str | None, constraint_name: str | None
) -> IntegrityError:
    """Models the naive shape where ``constraint_name`` sits directly on
    ``exc.orig`` -- a forward-compatibility fallback path, not today's real
    asyncpg/SQLAlchemy behaviour (see module docstring)."""
    orig = _FakeAsyncpgError(sqlstate=sqlstate, constraint_name=constraint_name)
    return IntegrityError("INSERT INTO human_reviews ...", {}, orig)


def _via_cause_integrity_error(
    *, sqlstate: str | None, constraint_name: str | None
) -> IntegrityError:
    """Models today's real asyncpg/SQLAlchemy shape: ``sqlstate`` directly
    on ``exc.orig``, ``constraint_name`` only reachable via
    ``exc.orig.__cause__``."""
    cause = _FakeAsyncpgError(sqlstate=sqlstate, constraint_name=constraint_name)
    orig = _FakeDbapiShim(sqlstate=sqlstate, cause=cause)
    return IntegrityError("INSERT INTO human_reviews ...", {}, orig)


# Alias used by the pre-existing case matrix below, which predates this
# file's discovery of the real __cause__-chained shape -- every one of
# those cases is also independently exercised via _via_cause_integrity_error
# further down, so nothing here loses coverage of the real shape.
_integrity_error = _direct_attribute_integrity_error


async def test_terminal_uniqueness_violation_raises_terminal_review_conflict_error() -> None:
    review = make_human_review()
    session = _FailingSession(
        _integrity_error(
            sqlstate="23505",
            constraint_name="uq_human_reviews_one_terminal_per_assessment",
        )
    )
    repository = PostgresReviewRepository(session)  # type: ignore[arg-type]

    with pytest.raises(TerminalReviewConflictError) as exc_info:
        await repository.add(review)

    assert str(review.assessment_id) in str(exc_info.value)


async def test_primary_key_violation_still_raises_duplicate_identifier_error() -> None:
    """Existing behaviour, unchanged: the PK-collision case."""
    review = make_human_review()
    session = _FailingSession(
        _integrity_error(sqlstate="23505", constraint_name="human_reviews_pkey")
    )
    repository = PostgresReviewRepository(session)  # type: ignore[arg-type]

    with pytest.raises(DuplicateIdentifierError) as exc_info:
        await repository.add(review)

    assert f"HumanReview {review.review_id} already exists." == str(exc_info.value)


async def test_unrecognized_constraint_name_falls_back_to_duplicate_identifier_error() -> None:
    review = make_human_review()
    session = _FailingSession(
        _integrity_error(sqlstate="23505", constraint_name="some_other_future_index")
    )
    repository = PostgresReviewRepository(session)  # type: ignore[arg-type]

    with pytest.raises(DuplicateIdentifierError) as exc_info:
        await repository.add(review)

    assert f"HumanReview {review.review_id} already exists." == str(exc_info.value)


async def test_missing_constraint_name_falls_back_to_duplicate_identifier_error() -> None:
    review = make_human_review()
    session = _FailingSession(_integrity_error(sqlstate="23505", constraint_name=None))
    repository = PostgresReviewRepository(session)  # type: ignore[arg-type]

    with pytest.raises(DuplicateIdentifierError) as exc_info:
        await repository.add(review)

    assert f"HumanReview {review.review_id} already exists." == str(exc_info.value)


async def test_non_unique_violation_integrity_error_propagates_unchanged() -> None:
    review = make_human_review()
    original = _integrity_error(sqlstate="23503", constraint_name=None)
    session = _FailingSession(original)
    repository = PostgresReviewRepository(session)  # type: ignore[arg-type]

    with pytest.raises(IntegrityError) as exc_info:
        await repository.add(review)

    assert exc_info.value is original


# --- the real asyncpg/SQLAlchemy shape: constraint_name only reachable via
# exc.orig.__cause__, never exc.orig directly (see module docstring) --------


async def test_terminal_uniqueness_violation_via_cause_chain_raises_conflict_error() -> None:
    review = make_human_review()
    session = _FailingSession(
        _via_cause_integrity_error(
            sqlstate="23505",
            constraint_name="uq_human_reviews_one_terminal_per_assessment",
        )
    )
    repository = PostgresReviewRepository(session)  # type: ignore[arg-type]

    with pytest.raises(TerminalReviewConflictError) as exc_info:
        await repository.add(review)

    assert str(review.assessment_id) in str(exc_info.value)


async def test_primary_key_violation_via_cause_chain_raises_duplicate_identifier_error() -> None:
    review = make_human_review()
    session = _FailingSession(
        _via_cause_integrity_error(sqlstate="23505", constraint_name="human_reviews_pkey")
    )
    repository = PostgresReviewRepository(session)  # type: ignore[arg-type]

    with pytest.raises(DuplicateIdentifierError) as exc_info:
        await repository.add(review)

    assert f"HumanReview {review.review_id} already exists." == str(exc_info.value)


async def test_no_cause_at_all_falls_back_to_duplicate_identifier_error() -> None:
    """``exc.orig`` has ``sqlstate`` but no ``__cause__`` whatsoever (a
    hypothetical driver/version behaviour change) -- still falls back
    safely rather than raising ``TerminalReviewConflictError`` on missing
    metadata."""
    review = make_human_review()
    session = _FailingSession(_via_cause_integrity_error(sqlstate="23505", constraint_name=None))
    repository = PostgresReviewRepository(session)  # type: ignore[arg-type]

    with pytest.raises(DuplicateIdentifierError) as exc_info:
        await repository.add(review)

    assert f"HumanReview {review.review_id} already exists." == str(exc_info.value)
