"""Shared test-support infrastructure for the Phase 13 Task 13D.2 MCP
runtime/integration hardening suite (ADR-0020 D12-D16, D19).

Test-only. Nothing here is imported by, or wired into, production code --
every double below is constructed by a test and handed to the REAL
production dispatch path (``app.mcp.server._handle_call_tool``/
``create_server``/``run_server``) exactly the way ``build_runtime()``'s own
output would be.

What lives here, and why:

- ``Rendezvous`` -- a one-shot, count-based async barrier. The first
  ``parties`` callers of ``arrive()`` all suspend until the last of them
  arrives; only then are all released together. This is what gives the
  concurrency tests *deterministic* overlap: in-memory repository reads
  never await anything, so a bare ``asyncio.gather`` over them would simply
  run each call to completion in turn and prove nothing about concurrent
  isolation. Every wait is bounded by ``asyncio.wait_for`` -- if fewer than
  ``parties`` callers ever arrive the barrier raises ``TimeoutError`` (which
  the dispatcher turns into a visible ``internal_error``), and
  ``assert_full_overlap()`` then fails the test outright. No ``sleep`` is
  used for synchronization anywhere.
- ``Gated*Repository`` -- in-memory repository subclasses (or, for the
  review-packet repository, a hand-rolled Protocol implementation) whose
  READ methods first ``arrive()`` at a shared ``Rendezvous`` and then
  delegate to the real in-memory behavior.
- ``FakeSession``/``FakeSessionFactory``/``FakeDatabase`` -- a stand-in for
  ``async_sessionmaker[AsyncSession]`` that is sufficient for the REAL
  production unit-of-work classes (``PostgresUnitOfWork``,
  ``RetrievalPostgresUnitOfWork``, ``AnalystPostgresUnitOfWork``) and the
  REAL ``Postgres*Repository`` classes to run unmodified on top of it:
  ``begin``/``execute``/``commit``/``rollback``/``close``, async-context
  behavior (``app.db.readiness``'s ``async with session_factory()``), and a
  result object exposing ``mappings().all()``/``mappings().one_or_none()``/
  ``one_or_none()``/``all()``. Each session records its creator task, its
  open/closed state, and its begin/execute/commit/rollback/close counts.
  ``begin()`` NEVER pauses at a rendezvous -- only ``execute()`` (the one
  explicit read operation) does, so session construction stays
  scheduling-order independent and overlap is forced only where a read
  actually happens. Only the ``assessments`` table is backed by data
  (rows produced by the production ``assessment_to_row`` mapper, read back
  by the production ``row_to_assessment`` mapper); every other table reads
  as empty.
- ``UnitOfWorkTracker``/``uow_tracker`` -- records every production UoW
  instance that ``app.mcp.server`` opens (via thin subclasses of the real
  UoW classes, monkeypatched into ``app.mcp.server``'s namespace only for
  the duration of one test) together with the session it owns.
- ``JsonLogCapture``/``app_json_log_capture`` -- a handler on the ``app``
  logger that formats every record through the REAL ``JsonFormatter`` at
  EMIT time, i.e. inside the emitting task's own ``contextvars`` context.
  (Formatting later -- as ``caplog.text`` does -- would read the ambient
  correlation id of whichever task happens to format, not the emitter's.)
- Real-subprocess stdio helpers (``run_stdio_session``) shared by the
  memory stdio E2E suite, the unreachable-Postgres runtime test, and
  ``backend/tests/db/test_mcp_stdio_postgres_e2e.py``.
"""

from __future__ import annotations

import asyncio
import builtins
import contextlib
import json
import logging
import sys
import tempfile
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace, TracebackType
from typing import Any, Literal, Protocol, cast
from unittest.mock import patch
from uuid import UUID

import anyio
import mcp.client.stdio as mcp_stdio
import mcp_types as types
import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.shared.memory import create_client_server_memory_streams
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import TextClause

