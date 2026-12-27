"""Postgres-mode readiness tests (Phase 12 Task 12D; ADR-0019 D10-D13):
proves the ``app.state.db_session_factory`` branch of
``GET /ready`` (``backend/app/api/v1/routes/readiness.py``) using a fake,
duck-typed session-factory callable injected via
``create_app(session_factory=fake)`` -- exercised through a real HTTP
request over ``httpx.ASGITransport``, requiring zero Testcontainers/Docker.

``create_app``'s own resolution logic
(``if repositories is not None or session_factory is not None: pass``,
then ``app.state.db_session_factory = resolved_session_factory`` in the
non-memory branch, ``backend/app/api/app.py``) never type-checks the value
at runtime, so a fake, async-context-manager-shaped object flows through
unmodified and is reached by the real readiness route through a real HTTP
request.

Per ADR-0019's Task 12D task-ownership assignment (``backend/tests/db/``
owns "a deterministic, non-sleep-based Postgres-unreachable failure-path
test with a no-internal-detail-leak assertion"), this file carries both the
mandatory success-path proof (ADR-0019 D11's pure ``SELECT 1``-shaped
connectivity probe, with an assertion that no domain table name ever
appears in the executed statement text) and three failure-path proofs
covering every point the ``async with session_factory() as session: await
session.execute(...)`` block can fail: connection acquisition
(``__aenter__``), statement execution, and session release (``__aexit__``)
-- the last two are the two failure shapes this task's design step calls
mandatory; the first (acquisition) is included as direct proof of the
security-review finding that motivated wrapping the entire ``async with``
block, not merely ``execute()``, in the route's failure boundary.

A final, optional/recommended-only real-Postgres happy-path test using the
existing ``migrated_database`` fixture (``backend/tests/db/conftest.py``)
closes this out with a genuine-network confirmation; it is not required for
correctness-proof purposes (the fake-based tests above already cover that)
and this file's other tests do not depend on it.

Phase 13 Task 13B (ADR-0020 D4): the probe itself was extracted, unchanged
in body, into ``app.db.readiness.check_postgres_connectivity`` -- a new
"direct coverage" section below exercises that helper directly (not merely
through the HTTP route), reusing this file's own fake-session-factory
fixtures, proving it executes exactly one ``SELECT 1``-shaped statement,
touches no domain table, and -- unlike the route -- propagates a failure
naturally rather than swallowing it (sanitization is each caller's job, not
the helper's).
"""

from types import TracebackType
from typing import cast

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.app import create_app
from app.db.readiness import check_postgres_connectivity
from tests.db.conftest import MigratedDatabase

_SENTINEL_DRIVER_EXCEPTION = "RAW_DRIVER_EXCEPTION_MUST_NOT_APPEAR"
_SENTINEL_DSN = "postgresql://secret-user:secret-password@secret-host/example"

_DOMAIN_TABLE_NAMES = (
    "human_reviews",
    "audit_events",
    "assessments",
    "evidence",
    "models",
    "training",
)


class _FakeSession:
    """A minimal async-context-manager-shaped stand-in for a real
    ``AsyncSession``. ``.execute(statement)`` records every statement
    passed to it (so a test can assert exactly what was executed), and
    both the execute outcome and the ``__aexit__`` outcome are
    independently controllable, so a test can prove the failure boundary
    covers session release, not just statement execution."""

    def __init__(
        self,
        *,
        execute_exception: Exception | None = None,
        aexit_exception: Exception | None = None,
    ) -> None:
        self.executed_statements: list[object] = []
        self._execute_exception = execute_exception
        self._aexit_exception = aexit_exception

    async def execute(self, statement: object) -> None:
        self.executed_statements.append(statement)
        if self._execute_exception is not None:
            raise self._execute_exception

    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        if self._aexit_exception is not None:
            raise self._aexit_exception
        return False


