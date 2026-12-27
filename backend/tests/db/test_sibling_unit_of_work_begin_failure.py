"""``begin()`` failure handling in the four sibling unit-of-work classes and
``scripts._shared.open_phase5a_bundles`` (Phase 14 task C7, follow-up to V2-3).

Same contract as ``test_unit_of_work_begin_failure.py``: Python never calls
``__aexit__`` when ``__aenter__`` raises, so the session opened just before the
failing ``begin()`` must be closed there, the ``begin()`` error must stay the
primary exception, and a ``close()`` failure must be attached, not raised. No
database is needed; the session is a stub.
"""

from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.postgres.analyst_unit_of_work import AnalystPostgresUnitOfWork
from app.adapters.postgres.evaluation_unit_of_work import EvaluationPostgresUnitOfWork
from app.adapters.postgres.retrieval_unit_of_work import RetrievalPostgresUnitOfWork
from app.adapters.postgres.training_unit_of_work import TrainingPostgresUnitOfWork
from scripts import _shared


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


def _factory(stub: _StubSession) -> async_sessionmaker[AsyncSession]:
    return cast(async_sessionmaker[AsyncSession], lambda: stub)


_UNIT_OF_WORK_CLASSES: list[Any] = [
    AnalystPostgresUnitOfWork,
    EvaluationPostgresUnitOfWork,
    RetrievalPostgresUnitOfWork,
    TrainingPostgresUnitOfWork,
]


@pytest.mark.parametrize("unit_of_work_class", _UNIT_OF_WORK_CLASSES)
async def test_session_is_closed_when_begin_raises(unit_of_work_class: Any) -> None:
    stub = _StubSession()

    with pytest.raises(_BeginFailure):
        async with unit_of_work_class(_factory(stub)):
            pytest.fail("the with block must not run")  # pragma: no cover

    assert stub.closed is True


@pytest.mark.parametrize("unit_of_work_class", _UNIT_OF_WORK_CLASSES)
async def test_begin_failure_stays_primary_when_close_also_fails(
    unit_of_work_class: Any,
) -> None:
    stub = _StubSession(close_raises=True)

    with pytest.raises(_BeginFailure) as caught:
        async with unit_of_work_class(_factory(stub)):
            pytest.fail("the with block must not run")  # pragma: no cover

    assert stub.closed is True
    assert any("_CloseFailure" in note for note in caught.value.__notes__)


class _StubEngine:
    async def dispose(self) -> None:
        return None


@pytest.mark.parametrize("close_raises", [False, True])
async def test_open_phase5a_bundles_closes_the_session_when_begin_raises(
    monkeypatch: pytest.MonkeyPatch, close_raises: bool
) -> None:
    stub = _StubSession(close_raises=close_raises)
    monkeypatch.setattr(_shared, "get_database_url", lambda: "postgresql+asyncpg://unused")
    monkeypatch.setattr(_shared, "build_async_engine", lambda _url: _StubEngine())
    monkeypatch.setattr(_shared, "build_session_factory", lambda _engine: _factory(stub))

    with pytest.raises(_BeginFailure) as caught:
        async with _shared.open_phase5a_bundles("postgres"):
            pytest.fail("the with block must not run")  # pragma: no cover

    assert stub.closed is True
    if close_raises:
        assert any("_CloseFailure" in note for note in caught.value.__notes__)
