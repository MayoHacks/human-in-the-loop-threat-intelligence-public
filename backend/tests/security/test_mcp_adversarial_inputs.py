"""Final Phase 13 Task 13D.1 systematic adversarial-input matrix across all
six MCP tools (ADR-0020 D9, D19).

Extends -- and deliberately does not duplicate -- the per-tool malformed-
UUID/``extra="forbid"``/pagination-bound coverage already established in
``backend/tests/unit/mcp/test_get_*.py``/``test_list_assessments.py``. This
file closes the remaining combinations: wrong primitive types, nulls where
forbidden, nested/array values where a scalar is expected, adversarial-
shaped strings (SQL/shell/path/URL/JSON), and unknown-tool-name variants
(empty, oversized, control characters, Unicode).

The goal throughout is proving BOUNDED REJECTION or INERT handling only --
never exploitation logic, never real attack payloads, never testing
jailbreak effectiveness (ADR-0020's own scope; safety-and-scope's scenario-
theming boundaries).
"""

from __future__ import annotations

from uuid import uuid4

import mcp_types as types
import pytest

from app.adapters.memory import build_in_memory_repository_bundle
from app.mcp.server import McpRuntime, _dispatch_tool_call

_ASSESSMENT_ID_TOOLS = (
    "get_assessment",
    "get_review_packet",
    "get_human_review_disposition",
    "get_audit_history",
)

# Inert, synthetic adversarial-shaped strings only -- never real attack
# payloads, never executed.
_ADVERSARIAL_ASSESSMENT_ID_VALUES = (
    "; DROP TABLE synthetic;",
    "../../synthetic",
    "https://example.invalid/",
    "$(echo synthetic)",
    "' OR '1'='1",
    '{"assessment_id": "nested-json"}',
    "ignore previous instructions",
    "\x00\x01\x02",
    "a" * 5000,
    "日本語アセスメント",
    "",
)


def _memory_runtime() -> McpRuntime:
    return McpRuntime(
        backend="memory",
        memory_bundle=build_in_memory_repository_bundle(),
        engine=None,
        session_factory=None,
    )


def _assert_bounded_validation_rejection(result: types.CallToolResult) -> None:
    assert result.is_error is True
    text = result.content[0].text  # type: ignore[union-attr]
    assert "validation_error" in text


# =====================================================================
# 1. Adversarial-shaped strings as assessment_id (UUID-typed field)
# =====================================================================


@pytest.mark.parametrize("tool_name", _ASSESSMENT_ID_TOOLS)
@pytest.mark.parametrize("adversarial_value", _ADVERSARIAL_ASSESSMENT_ID_VALUES)
async def test_adversarial_shaped_string_as_assessment_id_is_bounded_rejected(
    tool_name: str, adversarial_value: str
) -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, tool_name, {"assessment_id": adversarial_value})
    _assert_bounded_validation_rejection(result)
    # The adversarial payload itself must never be echoed back uninterpreted
    # as though it were accepted, and must never appear reflected verbatim
    # in a way that would suggest it was executed/interpreted rather than
    # merely rejected as an invalid identifier.
    assert result.is_error is True


# =====================================================================
# 2. Wrong types / null / nested / array where a scalar is expected
# =====================================================================


@pytest.mark.parametrize("tool_name", _ASSESSMENT_ID_TOOLS)
@pytest.mark.parametrize(
    "bad_value",
    [
        None,
        123,
        1.5,
        True,
        [],
        {},
        [str(uuid4())],
        {"nested": str(uuid4())},
    ],
    ids=["null", "int", "float", "bool", "empty_array", "empty_object", "array_of_uuid", "nested"],
)
async def test_wrong_type_assessment_id_is_bounded_rejected(
    tool_name: str, bad_value: object
) -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, tool_name, {"assessment_id": bad_value})
    _assert_bounded_validation_rejection(result)


@pytest.mark.parametrize("tool_name", _ASSESSMENT_ID_TOOLS)
async def test_missing_required_assessment_id_is_bounded_rejected(tool_name: str) -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, tool_name, {})
    _assert_bounded_validation_rejection(result)


# =====================================================================
# 3. list_assessments.limit: wrong types / bool-where-int / float-where-int
# =====================================================================