from app.adapters.memory import (
    InMemoryAssessmentRepository,
    InMemoryAuditRepository,
    InMemoryReviewRepository,
    build_in_memory_repository_bundle,
)
from app.adapters.memory_analyst import build_in_memory_analyst_repository_bundle
from app.adapters.memory_retrieval import build_in_memory_retrieval_repository_bundle
from app.adapters.postgres.analyst_unit_of_work import (
    AnalystPostgresRepositoryBundle,
    AnalystPostgresUnitOfWork,
)
from app.adapters.postgres.mappers import assessment_to_row
from app.adapters.postgres.retrieval_unit_of_work import (
    RetrievalPostgresRepositoryBundle,
    RetrievalPostgresUnitOfWork,
)
from app.adapters.postgres.unit_of_work import PostgresRepositoryBundle, PostgresUnitOfWork
from app.mcp import server as mcp_server
from app.mcp.server import McpRuntime, create_server
from app.observability.logging import JsonFormatter
from app.repositories.errors import RecordNotFoundError
from app.schemas.assessment import Assessment
from app.schemas.audit import AuditEvent
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.schemas.review import HumanReview

BACKEND_DIR = Path(__file__).resolve().parents[2]

RENDEZVOUS_TIMEOUT_SECONDS = 10.0

EXPECTED_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "get_system_readiness",
        "get_assessment",
        "list_assessments",
        "get_review_packet",
        "get_human_review_disposition",
        "get_audit_history",
    }
)

INTERNAL_ERROR_BODY: dict[str, str] = {
    "code": "internal_error",
    "message": "An internal error occurred while processing this tool call.",
}
"""The exact approved catch-all ``internal_error`` shape (ADR-0020 D16),
pinned here as a literal rather than imported from ``app.mcp.server`` so a
silent change to the production constant fails these tests."""

VALIDATION_ERROR_BODY: dict[str, str] = {
    "code": "validation_error",
    "message": "Request validation failed.",
}

READINESS_ARGUMENTS_ERROR_BODY: dict[str, str] = {
    "code": "validation_error",
    "message": "get_system_readiness accepts no arguments.",
}

UNKNOWN_TOOL_BODY: dict[str, str] = {"code": "unknown_tool", "message": "Unknown tool."}

MCP_EVENT_VOCABULARY: frozenset[str] = frozenset(
    {"mcp.server.started", "mcp.server.stopped", "mcp.tool.completed"}
)

BASE_LOG_KEYS: frozenset[str] = frozenset({"timestamp", "level", "logger", "event", "component"})
TOOL_COMPLETED_LOG_KEYS: frozenset[str] = BASE_LOG_KEYS | {"tool_call_id"}


# =====================================================================
# Deterministic overlap
# =====================================================================


class Rendezvous:
    """One-shot, count-based async barrier (see module docstring).

    ``waiting_at_release`` records how many callers were simultaneously
    suspended inside ``arrive()`` at the instant the barrier opened -- equal
    to ``parties`` only if every party genuinely overlapped.
    """

    def __init__(
        self,
        parties: int,
        *,
        timeout_seconds: float = RENDEZVOUS_TIMEOUT_SECONDS,
        on_release: Callable[[], None] | None = None,
    ) -> None:
        if parties < 1:
            raise ValueError("parties must be >= 1")
        self.parties = parties
        self._on_release = on_release
        self._timeout_seconds = timeout_seconds
        self._released = asyncio.Event()
        self._waiting = 0
        self.arrived_tasks: list[asyncio.Task[Any] | None] = []
        self.waiting_at_release: int | None = None
        self.timed_out = False

    @property
    def released(self) -> bool:
        return self._released.is_set()

    async def arrive(self) -> None:
        if self._released.is_set():
            # One-shot: once open, later reads (e.g. a call's second
            # repository read) pass straight through.
            return
        self.arrived_tasks.append(asyncio.current_task())
        self._waiting += 1
        try:
            if len(self.arrived_tasks) >= self.parties:
                self.waiting_at_release = self._waiting
                if self._on_release is not None:
                    # Runs while every party is still suspended: a snapshot
                    # of state that is only observable mid-overlap.
                    self._on_release()
                self._released.set()
            try:
                await asyncio.wait_for(self._released.wait(), timeout=self._timeout_seconds)
            except TimeoutError:
                self.timed_out = True
                raise
        finally:
            self._waiting -= 1

    def assert_full_overlap(self) -> None:
        assert not self.timed_out, "rendezvous timed out: not every party arrived"
        assert self.released, "rendezvous never released"
        assert self.waiting_at_release == self.parties, (
            f"only {self.waiting_at_release} of {self.parties} parties overlapped"
        )
        distinct_tasks = {id(task) for task in self.arrived_tasks[: self.parties]}
        assert len(distinct_tasks) == self.parties, "parties must be distinct tasks"


