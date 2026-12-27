"""Regression tests for the Task 13B blocking fix to ``mcp.tool.completed``
(ADR-0020 D14, D15, D16).

Exercises ``app.mcp.server._handle_call_tool`` directly (no subprocess,
unlike ``test_stdio_smoke.py``'s end-to-end coverage of the same fix) via
``caplog``, proving:

- the completed-tool event is the exact fixed literal ``mcp.tool.completed``
  for both a recognized and an unrecognized tool call -- never interpolated
  with a ``tool_call_id``, a tool name, or any other call-scoped data;
- a fresh UUID4 ``tool_call_id`` is generated exactly once per call and is
  genuinely represented as structured operational metadata on the logged
  record (ADR-0020 D14), with two calls producing two distinct logged
  values -- via ``log_event()``'s own ``tool_call_id`` parameter and
  ``app.observability.logging.JsonFormatter``'s corresponding optional
  output key (Task 13B D14 fix; see ``_handle_call_tool``'s own docstring);
- ``tool_call_id`` is never returned to the MCP caller;
- an unrecognized tool name carrying unmistakable attacker-controlled
  content is rejected with the bounded ``unknown_tool`` result and never
  appears in the operational log or in the returned error text; and
- a *recognized* tool's name also never appears in the operational log
  (only ``tool_call_id`` is ever passed to ``log_event()`` here -- tool
  names, trusted or not, are never logged).
"""

from __future__ import annotations

import json
import logging
import uuid
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import mcp_types as types
import pytest

from app.adapters.memory import build_in_memory_repository_bundle
from app.mcp.server import McpRuntime, _handle_call_tool
from app.observability.logging import JsonFormatter

_ATTACKER_CONTROLLED_TOOL_NAME = "ATTACKER_CONTROLLED_TOOL_NAME"


def _memory_runtime() -> McpRuntime:
    return McpRuntime(
        backend="memory",
        memory_bundle=build_in_memory_repository_bundle(),
        engine=None,
        session_factory=None,
    )


def _ctx(runtime: McpRuntime) -> Any:
    """A minimal duck-typed stand-in for ``ServerRequestContext[McpRuntime]``
    -- ``_handle_call_tool`` reads only ``.lifespan_context``, so a full SDK
    context object (with its many required session/protocol fields) is
    unnecessary machinery for a unit test."""
    return SimpleNamespace(lifespan_context=runtime)


def _params(name: str, arguments: dict[str, Any] | None = None) -> types.CallToolRequestParams:
    return types.CallToolRequestParams(name=name, arguments=arguments)


# --- D15: fixed-literal event, no interpolation ------------------------------


async def test_completed_event_is_exact_fixed_literal_for_a_recognized_tool(
    caplog: pytest.LogCaptureFixture,
) -> None:
    runtime = _memory_runtime()
    with caplog.at_level(logging.INFO, logger="app.mcp"):
        await _handle_call_tool(_ctx(runtime), _params("get_system_readiness", {}))

    completed_records = [r for r in caplog.records if r.name == "app.mcp"]
    assert len(completed_records) == 1
    assert completed_records[0].getMessage() == "mcp.tool.completed"


async def test_completed_event_is_exact_fixed_literal_for_an_unknown_tool(
    caplog: pytest.LogCaptureFixture,
) -> None:
    runtime = _memory_runtime()
    with caplog.at_level(logging.INFO, logger="app.mcp"):
        await _handle_call_tool(_ctx(runtime), _params(_ATTACKER_CONTROLLED_TOOL_NAME, {}))

    completed_records = [r for r in caplog.records if r.name == "app.mcp"]
    assert len(completed_records) == 1
    assert completed_records[0].getMessage() == "mcp.tool.completed"


# --- D14: tool_call_id still generated, once per call, distinct, unreturned -


async def test_uuid4_is_invoked_exactly_once_per_call_and_produces_distinct_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    generated: list[UUID] = []
    real_uuid4 = uuid.uuid4

    def _counting_uuid4() -> UUID:
        value = real_uuid4()
        generated.append(value)
        return value

    monkeypatch.setattr("app.mcp.server.uuid4", _counting_uuid4)

    runtime = _memory_runtime()
    await _handle_call_tool(_ctx(runtime), _params("get_system_readiness", {}))
    await _handle_call_tool(_ctx(runtime), _params("get_system_readiness", {}))

    assert len(generated) == 2
    assert generated[0] != generated[1]


async def test_logged_tool_call_id_is_uuid4_shaped_and_present_on_the_completed_record(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """ADR-0020 D14: the completed-tool record's ``tool_call_id`` field, once
    formatted through the real ``JsonFormatter``, is a genuine UUID4 string
    -- proving the fix's structured-metadata channel actually works, not
    merely that ``uuid4()`` is called."""
    runtime = _memory_runtime()
    with caplog.at_level(logging.INFO, logger="app.mcp"):
        await _handle_call_tool(_ctx(runtime), _params("get_system_readiness", {}))

    completed_records = [r for r in caplog.records if r.name == "app.mcp"]
    assert len(completed_records) == 1
    payload = json.loads(JsonFormatter().format(completed_records[0]))
    logged_tool_call_id = payload["tool_call_id"]
    parsed = uuid.UUID(logged_tool_call_id, version=4)
    assert str(parsed) == logged_tool_call_id


async def test_two_calls_produce_distinct_logged_tool_call_id_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    runtime = _memory_runtime()
    with caplog.at_level(logging.INFO, logger="app.mcp"):
        await _handle_call_tool(_ctx(runtime), _params("get_system_readiness", {}))
        await _handle_call_tool(_ctx(runtime), _params("get_system_readiness", {}))

    completed_records = [r for r in caplog.records if r.name == "app.mcp"]
    assert len(completed_records) == 2
    logged_ids = [
        json.loads(JsonFormatter().format(record))["tool_call_id"] for record in completed_records
    ]
    assert logged_ids[0] != logged_ids[1]


async def test_tool_call_id_is_never_returned_to_the_caller() -> None:
    runtime = _memory_runtime()
    result = await _handle_call_tool(_ctx(runtime), _params("get_system_readiness", {}))

    assert result.structured_content == {"status": "ready"}
    for block in result.content:
        assert "tool_call_id" not in block.text  # type: ignore[union-attr]


# --- D15/D16: no raw or trusted tool name ever enters logs or the error -----


async def test_unknown_tool_raw_name_never_appears_in_log_or_error_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    runtime = _memory_runtime()
    with caplog.at_level(logging.INFO, logger="app.mcp"):
        result = await _handle_call_tool(
            _ctx(runtime), _params(_ATTACKER_CONTROLLED_TOOL_NAME, {})
        )

    assert result.is_error is True
    error_text = result.content[0].text  # type: ignore[union-attr]
    assert '"code": "unknown_tool"' in error_text
    assert _ATTACKER_CONTROLLED_TOOL_NAME not in error_text
    for record in caplog.records:
        assert _ATTACKER_CONTROLLED_TOOL_NAME not in record.getMessage()
        assert _ATTACKER_CONTROLLED_TOOL_NAME not in str(record.__dict__.get("component", ""))


async def test_recognized_tool_name_never_appears_in_the_operational_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    runtime = _memory_runtime()
    with caplog.at_level(logging.INFO, logger="app.mcp"):
        await _handle_call_tool(_ctx(runtime), _params("get_system_readiness", {}))

    for record in caplog.records:
        assert "get_system_readiness" not in record.getMessage()
        assert "get_system_readiness" not in str(record.__dict__.get("component", ""))
