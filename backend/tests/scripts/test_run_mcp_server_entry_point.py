"""Bounded startup/config error-handling tests for the Phase 13 Task 13B
MCP server entry point (``backend/scripts/run_mcp_server.py``; ADR-0020
D16, Task 13B planning sections AD/AE; startup flow revised by Task
13D.2-P0).

Startup has two bounded stages, both exercised here in-process:

1. ``_validate_startup_configuration()``, which ``main()`` runs before
   ``asyncio.run(...)``: ``configure_logging()`` (and so ``LOG_LEVEL``
   validation), ``REPOSITORY_BACKEND``, and -- postgres mode only --
   ``DATABASE_URL``. Each known ``app.config`` ``RuntimeError`` maps to one
   fixed, non-reflective ``configuration_error: ...`` message; the
   getter's own ``RuntimeError`` text is never interpolated into stderr.
2. ``main()``'s two exception branches around ``asyncio.run(_run())``
   (missing MCP SDK -> the unchanged fixed install message; anything else
   -> the fixed generic startup message). ``app.mcp.server.build_runtime()``
   still constructs the runtime inside ``_run()``, only after stage 1 has
   succeeded.

Cases are driven either through a genuine ``RuntimeError`` raised by real
configuration validation (an invalid ``REPOSITORY_BACKEND``) or by
monkeypatching the module's own ``_run`` coroutine factory to raise a
representative exception -- never by uninstalling/reinstalling the
optional ``mcp`` dependency (that full "repo runs with MCP genuinely
absent" regression is a Task 13D obligation, not this task's). The
real-subprocess, sentinel-based counterpart of stage 1 lives in
``test_run_mcp_server_startup_sanitization.py``.
"""

import ast
from pathlib import Path

import pytest

from scripts import run_mcp_server

_ENTRY_POINT_SOURCE_PATH = Path(run_mcp_server.__file__)


def test_bounded_configuration_error_from_real_validation_exits_one_with_no_leak(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An invalid ``REPOSITORY_BACKEND`` makes ``app.config
    .get_repository_backend`` raise a real ``RuntimeError`` inside
    ``_validate_startup_configuration()`` -- before ``asyncio.run(...)``,
    ``build_runtime()``, the mcp SDK, or any stdio transport is ever
    reached. ``main()`` must map this to exit code 1 and a single fixed
    ``configuration_error: ...`` stderr line, never a raw traceback. (The
    exact message and the no-raw-value-reflection proof are asserted by
    ``test_run_mcp_server_startup_sanitization.py``.)"""
    monkeypatch.setenv("REPOSITORY_BACKEND", "not-a-real-backend")

    with pytest.raises(SystemExit) as excinfo:
        run_mcp_server.main()

    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("configuration_error:")
    assert "Traceback" not in captured.err


def test_missing_mcp_sdk_maps_to_a_concise_actionable_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Simulates the mcp SDK being unavailable by monkeypatching ``_run``
    (the coroutine factory ``main()`` drives via ``asyncio.run``) to raise
    ``ModuleNotFoundError`` directly -- proving ``main()``'s own mapping
    branch behaves correctly without actually uninstalling the dependency
    (out of scope; see module docstring)."""

    async def _fake_run() -> None:
        raise ModuleNotFoundError("No module named 'mcp'")

    monkeypatch.setattr(run_mcp_server, "_run", _fake_run)

    with pytest.raises(SystemExit) as excinfo:
        run_mcp_server.main()

    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.strip() == run_mcp_server._MCP_SDK_MISSING_MESSAGE
    assert "Traceback" not in captured.err


def test_unexpected_internal_error_maps_to_a_fixed_generic_message_never_raw_detail(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _sentinel = "RAW_INTERNAL_DETAIL_MUST_NOT_APPEAR"

    async def _fake_run() -> None:
        raise ValueError(_sentinel)

    monkeypatch.setattr(run_mcp_server, "_run", _fake_run)

    with pytest.raises(SystemExit) as excinfo:
        run_mcp_server.main()

    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert captured.err.strip() == run_mcp_server._GENERIC_STARTUP_ERROR_MESSAGE
    assert _sentinel not in captured.err
    assert "Traceback" not in captured.err


def test_main_calls_configure_logging_before_dispatching(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        run_mcp_server, "configure_logging", lambda: calls.append("configure_logging")
    )

    async def _fake_run() -> None:
        calls.append("_run")

    monkeypatch.setattr(run_mcp_server, "_run", _fake_run)

    run_mcp_server.main()  # no SystemExit: the fake _run raises nothing

    assert calls == ["configure_logging", "_run"]


# --- top-level event-loop entry behavior (structural, AST-based) ------------


def test_module_calls_asyncio_run_exactly_once_and_only_inside_main() -> None:
    """This process must own its own asyncio event loop: exactly one
    ``asyncio.run(...)`` call, inside ``main()`` -- never nested inside
    already-running async code, never at bare module level."""
    tree = ast.parse(_ENTRY_POINT_SOURCE_PATH.read_text(encoding="utf-8"))

    asyncio_run_call_sites: list[ast.FunctionDef | ast.AsyncFunctionDef | None] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "run"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "asyncio"
        ):
            enclosing = _enclosing_function(tree, node)
            asyncio_run_call_sites.append(enclosing)

    assert len(asyncio_run_call_sites) == 1
    enclosing_function = asyncio_run_call_sites[0]
    assert enclosing_function is not None
    assert enclosing_function.name == "main"


def _enclosing_function(
    tree: ast.Module, target: ast.AST
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    best: ast.FunctionDef | ast.AsyncFunctionDef | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for child in ast.walk(node):
                if child is target:
                    best = node
    return best


def test_module_has_a_dunder_main_guard_calling_main() -> None:
    source = _ENTRY_POINT_SOURCE_PATH.read_text(encoding="utf-8")
    assert 'if __name__ == "__main__":' in source
    assert source.strip().endswith("main()")


def test_never_starts_fastapi_or_uvicorn() -> None:
    source = _ENTRY_POINT_SOURCE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name not in {"uvicorn", "fastapi"}
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            assert not node.module.startswith("uvicorn")
            assert not node.module.startswith("fastapi")