# =====================================================================
# Gated in-memory repositories (real in-memory behavior after the gate)
# =====================================================================


class GatedAssessmentRepository(InMemoryAssessmentRepository):
    def __init__(self, gate: Rendezvous, failures: dict[UUID, Exception] | None = None) -> None:
        super().__init__()
        self.gate = gate
        self.failures: dict[UUID, Exception] = failures if failures is not None else {}
        self.probe: Callable[[], None] | None = None

    async def get(self, assessment_id: UUID) -> Assessment:
        if self.probe is not None:
            self.probe()
        await self.gate.arrive()
        if self.probe is not None:
            self.probe()
        failure = self.failures.get(assessment_id)
        if failure is not None:
            raise failure
        return await super().get(assessment_id)

    async def list(self) -> builtins.list[Assessment]:
        await self.gate.arrive()
        return await super().list()


class GatedReviewRepository(InMemoryReviewRepository):
    def __init__(self, gate: Rendezvous) -> None:
        super().__init__()
        self.gate = gate

    async def list_for_assessment(self, assessment_id: UUID) -> list[HumanReview]:
        await self.gate.arrive()
        return await super().list_for_assessment(assessment_id)


class GatedAuditRepository(InMemoryAuditRepository):
    def __init__(self, gate: Rendezvous) -> None:
        super().__init__()
        self.gate = gate

    async def list_for_subject(self, subject_id: UUID) -> list[AuditEvent]:
        await self.gate.arrive()
        return await super().list_for_subject(subject_id)


PacketAggregate = tuple[
    HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
]


class GatedHumanReviewPacketRepository:
    """Hand-rolled ``HumanReviewPacketRepository`` (same precedent as
    ``tests/unit/mcp/test_get_review_packet.py``'s ``_StubHumanReviewPackets``)
    keyed by assessment id, gated on the read ``get_for_assessment`` uses."""

    def __init__(self, gate: Rendezvous) -> None:
        self.gate = gate
        self._by_assessment: dict[UUID, PacketAggregate] = {}
        self._by_packet: dict[UUID, PacketAggregate] = {}

    async def add(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
    ) -> None:
        assert packet.assessment_id is not None
        aggregate = (packet, list(claims), list(citations), list(links))
        self._by_assessment[packet.assessment_id] = aggregate
        self._by_packet[packet.packet_id] = aggregate

    async def get(self, packet_id: UUID) -> PacketAggregate:
        try:
            return self._by_packet[packet_id]
        except KeyError:
            raise RecordNotFoundError(f"HumanReviewPacket {packet_id} not found.") from None

    async def get_for_assessment(self, assessment_id: UUID) -> PacketAggregate:
        await self.gate.arrive()
        try:
            return self._by_assessment[assessment_id]
        except KeyError:
            raise RecordNotFoundError(
                f"HumanReviewPacket for assessment {assessment_id} not found."
            ) from None


@dataclass(frozen=True)
class GatedMemoryRuntime:
    runtime: McpRuntime
    gate: Rendezvous
    assessments: GatedAssessmentRepository
    reviews: GatedReviewRepository
    audit: GatedAuditRepository
    packets: GatedHumanReviewPacketRepository


def build_gated_memory_runtime(gate: Rendezvous) -> GatedMemoryRuntime:
    """A memory-mode ``McpRuntime`` shaped exactly like ``build_runtime()``'s
    memory output, except that the read paths the six tools use are gated."""
    assessments = GatedAssessmentRepository(gate)
    reviews = GatedReviewRepository(gate)
    audit = GatedAuditRepository(gate)
    packets = GatedHumanReviewPacketRepository(gate)
    base = replace(
        build_in_memory_repository_bundle(), assessments=assessments, reviews=reviews, audit=audit
    )
    retrieval = replace(build_in_memory_retrieval_repository_bundle(), human_review_packets=packets)
    runtime = McpRuntime(
        backend="memory",
        memory_bundle=base,
        engine=None,
        session_factory=None,
        memory_retrieval_bundle=retrieval,
        memory_analyst_bundle=build_in_memory_analyst_repository_bundle(),
    )
    return GatedMemoryRuntime(
        runtime=runtime,
        gate=gate,
        assessments=assessments,
        reviews=reviews,
        audit=audit,
        packets=packets,
    )


