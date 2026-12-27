"""Full-server-lifetime tests for the Phase 13 MCP adapter (Task 13D.2;
ADR-0020 D12, D13, D15, D19).

Unlike ``tests/unit/mcp/test_server_lifecycle.py`` (which calls
``build_runtime()``/``McpRuntime.shutdown()`` directly), every lifetime test
here drives the REAL ``app.mcp.server.run_server()`` end to end:
``build_runtime()`` -> ``mcp.server.started`` -> ``serve_stdio()`` (the real
``create_server()`` + ``Server.run``) -> a sequence of real MCP requests ->
peer disconnect -> ``McpRuntime.shutdown()`` -> ``mcp.server.stopped``.

Only the external transport constructor is replaced:
``app.mcp.server.stdio_server`` is patched to yield the server side of the
installed SDK's supported in-memory transport
(``mcp.shared.memory.create_client_server_memory_streams``), and a real
``ClientSession`` drives the client side. Closing the client's write stream
is the in-memory equivalent of EOF on stdin.

Postgres mode additionally observes (never re-implements) the actual
construction boundary ``build_runtime()`` uses:
``app.mcp.server.build_async_engine`` is wrapped to count calls while still
building a REAL ``AsyncEngine`` from the configured DSN (never connected);
``app.mcp.server.build_session_factory`` is wrapped to count calls and
return a ``FakeSessionFactory`` so tool calls exercise the real UoWs/
repositories without a database; ``AsyncEngine.dispose`` is wrapped to count
disposals (still disposing the real engine).
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import anyio
import mcp_types as types
import pytest
from mcp.client.session import ClientSession
from mcp.shared.memory import create_client_server_memory_streams
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.db import engine as db_engine_module
from app.db.engine import build_async_engine
from app.mcp import server as mcp_server
from app.mcp.server import McpRuntime, run_server
from tests.mcp.conftest import (
    EXPECTED_TOOL_NAMES,
    FakeDatabase,
    FakeSessionFactory,
    UnitOfWorkTracker,
    build_fake_postgres_runtime,
    call_tool,
    error_body,
)
from tests.unit.schemas.factories import make_assessment

_LIFETIME_TIMEOUT_SECONDS = 30.0
_DSN_PASSWORD_SENTINEL = "SECRET_SENTINEL_LIFECYCLE_PW"
_FAKE_DSN = f"postgresql+asyncpg://synthetic_user:{_DSN_PASSWORD_SENTINEL}@127.0.0.1:1/synthetic_db"


class _LifecycleEvents(logging.Handler):
    """Records the order of ``mcp.server.*`` events relative to disposal."""

    def __init__(self, timeline: list[str]) -> None:
        super().__init__(level=logging.DEBUG)
        self._timeline = timeline

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if message.startswith("mcp."):
            self._timeline.append(message)


@pytest.fixture
def timeline() -> Iterator[list[str]]:
    events: list[str] = []
    handler = _LifecycleEvents(events)
    mcp_logger = logging.getLogger("app.mcp")
    app_logger = logging.getLogger("app")
    previous_level = app_logger.level
    app_logger.setLevel(logging.INFO)
    mcp_logger.addHandler(handler)
    try:
        yield events
    finally:
        mcp_logger.removeHandler(handler)
        app_logger.setLevel(previous_level)


async def _run_full_server_lifetime[T](
    monkeypatch: pytest.MonkeyPatch, body: Callable[[ClientSession], Awaitable[T]]
) -> T:
    """Runs the real ``run_server()`` to completion around ``body``."""

    async def _run() -> T:
        async with create_client_server_memory_streams() as (client_streams, server_streams):

            @asynccontextmanager
            async def _memory_stdio_server() -> AsyncIterator[Any]:
                yield server_streams

            monkeypatch.setattr(mcp_server, "stdio_server", _memory_stdio_server)
            client_read, client_write = client_streams
            server_exited = anyio.Event()

            async def _serve() -> None:
                try:
                    await run_server()
                finally:
                    server_exited.set()

            async with anyio.create_task_group() as task_group:
                task_group.start_soon(_serve)
                async with ClientSession(
                    client_read, client_write, read_timeout_seconds=_LIFETIME_TIMEOUT_SECONDS
                ) as session:
                    init = await session.initialize()
                    assert init.server_info.name == "human-in-the-loop-threat-intelligence-mcp"
                    value = await body(session)
                # Peer disconnect: the in-memory equivalent of EOF on stdin.
                await client_write.aclose()
                await server_exited.wait()
        return value

    return await asyncio.wait_for(_run(), timeout=_LIFETIME_TIMEOUT_SECONDS)


def _forbid(name: str) -> Callable[..., Any]:
    def _raise(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"{name} must never be called in memory mode")

    return _raise


# --- N. memory lifetime --------------------------------------------------------------


async def test_memory_server_lifetime_never_builds_or_disposes_an_engine(
    monkeypatch: pytest.MonkeyPatch, timeline: list[str]
) -> None:
    monkeypatch.setenv("REPOSITORY_BACKEND", "memory")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(mcp_server, "build_async_engine", _forbid("build_async_engine"))
    monkeypatch.setattr(mcp_server, "build_session_factory", _forbid("build_session_factory"))
    monkeypatch.setattr(db_engine_module, "create_async_engine", _forbid("create_async_engine"))
    disposed: list[object] = []
    original_dispose = AsyncEngine.dispose

    async def _counting_dispose(self: AsyncEngine, close: bool = True) -> None:
        disposed.append(self)
        await original_dispose(self, close)

    monkeypatch.setattr(AsyncEngine, "dispose", _counting_dispose)

    async def _body(session: ClientSession) -> list[types.CallToolResult]:
        tools = await session.list_tools()
        assert {tool.name for tool in tools.tools} == EXPECTED_TOOL_NAMES
        return [
            await session.call_tool("get_system_readiness", {}),
            await session.call_tool("list_assessments", {}),
            await session.call_tool("get_assessment", {"assessment_id": str(uuid4())}),
            await session.call_tool("get_audit_history", {"assessment_id": str(uuid4())}),
        ]

    readiness, listing, missing, audit = await _run_full_server_lifetime(monkeypatch, _body)

    assert readiness.structured_content == {"status": "ready"}
    assert listing.structured_content == {"items": []}
    assert error_body(missing)["code"] == "record_not_found"
    assert audit.structured_content == {"items": []}
    assert disposed == []
    assert timeline == [
        "mcp.server.started",
        *["mcp.tool.completed"] * 4,
        "mcp.server.stopped",
    ]


# --- O. postgres lifetime: engine/factory once, disposed once ------------------------


async def test_postgres_server_lifetime_builds_engine_and_factory_once_and_disposes_once(
    monkeypatch: pytest.MonkeyPatch, timeline: list[str], uow_tracker: UnitOfWorkTracker
) -> None:
    monkeypatch.setenv("REPOSITORY_BACKEND", "postgres")
    monkeypatch.setenv("DATABASE_URL", _FAKE_DSN)

    database = FakeDatabase()
    seeded = make_assessment(narrative="Synthetic lifecycle narrative.")
    database.add_assessment(seeded)
    fake_factory = FakeSessionFactory(database)

    engines_built: list[AsyncEngine] = []
    factories_built: list[tuple[AsyncEngine, FakeSessionFactory]] = []
    create_engine_calls: list[str] = []
    disposed: list[AsyncEngine] = []

    original_dispose = AsyncEngine.dispose

    def _counting_create_async_engine(url: Any, **kwargs: Any) -> AsyncEngine:
        create_engine_calls.append(str(url))
        return create_async_engine(url, **kwargs)

    def _counting_build_async_engine(database_url: str) -> AsyncEngine:
        engine = build_async_engine(database_url)
        engines_built.append(engine)
        timeline.append("engine.built")
        return engine

    def _counting_build_session_factory(
        engine: AsyncEngine,
    ) -> async_sessionmaker[AsyncSession]:
        factories_built.append((engine, fake_factory))
        timeline.append("session_factory.built")
        return fake_factory.as_session_factory()

    async def _counting_dispose(self: AsyncEngine, close: bool = True) -> None:
        disposed.append(self)
        timeline.append("engine.disposed")
        await original_dispose(self, close)

    monkeypatch.setattr(db_engine_module, "create_async_engine", _counting_create_async_engine)
    monkeypatch.setattr(mcp_server, "build_async_engine", _counting_build_async_engine)
    monkeypatch.setattr(mcp_server, "build_session_factory", _counting_build_session_factory)
    monkeypatch.setattr(AsyncEngine, "dispose", _counting_dispose)

    async def _body(session: ClientSession) -> dict[str, types.CallToolResult]:
        tools = await session.list_tools()
        assert {tool.name for tool in tools.tools} == EXPECTED_TOOL_NAMES
        assessment_id = str(seeded.assessment_id)
        return {
            "readiness": await session.call_tool("get_system_readiness", {}),
            "assessment": await session.call_tool(
                "get_assessment", {"assessment_id": assessment_id}
            ),
            "listing": await session.call_tool("list_assessments", {}),
            "packet_1": await session.call_tool(
                "get_review_packet", {"assessment_id": assessment_id}
            ),
            "packet_2": await session.call_tool(
                "get_review_packet", {"assessment_id": assessment_id}
            ),
            "disposition": await session.call_tool(
                "get_human_review_disposition", {"assessment_id": assessment_id}
            ),
            "audit": await session.call_tool("get_audit_history", {"assessment_id": assessment_id}),
        }

    results = await _run_full_server_lifetime(monkeypatch, _body)

    # Tool results went through the real UoWs/repositories on the one factory.
    assert results["readiness"].structured_content == {"status": "ready"}
    assessment_body = results["assessment"].structured_content
    assert isinstance(assessment_body, dict)
    assert assessment_body["assessment_id"] == str(seeded.assessment_id)
    listing_body = results["listing"].structured_content
    assert isinstance(listing_body, dict)
    assert [item["assessment_id"] for item in listing_body["items"]] == [str(seeded.assessment_id)]
    for key in ("packet_1", "packet_2"):
        assert error_body(results[key])["code"] == "record_not_found"
    assert results["disposition"].structured_content == {"items": []}
    assert results["audit"].structured_content == {"items": []}

    # Exactly one engine, one session factory, one disposal -- over the whole lifetime.
    assert len(create_engine_calls) == 1
    assert len(engines_built) == 1
    assert len(factories_built) == 1
    assert factories_built[0][0] is engines_built[0]
    assert disposed == engines_built

    # readiness(1) + get_assessment(1) + list(1) + packet(3) x2 + disposition(1) + audit(1)
    assert len(fake_factory.sessions) == 11
    assert all(
        session.close_count == 1 and not session.is_open for session in fake_factory.sessions
    )
    assert len({id(entry.uow) for entry in uow_tracker.entries}) == 10  # readiness uses no UoW

    # Construction precedes "started"; disposal completes before "stopped".
    assert timeline == [
        "engine.built",
        "session_factory.built",
        "mcp.server.started",
        *["mcp.tool.completed"] * 7,
        "engine.disposed",
        "mcp.server.stopped",
    ]


# --- P. session/UoW lifetime -----------------------------------------------------------


async def test_two_sequential_get_review_packet_calls_use_six_fresh_sessions_and_uows(
    uow_tracker: UnitOfWorkTracker,
) -> None:
    factory = FakeSessionFactory()
    runtime = build_fake_postgres_runtime(factory)
    assessment_id = str(uuid4())

    first = await call_tool(runtime, "get_review_packet", {"assessment_id": assessment_id})
    after_first = list(factory.sessions)
    assert len(after_first) == 3
    assert all(not session.is_open for session in after_first)  # none left open between calls

    second = await call_tool(runtime, "get_review_packet", {"assessment_id": assessment_id})

    assert error_body(first) == error_body(second)
    sessions = factory.sessions
    assert len(sessions) == 6
    assert len({id(session) for session in sessions}) == 6
    assert set(map(id, sessions[3:])).isdisjoint(map(id, after_first))
    for session in sessions:
        assert (session.begin_count, session.close_count) == (1, 1)
        assert session.is_open is False
    entries = uow_tracker.entries
    assert len(entries) == 6
    assert len({id(entry.uow) for entry in entries}) == 6
    assert [entry.kind for entry in entries] == ["base", "retrieval", "analyst"] * 2
    assert [id(entry.session) for entry in entries] == [id(session) for session in sessions]


async def test_concurrent_get_review_packet_calls_each_own_only_their_three_sibling_contexts(
    uow_tracker: UnitOfWorkTracker,
) -> None:
    factory = FakeSessionFactory()
    runtime = build_fake_postgres_runtime(factory)

    await asyncio.gather(
        call_tool(runtime, "get_review_packet", {"assessment_id": str(uuid4())}),
        call_tool(runtime, "get_review_packet", {"assessment_id": str(uuid4())}),
    )

    by_task: dict[int, list[Any]] = {}
    for entry in uow_tracker.entries:
        by_task.setdefault(id(entry.task), []).append(entry)
    assert len(by_task) == 2
    for entries in by_task.values():
        assert sorted(entry.kind for entry in entries) == ["analyst", "base", "retrieval"]
        assert {id(entry.session.creator_task) for entry in entries} == {id(entries[0].task)}
    assert len({id(entry.session) for entry in uow_tracker.entries}) == 6


def test_mcp_runtime_fields_are_pinned_to_the_approved_process_lifetime_set() -> None:
    """A future process-lifetime mutable session/UoW field (e.g. a cached
    ``AsyncSession`` or unit of work shared across tool calls) cannot be
    added silently: the complete field set and each field's declared type
    are pinned here."""
    fields = {field.name: field.type for field in dataclasses.fields(McpRuntime)}
    assert fields == {
        "backend": "RepositoryBackend",
        "memory_bundle": "InMemoryRepositoryBundle | None",
        "engine": "AsyncEngine | None",
        "session_factory": "async_sessionmaker[AsyncSession] | None",
        "memory_retrieval_bundle": "InMemoryRetrievalRepositoryBundle | None",
        "memory_analyst_bundle": "InMemoryAnalystRepositoryBundle | None",
    }
    for declared in fields.values():
        assert isinstance(declared, str)
        assert "UnitOfWork" not in declared
        assert "AsyncSession |" not in declared and declared != "AsyncSession"