class _FakeAcquisitionFailingSession:
    """A second fake shape: ``__aenter__`` itself raises, proving connection
    *acquisition* failure (before any statement is ever executed) also maps
    to ``503`` -- not merely execution or release failure."""

    def __init__(self, aenter_exception: Exception) -> None:
        self._aenter_exception = aenter_exception

    async def __aenter__(self) -> "_FakeAcquisitionFailingSession":
        raise self._aenter_exception

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        return False


class _FakeSessionFactory:
    """Duck-typed stand-in for ``async_sessionmaker[AsyncSession]``: calling
    it returns a fresh fake session (mirroring how a real
    ``async_sessionmaker`` returns a fresh ``AsyncSession`` on every call),
    recording every session it builds so a test can inspect what was
    executed against the one built for a single request."""

    def __init__(self, session_builder: object) -> None:
        self._session_builder = session_builder
        self.built_sessions: list[object] = []

    def __call__(self) -> object:
        session = self._session_builder()  # type: ignore[operator]
        self.built_sessions.append(session)
        return session


async def _get_ready_via_fake_factory(factory: _FakeSessionFactory) -> tuple[int, str, object]:
    """Builds a real app wired to ``factory`` as its
    ``app.state.db_session_factory`` and drives one real ``GET /ready`` HTTP
    request against it over ``httpx.ASGITransport`` -- no bound port, no
    Testcontainers/Docker. Returns ``(status_code, raw_text, parsed_json)``."""
    app: FastAPI = create_app(session_factory=factory)  # type: ignore[arg-type]
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/ready")
    return response.status_code, response.text, response.json()


# --- Mandatory success-path proof --------------------------------------------


async def test_ready_postgres_mode_success_returns_200_and_executes_exactly_select_1() -> None:
    factory = _FakeSessionFactory(lambda: _FakeSession())

    status_code, _, body = await _get_ready_via_fake_factory(factory)

    assert status_code == 200
    assert body == {"status": "ready"}

    assert len(factory.built_sessions) == 1
    session = cast(_FakeSession, factory.built_sessions[0])
    assert len(session.executed_statements) == 1
    executed_text = str(session.executed_statements[0])
    assert executed_text == "SELECT 1"
    for table_name in _DOMAIN_TABLE_NAMES:
        assert table_name not in executed_text


# --- Mandatory failure-path proofs -------------------------------------------


async def test_ready_postgres_mode_execute_failure_returns_503_with_no_leak() -> None:
    factory = _FakeSessionFactory(
        lambda: _FakeSession(
            execute_exception=Exception(f"{_SENTINEL_DRIVER_EXCEPTION} {_SENTINEL_DSN}")
        )
    )

    status_code, raw_text, body = await _get_ready_via_fake_factory(factory)

    assert status_code == 503
    assert body == {"status": "not_ready"}
    assert _SENTINEL_DRIVER_EXCEPTION not in raw_text
    assert _SENTINEL_DSN not in raw_text
    assert "secret-user" not in raw_text
    assert "secret-password" not in raw_text


async def test_ready_postgres_mode_session_close_failure_returns_503_with_no_leak() -> None:
    """Proves the entire ``async with`` block -- including implicit session
    close (``__aexit__``) -- is inside the route's failure boundary, not
    just ``execute()``: the execute call itself succeeds cleanly here, and
    only session release fails."""
    factory = _FakeSessionFactory(
        lambda: _FakeSession(
            aexit_exception=Exception(f"{_SENTINEL_DRIVER_EXCEPTION} {_SENTINEL_DSN}")
        )
    )

    status_code, raw_text, body = await _get_ready_via_fake_factory(factory)

    assert status_code == 503
    assert body == {"status": "not_ready"}
    assert _SENTINEL_DRIVER_EXCEPTION not in raw_text
    assert _SENTINEL_DSN not in raw_text
    assert "secret-user" not in raw_text
    assert "secret-password" not in raw_text


