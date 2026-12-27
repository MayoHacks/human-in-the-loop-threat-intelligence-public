"""``PostgresUnitOfWork.__aenter__`` when ``session.begin()`` raises (Phase 14
task V2-3).

Python never calls ``__aexit__`` when ``__aenter__`` itself raises, so a
failure inside ``__aenter__`` must close the session it just opened. These
tests need no database: the failing session is a stub, and the one real
``AsyncSession`` is pointed at an unreachable host to show that
``begin()`` is lazy (it acquires no connection).
"""

from types import TracebackType
from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.adapters.postgres.unit_of_work import PostgresUnitOfWork


class _BeginFailure(Exception):
    pass


class _CloseFailure(Exception):
    pass


class _StubSession:
    def __init__(self, *, close_raises: bool = False) -> None:
        self.closed = False
        self._close_raises = close_raises

    async def begin(self) -> None:
        raise _BeginFailure("begin() failed")

    async def close(self) -> None:
        self.closed = True
        if self._close_raises:
            raise _CloseFailure("close() failed")


async def test_session_is_closed_when_begin_raises() -> None:
    stub = _StubSession()
    factory = cast(async_sessionmaker[AsyncSession], lambda: stub)

    with pytest.raises(_BeginFailure):
        async with PostgresUnitOfWork(factory):
            pytest.fail("the with block must not run")  # pragma: no cover

    assert stub.closed is True


async def test_begin_failure_stays_primary_when_close_also_fails() -> None:
    stub = _StubSession(close_raises=True)
    factory = cast(async_sessionmaker[AsyncSession], lambda: stub)

    with pytest.raises(_BeginFailure) as caught:
        async with PostgresUnitOfWork(factory):
            pytest.fail("the with block must not run")  # pragma: no cover

    assert stub.closed is True
    assert any("_CloseFailure" in note for note in caught.value.__notes__)


async def test_unit_of_work_is_reusable_after_begin_failure() -> None:
    stub = _StubSession()
    factory = cast(async_sessionmaker[AsyncSession], lambda: stub)
    unit_of_work = PostgresUnitOfWork(factory)

    with pytest.raises(_BeginFailure):
        await unit_of_work.__aenter__()

    # No half-open state is retained: a stray __aexit__ is still a clear
    # programming error, not a use of a closed session.
    with pytest.raises(AssertionError):
        await unit_of_work.__aexit__(
            cast(type[BaseException] | None, None),
            cast(BaseException | None, None),
            cast(TracebackType | None, None),
        )


async def test_real_begin_acquires_no_connection() -> None:
    # Unreachable on purpose: if begin() connected, this would raise.
    engine = create_async_engine(
        "postgresql+asyncpg://nobody:nobody@127.0.0.1:1/none",
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    session = factory()
    try:
        await session.begin()
        pool: Any = engine.pool
        assert pool.checkedout() == 0
    finally:
        await session.close()
        await engine.dispose()
