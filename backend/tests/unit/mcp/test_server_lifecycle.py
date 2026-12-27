"""Focused server-lifecycle tests for ``app.mcp.server`` (ADR-0020 D12/D13).

Proves: memory mode never constructs a Postgres engine; postgres mode
constructs the expected process-lifetime engine/session-factory pair;
``McpRuntime.shutdown`` disposes any owned engine safely (and is a no-op
in memory mode); and no network-server/socket-listener primitive is ever
used anywhere in ``app/mcp/`` or the entry point.

**Scope note:** the full "engine constructed exactly once, disposed
exactly once" invariant across a complete, real server run (not merely
``build_runtime``/``shutdown`` called directly, as here) remains a Task
13D obligation -- this file does not claim to fully close that out.
"""

import ast
from pathlib import Path

import pytest

from app.mcp.server import McpRuntime, build_runtime

_APP_MCP_DIR = Path(__file__).resolve().parents[3] / "app" / "mcp"
_ENTRY_POINT_PATH = Path(__file__).resolve().parents[3] / "scripts" / "run_mcp_server.py"

_FORBIDDEN_NETWORK_NAMES: frozenset[str] = frozenset(
    {
        "uvicorn",
        "asyncio.start_server",
        "socket",
        "http.server",
    }
)


async def test_memory_backend_never_constructs_a_postgres_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPOSITORY_BACKEND", "memory")
    runtime = build_runtime()

    assert runtime.backend == "memory"
    assert runtime.engine is None
    assert runtime.session_factory is None
    assert runtime.memory_bundle is not None

    await runtime.shutdown()  # must be a safe no-op


async def test_postgres_backend_constructs_the_expected_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPOSITORY_BACKEND", "postgres")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://user:pass@localhost/does-not-need-to-exist")

    runtime = build_runtime()

    assert runtime.backend == "postgres"
    assert runtime.memory_bundle is None
    assert runtime.engine is not None
    assert runtime.session_factory is not None

    await runtime.shutdown()


async def test_shutdown_disposes_the_owned_engine_exactly_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPOSITORY_BACKEND", "postgres")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://user:pass@localhost/does-not-need-to-exist")
    runtime = build_runtime()

    dispose_calls: list[int] = []
    original_engine = runtime.engine
    assert original_engine is not None

    async def _fake_dispose(self: object) -> None:
        dispose_calls.append(1)

    monkeypatch.setattr(type(original_engine), "dispose", _fake_dispose)

    await runtime.shutdown()
    assert dispose_calls == [1]


async def test_shutdown_is_a_safe_no_op_when_no_engine_was_ever_constructed() -> None:
    runtime = McpRuntime(backend="memory", memory_bundle=None, engine=None, session_factory=None)
    await runtime.shutdown()  # must not raise


# --- network-zero structural check ------------------------------------------


def _uses_forbidden_network_construct(source: str) -> list[str]:
    tree = ast.parse(source)
    offenders: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _FORBIDDEN_NETWORK_NAMES:
                    offenders.append(f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module in _FORBIDDEN_NETWORK_NAMES:
            offenders.append(f"from {node.module} import ...")
        elif isinstance(node, ast.Attribute) and node.attr == "start_server":
            offenders.append("attribute access .start_server")
    return offenders


def test_app_mcp_package_never_imports_a_network_server_primitive() -> None:
    offenders: dict[str, list[str]] = {}
    for path in sorted(_APP_MCP_DIR.rglob("*.py")):
        found = _uses_forbidden_network_construct(path.read_text(encoding="utf-8"))
        if found:
            offenders[str(path)] = found
    assert not offenders, offenders


def test_entry_point_never_imports_a_network_server_primitive() -> None:
    assert _ENTRY_POINT_PATH.is_file()
    offenders = _uses_forbidden_network_construct(_ENTRY_POINT_PATH.read_text(encoding="utf-8"))
    assert not offenders, offenders


def test_app_mcp_server_never_calls_streamable_http_or_sse_entry_points() -> None:
    """The installed SDK's own ``Server``/``MCPServer`` classes expose
    ``streamable_http_app``/``run_sse_async``/``run_streamable_http_async``/
    ``sse_app`` for network transports -- this module must never CALL any
    of them (an AST ``ast.Call``-on-``ast.Attribute`` check, not a
    substring scan, so a docstring merely naming one of these methods --
    as this module's own module docstring does, to document what must
    never be called -- can never trip this test)."""
    forbidden_calls = {
        "streamable_http_app",
        "run_sse_async",
        "run_streamable_http_async",
        "sse_app",
    }
    tree = ast.parse((_APP_MCP_DIR / "server.py").read_text(encoding="utf-8"))
    offenders = [
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in forbidden_calls
    ]
    assert offenders == []