async def test_ready_postgres_mode_connection_acquisition_failure_returns_503_with_no_leak() -> (
    None
):
    """Proves connection *acquisition* failure (``__aenter__`` raising,
    before any statement is ever executed) also maps to ``503`` -- the
    specific security-review finding that the entire ``async with`` block,
    not merely ``execute()``, must sit inside the failure boundary."""
    factory = _FakeSessionFactory(
        lambda: _FakeAcquisitionFailingSession(
            Exception(f"{_SENTINEL_DRIVER_EXCEPTION} {_SENTINEL_DSN}")
        )
    )

    status_code, raw_text, body = await _get_ready_via_fake_factory(factory)

    assert status_code == 503
    assert body == {"status": "not_ready"}
    assert _SENTINEL_DRIVER_EXCEPTION not in raw_text
    assert _SENTINEL_DSN not in raw_text
    assert "secret-user" not in raw_text
    assert "secret-password" not in raw_text


# --- Direct coverage of app.db.readiness.check_postgres_connectivity --------
# (Phase 13 Task 13B; ADR-0020 D4): exercises the extracted helper directly,
# never through the HTTP route, reusing this file's own fake-session-factory
# fixtures.


async def test_check_postgres_connectivity_executes_one_select_1_touches_no_domain_table() -> None:
    factory = _FakeSessionFactory(lambda: _FakeSession())

    await check_postgres_connectivity(cast(async_sessionmaker[AsyncSession], factory))

    assert len(factory.built_sessions) == 1
    session = cast(_FakeSession, factory.built_sessions[0])
    assert len(session.executed_statements) == 1
    executed_text = str(session.executed_statements[0])
    assert executed_text == "SELECT 1"
    for table_name in _DOMAIN_TABLE_NAMES:
        assert table_name not in executed_text


async def test_check_postgres_connectivity_propagates_execute_failure_naturally() -> None:
    """Unlike the HTTP route, the helper itself never swallows a failure --
    sanitizing whatever it raises into a bounded response is each caller's
    own job, never this helper's (ADR-0020 D4)."""
    factory = _FakeSessionFactory(
        lambda: _FakeSession(
            execute_exception=Exception(f"{_SENTINEL_DRIVER_EXCEPTION} {_SENTINEL_DSN}")
        )
    )

    with pytest.raises(Exception) as excinfo:
        await check_postgres_connectivity(cast(async_sessionmaker[AsyncSession], factory))
    assert _SENTINEL_DRIVER_EXCEPTION in str(excinfo.value)


async def test_check_postgres_connectivity_propagates_session_close_failure_naturally() -> None:
    factory = _FakeSessionFactory(
        lambda: _FakeSession(
            aexit_exception=Exception(f"{_SENTINEL_DRIVER_EXCEPTION} {_SENTINEL_DSN}")
        )
    )

    with pytest.raises(Exception) as excinfo:
        await check_postgres_connectivity(cast(async_sessionmaker[AsyncSession], factory))
    assert _SENTINEL_DRIVER_EXCEPTION in str(excinfo.value)


async def test_check_postgres_connectivity_propagates_acquisition_failure_naturally() -> None:
    factory = _FakeSessionFactory(
        lambda: _FakeAcquisitionFailingSession(
            Exception(f"{_SENTINEL_DRIVER_EXCEPTION} {_SENTINEL_DSN}")
        )
    )

    with pytest.raises(Exception) as excinfo:
        await check_postgres_connectivity(cast(async_sessionmaker[AsyncSession], factory))
    assert _SENTINEL_DRIVER_EXCEPTION in str(excinfo.value)


# --- Optional/recommended-only real-Postgres confirmation --------------------


async def test_ready_against_a_genuinely_running_postgres_database_returns_200_ready(
    migrated_database: MigratedDatabase,
) -> None:
    """Not required for correctness-proof purposes -- the fake-based tests
    above already prove the route's actual branching logic -- this is an
    additional real-network confirmation that a genuinely running,
    freshly-migrated Postgres database is reported ready."""
    app = create_app(session_factory=migrated_database.session_factory)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