# =====================================================================
# Direct production-dispatch helpers
# =====================================================================


def request_context(runtime: McpRuntime) -> Any:
    """Minimal duck-typed ``ServerRequestContext`` -- ``_handle_call_tool``
    reads only ``.lifespan_context`` (same precedent as
    ``tests/unit/mcp/test_tool_call_completed_event.py``)."""
    return SimpleNamespace(lifespan_context=runtime)


async def call_tool(
    runtime: McpRuntime, name: str, arguments: dict[str, Any] | None = None
) -> types.CallToolResult:
    """Drives the REAL ``_handle_call_tool`` boundary (tool_call_id
    generation, catch-all ``internal_error`` mapping, completion logging)."""
    params = types.CallToolRequestParams(name=name, arguments=arguments)
    return await mcp_server._handle_call_tool(request_context(runtime), params)


def result_text(result: types.CallToolResult) -> str:
    return "".join(block.text for block in result.content if isinstance(block, types.TextContent))


def error_body(result: types.CallToolResult) -> dict[str, Any]:
    assert result.is_error is True
    assert result.structured_content is None
    assert len(result.content) == 1
    body = json.loads(result_text(result))
    assert isinstance(body, dict)
    assert set(body) == {"code", "message"}
    return body


# =====================================================================
# Real SDK Server over the SDK's in-memory transport
# =====================================================================

SDK_MEMORY_TIMEOUT_SECONDS = 30.0


async def run_with_sdk_client[T](
    runtime: McpRuntime, body: Callable[[ClientSession], Awaitable[T]]
) -> T:
    """Runs the REAL ``create_server(runtime)`` MCP ``Server`` over the
    installed SDK's supported in-memory transport
    (``mcp.shared.memory.create_client_server_memory_streams``) and drives it
    with a real ``ClientSession``. No subprocess, no stdin/stdout."""
    server = create_server(runtime)

    async def _run() -> T:
        async with create_client_server_memory_streams() as (client_streams, server_streams):
            client_read, client_write = client_streams
            server_read, server_write = server_streams
            async with anyio.create_task_group() as task_group:
                task_group.start_soon(
                    server.run, server_read, server_write, server.create_initialization_options()
                )
                async with ClientSession(
                    client_read, client_write, read_timeout_seconds=SDK_MEMORY_TIMEOUT_SECONDS
                ) as session:
                    await session.initialize()
                    value = await body(session)
                task_group.cancel_scope.cancel()
        return value

    return await asyncio.wait_for(_run(), timeout=SDK_MEMORY_TIMEOUT_SECONDS)


# =====================================================================
# Fake Postgres session layer (drives the REAL UoWs/repositories)
# =====================================================================

FailurePoint = Literal["factory", "begin", "execute", "commit", "rollback", "close"]


class FakeSessionMisuseError(AssertionError):
    """Raised if production code ever uses a session after closing it."""


class FakeMappingResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def all(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def one_or_none(self) -> dict[str, Any] | None:
        assert len(self._rows) <= 1, "one_or_none() over more than one row"
        return self._rows[0] if self._rows else None

    def first(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None


class FakeResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def mappings(self) -> FakeMappingResult:
        return FakeMappingResult(self._rows)

    def all(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def one_or_none(self) -> dict[str, Any] | None:
        return FakeMappingResult(self._rows).one_or_none()

    def scalar(self) -> Any:
        return next(iter(self._rows[0].values())) if self._rows else None


@dataclass
class FakeDatabase:
    """Backing store + behavior switches shared by every ``FakeSession`` one
    ``FakeSessionFactory`` produces."""

    assessment_rows: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    gate: Rendezvous | None = None
    failure_point: FailurePoint | None = None
    failure: Exception | None = None

    def add_assessment(self, assessment: Assessment) -> None:
        self.assessment_rows[assessment.assessment_id] = assessment_to_row(assessment)

    def maybe_fail(self, point: FailurePoint) -> None:
        if self.failure_point == point and self.failure is not None:
            raise self.failure

    def rows_for(self, statement: Any) -> list[dict[str, Any]]:
        if isinstance(statement, TextClause):
            # app.db.readiness's static, parameterless connectivity probe.
            return [{"probe": 1}]
        table_names = {getattr(item, "name", None) for item in statement.get_final_froms()}
        if "assessments" not in table_names:
            return []
        uuid_params = {
            value for value in statement.compile().params.values() if isinstance(value, UUID)
        }
        rows = sorted(
            self.assessment_rows.values(),
            key=lambda row: (row["generated_at"], row["assessment_id"]),
        )
        if uuid_params:
            rows = [row for row in rows if row["assessment_id"] in uuid_params]
        return [dict(row) for row in rows]


class FakeSession:
    def __init__(self, database: FakeDatabase, serial: int) -> None:
        self.database = database
        self.serial = serial
        self.creator_task: asyncio.Task[Any] | None = asyncio.current_task()
        self.is_open = True
        self.begin_count = 0
        self.execute_count = 0
        self.commit_count = 0
        self.rollback_count = 0
        self.close_count = 0

    def _require_open(self, operation: str) -> None:
        if not self.is_open:
            raise FakeSessionMisuseError(f"{operation}() on a closed session")

    async def begin(self) -> None:
        # Deliberately NEVER awaits the rendezvous (see module docstring).
        self._require_open("begin")
        self.begin_count += 1
        self.database.maybe_fail("begin")

    async def execute(self, statement: Any, params: Any = None) -> FakeResult:
        self._require_open("execute")
        self.execute_count += 1
        if self.database.gate is not None:
            await self.database.gate.arrive()
        self.database.maybe_fail("execute")
        return FakeResult(self.database.rows_for(statement))

    async def commit(self) -> None:
        self._require_open("commit")
        self.commit_count += 1
        self.database.maybe_fail("commit")

    async def rollback(self) -> None:
        self._require_open("rollback")
        self.rollback_count += 1
        self.database.maybe_fail("rollback")

    async def close(self) -> None:
        self.close_count += 1
        self.is_open = False
        self.database.maybe_fail("close")

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.close()


class FakeSessionFactory:
    """Callable stand-in for ``async_sessionmaker[AsyncSession]``."""

    def __init__(self, database: FakeDatabase | None = None) -> None:
        self.database = database if database is not None else FakeDatabase()
        self.sessions: list[FakeSession] = []

    def __call__(self) -> FakeSession:
        self.database.maybe_fail("factory")
        session = FakeSession(self.database, serial=len(self.sessions))
        self.sessions.append(session)
        return session

    def as_session_factory(self) -> async_sessionmaker[AsyncSession]:
        return cast("async_sessionmaker[AsyncSession]", self)


def build_fake_postgres_runtime(factory: FakeSessionFactory) -> McpRuntime:
    """A postgres-mode ``McpRuntime`` shaped exactly like ``build_runtime()``'s
    postgres output, with the fake factory in place of a real one (no engine
    is needed: nothing in tool dispatch touches ``runtime.engine``)."""
    return McpRuntime(
        backend="postgres",
        memory_bundle=None,
        engine=None,
        session_factory=factory.as_session_factory(),
    )


# =====================================================================
# Unit-of-work tracking (real UoW classes, observed)
# =====================================================================

UowKind = Literal["base", "retrieval", "analyst"]


@dataclass(frozen=True)
class TrackedUnitOfWork:
    kind: UowKind
    uow: object
    session: FakeSession
    task: asyncio.Task[Any] | None


@dataclass
class UnitOfWorkTracker:
    entries: list[TrackedUnitOfWork] = field(default_factory=list)

    def record(self, kind: UowKind, uow: object, session: object) -> None:
        assert isinstance(session, FakeSession)
        self.entries.append(TrackedUnitOfWork(kind, uow, session, asyncio.current_task()))


@pytest.fixture
def uow_tracker(monkeypatch: pytest.MonkeyPatch) -> UnitOfWorkTracker:
    """Replaces the three UoW names inside ``app.mcp.server`` (only) with
    thin subclasses of the REAL production classes that record each entered
    instance and its session; all transactional behavior is inherited."""
    tracker = UnitOfWorkTracker()

    class _TrackedPostgresUnitOfWork(PostgresUnitOfWork):
        async def __aenter__(self) -> PostgresRepositoryBundle:
            bundle = await super().__aenter__()
            tracker.record("base", self, self._session)
            return bundle

    class _TrackedRetrievalPostgresUnitOfWork(RetrievalPostgresUnitOfWork):
        async def __aenter__(self) -> RetrievalPostgresRepositoryBundle:
            bundle = await super().__aenter__()
            tracker.record("retrieval", self, self._session)
            return bundle

    class _TrackedAnalystPostgresUnitOfWork(AnalystPostgresUnitOfWork):
        async def __aenter__(self) -> AnalystPostgresRepositoryBundle:
            bundle = await super().__aenter__()
            tracker.record("analyst", self, self._session)
            return bundle

    monkeypatch.setattr(mcp_server, "PostgresUnitOfWork", _TrackedPostgresUnitOfWork)
    monkeypatch.setattr(
        mcp_server, "RetrievalPostgresUnitOfWork", _TrackedRetrievalPostgresUnitOfWork
    )
    monkeypatch.setattr(mcp_server, "AnalystPostgresUnitOfWork", _TrackedAnalystPostgresUnitOfWork)
    return tracker


# =====================================================================
# Structured-log capture (formatted at emit time)
# =====================================================================


class JsonLogCapture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.setFormatter(JsonFormatter())
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))

    def records(self) -> list[dict[str, Any]]:
        parsed = [json.loads(line) for line in self.lines]
        assert all(isinstance(item, dict) for item in parsed)
        return parsed

    def events(self, event: str) -> list[dict[str, Any]]:
        return [record for record in self.records() if record["event"] == event]


@pytest.fixture
def app_json_log_capture() -> Iterator[JsonLogCapture]:
    app_logger = logging.getLogger("app")
    previous_level = app_logger.level
    handler = JsonLogCapture()
    app_logger.addHandler(handler)
    app_logger.setLevel(logging.DEBUG)
    try:
        yield handler
    finally:
        app_logger.removeHandler(handler)
        app_logger.setLevel(previous_level)


@pytest.fixture
def restore_app_logger_level() -> Iterator[None]:
    """For tests that call the real ``configure_logging()`` (which sets the
    process-global ``app`` logger level): restore it afterwards."""
    app_logger = logging.getLogger("app")
    previous_level = app_logger.level
    try:
        yield
    finally:
        app_logger.setLevel(previous_level)


def assert_uuid4(value: object) -> None:
    assert isinstance(value, str)
    assert str(UUID(value, version=4)) == value
    assert UUID(value).version == 4


# =====================================================================
# Real-subprocess stdio helpers (Windows-safe; reuse test_stdio_smoke's design)
# =====================================================================

STDIO_OVERALL_TIMEOUT_SECONDS = 60.0
STDIO_READ_TIMEOUT_SECONDS = 20.0
_REAP_TIMEOUT_SECONDS = 10.0


class _ServerProcess(Protocol):
    @property
    def returncode(self) -> int | None: ...

    def terminate(self) -> None: ...

    def kill(self) -> None: ...

    async def wait(self) -> int: ...


@dataclass(frozen=True)
class StdioOutcome[T]:
    value: T
    stderr_text: str
    returncode: int | None
    process_count: int


def stdio_server_parameters(env: dict[str, str]) -> StdioServerParameters:
    """``env`` is merged by the SDK over ``get_default_environment()`` only
    (PATH/SYSTEMROOT/TEMP/...) -- never the developer's full environment --
    so ``DATABASE_URL``/``LOG_LEVEL``/``REPOSITORY_BACKEND`` reach the child
    only when a test sets them explicitly here."""
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "scripts.run_mcp_server"],
        cwd=str(BACKEND_DIR),
        env=env,
    )


