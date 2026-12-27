"""Focused tests for the ``get_system_readiness`` MCP tool (ADR-0020 D5,
section P/Q).

Exercises ``app.mcp.tools.get_system_readiness`` (the Task 13C-relocated
handler) and ``app.mcp.server._dispatch_tool_call`` directly (no
subprocess) with fake, duck-typed session factories mirroring
``backend/tests/db/test_readiness.py``'s own fixture shapes -- this tool
independently catches a connectivity failure in its own boundary and must
never inherit, or rely on, the HTTP route's sanitization.
"""

from types import TracebackType
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.mcp import tools
from app.mcp.server import McpRuntime, _dispatch_tool_call

_SENTINEL_DB_CREDENTIAL = "SECRET_DB_CREDENTIAL_MUST_NOT_APPEAR"


class _FakeFailingSession:
    async def __aenter__(self) -> "_FakeFailingSession":
        return self

    async def execute(self, statement: object) -> None:
        raise Exception(f"connection failed: {_SENTINEL_DB_CREDENTIAL}")

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        return False


class _FakeSucceedingSession:
    async def __aenter__(self) -> "_FakeSucceedingSession":
        return self

    async def execute(self, statement: object) -> None:
        return None

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        return False


class _FakeSessionFactory:
    def __init__(self, builder: object) -> None:
        self._builder = builder

    def __call__(self) -> object:
        return self._builder()  # type: ignore[operator]


def _memory_runtime() -> McpRuntime:
    from app.adapters.memory import build_in_memory_repository_bundle

    return McpRuntime(
        backend="memory",
        memory_bundle=build_in_memory_repository_bundle(),
        engine=None,
        session_factory=None,
    )


def _postgres_runtime(session_factory: object) -> McpRuntime:
    return McpRuntime(
        backend="postgres",
        memory_bundle=None,
        engine=None,
        session_factory=cast(async_sessionmaker[AsyncSession], session_factory),
    )


async def test_memory_backend_is_always_ready() -> None:
    runtime = _memory_runtime()
    output = await tools.get_system_readiness(runtime.session_factory)
    assert output.status == "ready"


async def test_postgres_backend_success_is_ready() -> None:
    factory = _FakeSessionFactory(lambda: _FakeSucceedingSession())
    runtime = _postgres_runtime(factory)
    output = await tools.get_system_readiness(runtime.session_factory)
    assert output.status == "ready"


async def test_postgres_backend_connectivity_failure_is_bounded_not_ready_never_an_error() -> None:
    """The sentinel-leak proof (Task 13B section P/Q): a simulated
    connectivity failure embedding
    ``SECRET_DB_CREDENTIAL_MUST_NOT_APPEAR`` must never appear in the
    tool's returned result, and the result must be bounded to exactly
    ``{"status": "not_ready"}`` -- never an error/exception result."""
    factory = _FakeSessionFactory(lambda: _FakeFailingSession())
    runtime = _postgres_runtime(factory)

    output = await tools.get_system_readiness(runtime.session_factory)
    assert output.status == "not_ready"
    assert _SENTINEL_DB_CREDENTIAL not in output.model_dump_json()

    result = await _dispatch_tool_call(runtime, "get_system_readiness", {})
    assert result.is_error is False
    assert result.structured_content == {"status": "not_ready"}
    for block in result.content:
        assert _SENTINEL_DB_CREDENTIAL not in block.text  # type: ignore[union-attr]


async def test_extra_arguments_are_rejected_as_a_bounded_validation_error() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, "get_system_readiness", {"unexpected": "value"})
    assert result.is_error is True


def test_dispatch_function_takes_no_identifier_input() -> None:
    """Sanity check that this tool's dispatch path takes no identifier
    input at all -- included so a future accidental parameter addition to
    ``app.mcp.tools.get_system_readiness`` is caught by a test, not
    discovered in production."""
    import inspect

    signature = inspect.signature(tools.get_system_readiness)
    assert list(signature.parameters) == ["session_factory"]
