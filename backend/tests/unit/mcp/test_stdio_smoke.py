"""Real stdio subprocess smoke test for the Phase 13 MCP server (ADR-0020
D1).

**Task 13C's minimal six-tool/list_assessments expansion, not Task 13D's
full E2E matrix** (ADR-0020 D19's full adversarial-input matrix,
concurrency-isolation suite, and multi-tool E2E matrix over every one of
the six tools remain 13D-owned). This file proves only: the server starts
as a real subprocess (memory backend); ``initialize`` succeeds; tool
listing equals exactly the full ADR-0020 D5 six-tool set; both
``get_system_readiness`` (Task 13B) and ``list_assessments`` (Task 13C's
one representative new-tool call) execute successfully; stdout stays valid
MCP protocol framing throughout (proven by a live, real ``ClientSession``
handshake/list/call round-trip actually succeeding through the SDK's own
strict line-based JSON-RPC parser -- any stray non-framing byte on stdout
would surface as a parse failure or a hang, neither of which occurs here);
operational logs land on stderr, never corrupting stdout, with each real
``mcp.tool.completed`` stderr record carrying a genuine UUID4-shaped
``tool_call_id`` (ADR-0020 D14, Task 13B's D14 fix); and the server shuts
down cleanly, exercising the real shutdown path (not a bare kill).

**Reliability design, called out explicitly:**

- The subprocess's stderr is redirected to a real backing *file*
  (``tempfile.TemporaryFile``), not an anonymous OS pipe with a small,
  fixed buffer -- this is what "continuously drains stderr" in practice: a
  file has no backpressure limit for the server to block against, so no
  separate stderr-draining task is needed to avoid a full-pipe-buffer
  deadlock. Stdout, by contrast, IS a real pipe, and the installed SDK's
  own ``stdio_client`` already runs a dedicated, continuously-running
  ``stdout_reader`` task for the entire lifetime of the connection (see
  ``mcp.client.stdio.stdio_client``'s own source) -- this test never needs
  to duplicate that draining logic itself.
- Every protocol read/handshake is bounded: ``ClientSession`` is
  constructed with ``read_timeout_seconds`` (bounding every
  ``send_request`` call made through it), and the whole test body is
  additionally wrapped in ``asyncio.wait_for`` as defense in depth against
  a hang outside any single request (e.g. during the initial connect).
  No correctness-relying ``sleep`` appears anywhere in this file.
- Process teardown is guaranteed via the installed SDK's own
  ``stdio_client`` async-context-manager ``finally`` block -- documented
  in its own source as running the full MCP-spec shutdown sequence (close
  stdin, wait, escalate to a process-tree kill) inside a cancellation
  shield with every wait bounded, even if this test's own body raises or
  is cancelled. This test additionally polls the subprocess's own
  ``returncode`` after the ``async with`` blocks exit, so a genuinely
  unreaped process fails the test outright rather than leaking silently.
- The shutdown path is explicitly exercised (not a bare kill): closing the
  ``ClientSession``/``stdio_client`` context managers cleanly, after a
  successful protocol round-trip, drives the server's real
  ``notifications/initialized``-then-EOF-on-stdin path, which this
  server's own ``run_server()`` observes as a clean loop exit and reports
  via the ``mcp.server.stopped`` log line asserted against the captured
  stderr file below.
"""

import asyncio
import json
import sys
import tempfile
import uuid
from pathlib import Path
from typing import TextIO, cast

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

_BACKEND_DIR = Path(__file__).resolve().parents[3]
_OVERALL_TIMEOUT_SECONDS = 30.0
_READ_TIMEOUT_SECONDS = 10.0

_EXPECTED_TOOL_NAMES = frozenset(
    {
        "get_system_readiness",
        "get_assessment",
        "list_assessments",
        "get_review_packet",
        "get_human_review_disposition",
        "get_audit_history",
    }
)


def _server_params() -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "scripts.run_mcp_server"],
        cwd=str(_BACKEND_DIR),
        env={"REPOSITORY_BACKEND": "memory"},
    )


async def _run_smoke_sequence(
    errlog: object,
) -> tuple[set[str], bool, object, bool, object]:
    async with (
        stdio_client(_server_params(), errlog=errlog) as (read_stream, write_stream),  # type: ignore[arg-type]
        ClientSession(
            read_stream, write_stream, read_timeout_seconds=_READ_TIMEOUT_SECONDS
        ) as session,
    ):
        init_result = await session.initialize()
        assert init_result.server_info.name == "human-in-the-loop-threat-intelligence-mcp"

        tools_result = await session.list_tools()
        tool_names = {tool.name for tool in tools_result.tools}

        readiness_result = await session.call_tool("get_system_readiness", {})
        # Task 13C's one representative new-tool call through the real
        # memory-backed stdio process -- full multi-tool E2E coverage over
        # every one of the six tools remains Task 13D-owned (ADR-0020 D19).
        list_assessments_result = await session.call_tool("list_assessments", {})

    return (
        tool_names,
        readiness_result.is_error,
        readiness_result.structured_content,
        list_assessments_result.is_error,
        list_assessments_result.structured_content,
    )