async def _reap(processes: list[_ServerProcess]) -> None:
    """Fallback teardown only. ``stdio_client``'s own ``finally`` already
    closes stdin, waits, and escalates to a process-tree kill; this runs
    after it and only acts on a process that is somehow still alive:
    terminate -> bounded wait -> kill (final fallback) -> bounded wait."""
    for process in processes:
        if process.returncode is not None:
            continue
        with contextlib.suppress(ProcessLookupError, OSError):
            process.terminate()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(process.wait(), timeout=_REAP_TIMEOUT_SECONDS)
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError, OSError):
                process.kill()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(process.wait(), timeout=_REAP_TIMEOUT_SECONDS)


async def run_stdio_session[T](
    env: dict[str, str],
    body: Callable[[ClientSession], Awaitable[T]],
    *,
    overall_timeout_seconds: float = STDIO_OVERALL_TIMEOUT_SECONDS,
) -> StdioOutcome[T]:
    """Launches ONE real ``python -m scripts.run_mcp_server`` subprocess via
    the SDK's own ``stdio_client``, runs ``body`` against an initialized
    ``ClientSession``, shuts down cleanly (closing the session/transport
    drives the server's real EOF-on-stdin shutdown), and returns the
    captured stderr plus the reaped process's return code.

    - stderr goes to a ``TemporaryFile`` (no anonymous pipe to fill up);
    - every request is bounded by ``read_timeout_seconds``; the whole run by
      an outer ``asyncio.wait_for``; no sleep-based synchronization;
    - the spawned process object is observed by wrapping the SDK's own
      spawn function (it still spawns exactly as the SDK does) purely so
      the test can assert the process was reaped and read its exit code.
    """
    spawned: list[_ServerProcess] = []
    original_spawn = mcp_stdio._create_platform_compatible_process

    async def _observing_spawn(*args: Any, **kwargs: Any) -> Any:
        process = await original_spawn(*args, **kwargs)
        spawned.append(cast(_ServerProcess, process))
        return process

    async def _session_run(errlog: Any) -> T:
        async with (
            stdio_client(stdio_server_parameters(env), errlog=errlog) as (read, write),
            ClientSession(read, write, read_timeout_seconds=STDIO_READ_TIMEOUT_SECONDS) as session,
        ):
            await session.initialize()
            return await body(session)

    with (
        tempfile.TemporaryFile(mode="w+", encoding="utf-8") as errlog,
        patch.object(mcp_stdio, "_create_platform_compatible_process", _observing_spawn),
    ):
        try:
            value = await asyncio.wait_for(_session_run(errlog), timeout=overall_timeout_seconds)
        finally:
            await _reap(spawned)
        errlog.seek(0)
        stderr_text = errlog.read()

    returncode = spawned[0].returncode if spawned else None
    return StdioOutcome(
        value=value, stderr_text=stderr_text, returncode=returncode, process_count=len(spawned)
    )