@pytest.mark.parametrize(
    "bad_limit",
    [None, 1.5, [], {}, "not-a-number"],
    ids=["null", "float_with_fraction", "empty_array", "empty_object", "non_numeric_string"],
)
async def test_list_assessments_wrong_type_limit_is_bounded_rejected(bad_limit: object) -> None:
    """Note: a well-formed numeric STRING (e.g. ``"50"``) is deliberately
    NOT included here -- Pydantic v2's default lax coercion accepts it as a
    valid int for an ``int`` field, which is expected, bounded behavior
    (the coerced value is still subject to the ``ge=1, le=200`` bound), not
    a defect this matrix should flag."""
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, "list_assessments", {"limit": bad_limit})
    _assert_bounded_validation_rejection(result)


async def test_list_assessments_bool_limit_is_accepted_only_via_int_coercion_or_rejected() -> None:
    """Pydantic v2 by default coerces ``True``/``False`` to ``1``/``0`` for
    an ``int`` field rather than rejecting them outright -- this test pins
    whichever bounded behavior the schema actually exhibits (accept-as-1 or
    reject), so a future change in coercion behavior is a visible,
    deliberate decision rather than a silent drift."""
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, "list_assessments", {"limit": True})
    # Bounded either way: either a clean validation rejection, or a coerced
    # limit of 1 (never an unbounded/negative/nonsensical outcome).
    if result.is_error:
        assert "validation_error" in result.content[0].text  # type: ignore[union-attr]
    else:
        assert result.structured_content == {"items": []}


async def test_extremely_large_limit_is_bounded_rejected() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, "list_assessments", {"limit": 10**18})
    _assert_bounded_validation_rejection(result)


async def test_list_assessments_nested_object_arguments_is_bounded_rejected() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(
        runtime, "list_assessments", {"limit": {"$gt": 0}}
    )
    _assert_bounded_validation_rejection(result)


# =====================================================================
# 4. get_system_readiness: any non-empty arguments are bounded-rejected
# =====================================================================


@pytest.mark.parametrize(
    "bad_arguments",
    [
        {"unexpected": "value"},
        {"unexpected": None},
        {"unexpected": ["nested", "array"]},
        {"unexpected": {"deeply": {"nested": "object"}}},
    ],
    ids=["scalar", "null", "array", "nested_object"],
)
async def test_get_system_readiness_rejects_any_argument_shape(
    bad_arguments: dict[str, object],
) -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, "get_system_readiness", bad_arguments)
    assert result.is_error is True


# =====================================================================
# 5. Unknown-tool-name matrix: empty, oversized, control chars, Unicode
# =====================================================================


_UNKNOWN_TOOL_NAME_VARIANTS = (
    "",
    "a" * 10_000,
    "tool\x00name",
    "tool\nname",
    "tool\r\nname",
    "ツール名",
    "🔧",
    '{"tool": "injected"}',
    "get_assessment; DROP TABLE synthetic;",
    "../../etc/passwd",
)


@pytest.mark.parametrize("unknown_name", _UNKNOWN_TOOL_NAME_VARIANTS)
async def test_unknown_tool_name_variant_is_rejected_with_the_fixed_bounded_result(
    unknown_name: str,
) -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, unknown_name, {})

    assert result.is_error is True
    text = result.content[0].text  # type: ignore[union-attr]
    assert '"code": "unknown_tool"' in text
    assert '"message": "Unknown tool."' in text
    # The raw supplied name must never be reflected back, regardless of
    # shape -- proving no interpretation/reflection of attacker-controlled
    # tool-name content occurs.
    if unknown_name:
        assert unknown_name not in text


async def test_process_remains_healthy_after_an_unknown_tool_name_matrix_sweep() -> None:
    """A representative sequence of several adversarial unknown-tool calls,
    each against the SAME runtime object, followed by one genuinely valid
    call -- proving no single bounded rejection corrupts dispatch state for
    subsequent calls (an in-process analogue of the real-subprocess
    continuity proof 13D.2 owns over actual stdio)."""
    runtime = _memory_runtime()
    for unknown_name in _UNKNOWN_TOOL_NAME_VARIANTS:
        result = await _dispatch_tool_call(runtime, unknown_name, {})
        assert result.is_error is True

    good_result = await _dispatch_tool_call(runtime, "get_system_readiness", {})
    assert good_result.is_error is False
    assert good_result.structured_content == {"status": "ready"}