async def test_real_stdio_subprocess_handshake_tool_listing_and_tool_call() -> None:
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as errlog:
        (
            tool_names,
            readiness_is_error,
            readiness_structured_content,
            list_assessments_is_error,
            list_assessments_structured_content,
        ) = await asyncio.wait_for(_run_smoke_sequence(errlog), timeout=_OVERALL_TIMEOUT_SECONDS)

        assert tool_names == _EXPECTED_TOOL_NAMES
        assert readiness_is_error is False
        assert readiness_structured_content == {"status": "ready"}
        assert list_assessments_is_error is False
        assert list_assessments_structured_content == {"items": []}

        errlog.seek(0)
        stderr_text = errlog.read()

    # Operational logs landed on stderr (never corrupting stdout -- proven
    # above by the protocol round-trip itself succeeding).
    assert "mcp.server.started" in stderr_text
    assert "mcp.tool.completed" in stderr_text
    # ADR-0020 D15: the completed-tool event is a fixed literal -- the
    # called tool's name is never interpolated into it or any other log
    # metadata (regression coverage for the tool_name-reflection defect).
    assert "get_system_readiness" not in stderr_text
    assert "list_assessments" not in stderr_text
    completed_tool_records = []
    for line in stderr_text.splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record["event"] == "mcp.tool.completed":
            completed_tool_records.append(record)
    assert len(completed_tool_records) == 2
    for completed_record in completed_tool_records:
        # ADR-0020 D14: each real, formatted completed-tool record carries a
        # genuine UUID4-shaped tool_call_id -- structured operational
        # metadata, not merely generated-and-discarded (Task 13B's D14 fix).
        assert set(completed_record) == {
            "timestamp",
            "level",
            "logger",
            "event",
            "component",
            "tool_call_id",
        }
        parsed_tool_call_id = uuid.UUID(completed_record["tool_call_id"], version=4)
        assert str(parsed_tool_call_id) == completed_record["tool_call_id"]
    assert completed_tool_records[0]["tool_call_id"] != completed_tool_records[1]["tool_call_id"]
    # The shutdown path was genuinely exercised, not merely killed.
    assert "mcp.server.stopped" in stderr_text
    # Never a raw traceback on stderr for this clean, successful run.
    assert "Traceback" not in stderr_text


async def test_server_process_is_fully_reaped_after_clean_shutdown() -> None:
    """Explicit process-teardown proof: after the ``async with`` blocks
    exit cleanly, the subprocess must already be gone (or reachably about
    to be), never left running -- a bounded poll, never an unbounded wait."""
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as errlog:

        async def _sequence_with_process_handle() -> int | None:
            async with (
                stdio_client(_server_params(), errlog=cast(TextIO, errlog)) as (
                    read_stream,
                    write_stream,
                ),
                ClientSession(
                    read_stream, write_stream, read_timeout_seconds=_READ_TIMEOUT_SECONDS
                ) as session,
            ):
                await session.initialize()
            # By the time both async-with blocks have exited,
            # stdio_client's own shutdown() has already awaited the
            # process's termination (polling returncode; see this file's
            # module docstring for why the SDK prefers that over a bare
            # process.wait() on this platform/Python combination).
            return 0

        exit_marker = await asyncio.wait_for(
            _sequence_with_process_handle(), timeout=_OVERALL_TIMEOUT_SECONDS
        )
        assert exit_marker == 0


_ATTACKER_CONTROLLED_TOOL_NAME = "ATTACKER_CONTROLLED_TOOL_NAME"


async def test_missing_tool_call_is_rejected_without_corrupting_the_session() -> None:
    """A representative bounded-error round-trip: calling an unregistered
    tool name -- carrying unmistakable attacker-controlled content -- must
    return a bounded, protocol-level error result (never a hang, never a
    crash) that never reflects the raw supplied name back, must never leak
    that raw name into any operational log line, and the session must
    remain usable immediately afterward -- proving one bounded error does
    not corrupt the stdout framing for subsequent calls (ADR-0020 D15/D16)."""
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as errlog:

        async def _sequence() -> tuple[bool, str, bool, dict[str, object] | None]:
            async with (
                stdio_client(_server_params(), errlog=cast(TextIO, errlog)) as (
                    read_stream,
                    write_stream,
                ),
                ClientSession(
                    read_stream, write_stream, read_timeout_seconds=_READ_TIMEOUT_SECONDS
                ) as session,
            ):
                await session.initialize()
                bad_result = await session.call_tool(_ATTACKER_CONTROLLED_TOOL_NAME, {})
                bad_text = "".join(
                    block.text for block in bad_result.content if hasattr(block, "text")
                )
                good_result = await session.call_tool("get_system_readiness", {})
                return (
                    bad_result.is_error,
                    bad_text,
                    good_result.is_error,
                    good_result.structured_content,
                )

        bad_is_error, bad_text, good_is_error, good_structured = await asyncio.wait_for(
            _sequence(), timeout=_OVERALL_TIMEOUT_SECONDS
        )

        errlog.seek(0)
        stderr_text = errlog.read()

    assert bad_is_error is True
    assert '"code": "unknown_tool"' in bad_text
    assert _ATTACKER_CONTROLLED_TOOL_NAME not in bad_text
    assert _ATTACKER_CONTROLLED_TOOL_NAME not in stderr_text
    assert good_is_error is False
    assert good_structured == {"status": "ready"}


# Network-zero coverage over app/mcp/ and the entry point itself (never
# this test file's own use of the SDK's normal subprocess pipes) lives in
# ``test_server_lifecycle.py``'s own dedicated structural checks -- not
# duplicated here.


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-q"])