def parse_stderr_records(stderr_text: str) -> list[dict[str, Any]]:
    """Every non-empty stderr line must be exactly one JSON object."""
    records: list[dict[str, Any]] = []
    for line in stderr_text.splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        assert isinstance(record, dict), line
        records.append(record)
    return records


def assert_operational_stderr(
    stderr_text: str, *, expected_tool_calls: int, forbidden: tuple[str, ...]
) -> list[dict[str, Any]]:
    """Shared ADR-0020 D14/D15 stderr policy for a full subprocess run."""
    assert "Traceback" not in stderr_text
    for value in forbidden:
        assert value not in stderr_text, f"forbidden value leaked to stderr: {value!r}"
    records = parse_stderr_records(stderr_text)
    for record in records:
        assert record["event"] in MCP_EVENT_VOCABULARY, record
        assert record["component"] == "mcp"
        assert "correlation_id" not in record
        if record["event"] == "mcp.tool.completed":
            assert set(record) == TOOL_COMPLETED_LOG_KEYS
            assert_uuid4(record["tool_call_id"])
        else:
            assert set(record) == BASE_LOG_KEYS
    events = [record["event"] for record in records]
    assert events.count("mcp.server.started") == 1
    assert events.count("mcp.server.stopped") == 1
    assert events[0] == "mcp.server.started"
    assert events[-1] == "mcp.server.stopped"
    completed = [record for record in records if record["event"] == "mcp.tool.completed"]
    assert len(completed) == expected_tool_calls
    tool_call_ids = [record["tool_call_id"] for record in completed]
    assert len(set(tool_call_ids)) == len(tool_call_ids)
    return records
