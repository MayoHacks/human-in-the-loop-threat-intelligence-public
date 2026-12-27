"""Final Phase 13 Task 13D.1 prohibited-capability / schema-safety /
observability-safety proof for the six-tool MCP surface (ADR-0020 D8, D9,
D10, D14, D15).

Inspects actual Pydantic ``model_fields`` (never merely tool names) across
every input/output schema in ``app.mcp.schemas``, proving no INPUT field
enables shell/SQL/code execution, filesystem/URL access, network/port
scanning, credential injection, or reviewer-identity assertion, and that no
OUTPUT ever exposes broader fields than the equivalent HTTP/operator
surface or an internal implementation detail (ORM/session/repository/
provider-diagnostic material). Also locks the fixed MCP operational-event
vocabulary and the deterministic (non-concurrent) separation between the
HTTP ``correlation_id`` and the MCP ``tool_call_id`` mechanisms.

Deliberately does NOT test concurrent ``tool_call_id`` isolation (Task
13D.2-owned) -- only the single-call, in-process properties provable
without real asyncio scheduling/timing control.
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from pydantic import BaseModel

from app.mcp import schemas as mcp_schemas
from app.mcp.server import McpRuntime, _handle_call_tool
from app.observability.context import _reset_correlation_id, _set_correlation_id, get_correlation_id
from app.observability.logging import JsonFormatter
from tests.unit.mcp.test_get_assessment import _recursive_key_set

_APP_MCP_DIR = Path(__file__).resolve().parents[2] / "app" / "mcp"

_INPUT_MODEL_NAMES = (
    "GetAssessmentInput",
    "ListAssessmentsInput",
    "GetReviewPacketInput",
    "GetHumanReviewDispositionInput",
    "GetAuditHistoryInput",
)

# Capability-shaped concepts that must never appear as an INPUT field name
# (never applied to OUTPUT field names -- reviewer_id/reason/actor/
# assessment_id/provenance are all legitimate there).
_PROHIBITED_INPUT_SUBSTRINGS: tuple[str, ...] = (
    "command",
    "shell",
    "sql",
    "script",
    "filename",
    "filepath",
    "endpoint",
    "credential",
    "token",
    "password",
    "url",
    "host",
    "port",
    "query",
    "search",
)

# Actor/reviewer-identity-shaped input concepts -- generalized beyond the
# literal "reviewer_id" to catch a synonym under a different name.
_PROHIBITED_IDENTITY_INPUT_SUBSTRINGS: tuple[str, ...] = (
    "reviewer",
    "reviewed_by",
    "actor_id",
    "analyst_id",
    "decision",
    "rationale",
    "revised_assessment",
    "escalation_reason",
)

_FORBIDDEN_OUTPUT_FIELD_SUBSTRINGS: tuple[str, ...] = (
    "diagnostic_excerpt",
    "failure_detail",
    "raw_provider",
    "session",
    "engine",
    "repository",
    "internal_state",
    "__dict__",
)

_APPROVED_MCP_EVENT_LITERALS: frozenset[str] = frozenset(
    {"mcp.server.started", "mcp.server.stopped", "mcp.tool.completed"}
)
_APPROVED_LOG_EVENT_KEYWORDS: frozenset[str] = frozenset({"component", "tool_call_id", "level"})


def _input_model(name: str) -> type[BaseModel]:
    model = getattr(mcp_schemas, name)
    assert isinstance(model, type) and issubclass(model, BaseModel)
    return model


# =====================================================================
# 1. Prohibited-capability INPUT scan (D8, D9)
# =====================================================================


@pytest.mark.parametrize("model_name", _INPUT_MODEL_NAMES)
def test_input_schema_carries_no_prohibited_capability_field(model_name: str) -> None:
    model = _input_model(model_name)
    for field_name in model.model_fields:
        lowered = field_name.lower()
        for substring in _PROHIBITED_INPUT_SUBSTRINGS:
            assert substring not in lowered, (
                f"{model_name}.{field_name} matches prohibited capability concept {substring!r}"
            )


@pytest.mark.parametrize("model_name", _INPUT_MODEL_NAMES)
def test_input_schema_carries_no_reviewer_or_review_mutation_identity_field(
    model_name: str,
) -> None:
    model = _input_model(model_name)
    for field_name in model.model_fields:
        lowered = field_name.lower()
        for substring in _PROHIBITED_IDENTITY_INPUT_SUBSTRINGS:
            assert substring not in lowered, (
                f"{model_name}.{field_name} matches prohibited concept {substring!r}"
            )


def test_get_system_readiness_tool_definition_accepts_no_arguments() -> None:
    """``get_system_readiness`` has no dedicated input model at all -- its
    tool definition's own declared schema must be an empty, closed object."""
    from app.mcp.server import _tool_definitions

    readiness_tool = next(t for t in _tool_definitions() if t.name == "get_system_readiness")
    assert readiness_tool.input_schema == {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }


def test_every_input_schema_forbids_extra_fields() -> None:
    for model_name in _INPUT_MODEL_NAMES:
        model = _input_model(model_name)
        assert model.model_config.get("extra") == "forbid", model_name


# =====================================================================
# 2. Positive traceability-field presence (safety-and-scope: "Traceability
#    is mandatory")
# =====================================================================


def test_assessment_output_preserves_every_mandatory_traceability_field() -> None:
    fields = mcp_schemas.AssessmentOutput.model_fields
    for required in (
        "risk_score",
        "risk_tier",
        "confidence",
        "uncertainty",
        "provenance",
        "generated_at",
        "model_version",
        "review_status",
        "is_synthetic",
        "evidence_ids",
    ):
        assert required in fields, f"AssessmentOutput missing mandatory field {required!r}"


def test_human_review_output_preserves_every_mandatory_traceability_field() -> None:
    fields = mcp_schemas.HumanReviewOutput.model_fields
    for required in ("reviewer_id", "decision", "rationale", "reviewed_at", "is_synthetic"):
        assert required in fields, f"HumanReviewOutput missing mandatory field {required!r}"


def test_audit_event_output_preserves_every_mandatory_traceability_field() -> None:
    fields = mcp_schemas.AuditEventOutput.model_fields
    for required in ("action", "occurred_at", "actor", "subject_id", "is_synthetic", "provenance"):
        assert required in fields, f"AuditEventOutput missing mandatory field {required!r}"


# =====================================================================
# 3. Output field-set <= approved HTTP/operator surface (D10)
# =====================================================================


async def test_assessment_summary_output_parity_with_http_summary_response() -> None:
    from app.api.v1.mappers.assessments import assessment_to_summary_response
    from app.mcp.schemas import assessment_to_mcp_summary_output
    from tests.unit.schemas.factories import make_assessment

    assessment = make_assessment()
    http_response = assessment_to_summary_response(assessment)
    mcp_output = assessment_to_mcp_summary_output(assessment)

    http_keys = _recursive_key_set(http_response.model_dump(mode="json"))
    mcp_keys = _recursive_key_set(mcp_output.model_dump(mode="json"))
    assert mcp_keys == http_keys


async def test_audit_event_output_parity_with_http_audit_event_response() -> None:
    from app.api.v1.mappers.audit import audit_event_to_response
    from app.mcp.schemas import audit_event_to_mcp_output
    from tests.unit.schemas.factories import make_audit_event

    event = make_audit_event()
    http_response = audit_event_to_response(event)
    mcp_output = audit_event_to_mcp_output(event)

    http_keys = _recursive_key_set(http_response.model_dump(mode="json"))
    mcp_keys = _recursive_key_set(mcp_output.model_dump(mode="json"))
    assert mcp_keys == http_keys


async def test_human_review_output_parity_with_http_human_review_response() -> None:
    from app.api.v1.mappers.reviews import human_review_to_response
    from app.mcp.schemas import human_review_to_mcp_output
    from tests.unit.schemas.factories import make_human_review

    review = make_human_review()
    http_response = human_review_to_response(review)
    mcp_output = human_review_to_mcp_output(review)

    http_keys = _recursive_key_set(http_response.model_dump(mode="json"))
    mcp_keys = _recursive_key_set(mcp_output.model_dump(mode="json"))
    assert mcp_keys == http_keys


def test_no_output_model_exposes_a_forbidden_internal_field_name() -> None:
    """Guards against future accidental exposure of ORM internals, raw
    provider output, or repository/session/engine objects on ANY MCP output
    model -- scans every ``pydantic.BaseModel`` subclass defined in
    ``app.mcp.schemas`` (not merely the six top-level tool outputs, since
    nested component schemas are just as reachable by a caller)."""
    offenders: dict[str, list[str]] = {}
    for name, obj in vars(mcp_schemas).items():
        if not (isinstance(obj, type) and issubclass(obj, BaseModel) and obj is not BaseModel):
            continue
        if obj.__module__ != mcp_schemas.__name__:
            # Only classes actually DEFINED in app.mcp.schemas are this
            # module's own output surface -- domain models imported here
            # (e.g. app.schemas.analyst.AnalystOutput) are used only as
            # INPUT types to the *_to_mcp_output mapping functions and are
            # never themselves returned to an MCP caller.
            continue
        matches = [
            field_name
            for field_name in obj.model_fields
            if any(sub in field_name.lower() for sub in _FORBIDDEN_OUTPUT_FIELD_SUBSTRINGS)
        ]
        if matches:
            offenders[name] = matches
    assert not offenders, offenders


# =====================================================================
# 4. Fixed operational-event vocabulary, restricted to app/mcp/ (D15)
# =====================================================================


def _is_log_event_call(func: ast.expr) -> bool:
    return (isinstance(func, ast.Name) and func.id == "log_event") or (
        isinstance(func, ast.Attribute) and func.attr == "log_event"
    )


def _log_event_calls(source: str) -> list[ast.Call]:
    tree = ast.parse(source)
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and _is_log_event_call(node.func)
    ]


def _event_literal(node: ast.Call) -> str | None:
    if (
        len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    ):
        return node.args[1].value
    for keyword in node.keywords:
        if keyword.arg == "event" and isinstance(keyword.value, ast.Constant) and isinstance(
            keyword.value.value, str
        ):
            return keyword.value.value
    return None


def test_every_log_event_call_under_app_mcp_uses_only_the_three_approved_event_literals() -> None:
    offenders: dict[str, list[str | None]] = {}
    for path in sorted(_APP_MCP_DIR.rglob("*.py")):
        calls = _log_event_calls(path.read_text(encoding="utf-8"))
        literals = [_event_literal(call) for call in calls]
        bad = [literal for literal in literals if literal not in _APPROVED_MCP_EVENT_LITERALS]
        if bad:
            offenders[str(path)] = bad
    assert not offenders, offenders


def test_no_log_event_call_under_app_mcp_passes_caller_controlled_metadata() -> None:
    """Every ``log_event(...)`` call site under ``app/mcp/`` must pass only
    approved keyword arguments -- never ``arguments``/``tool_name``/
    ``assessment_id`` or any other dynamic, caller-controlled metadata."""
    offenders: dict[str, list[str]] = {}
    for path in sorted(_APP_MCP_DIR.rglob("*.py")):
        calls = _log_event_calls(path.read_text(encoding="utf-8"))
        for call in calls:
            unapproved = [
                kw.arg
                for kw in call.keywords
                if kw.arg is not None and kw.arg not in _APPROVED_LOG_EVENT_KEYWORDS
            ]
            if unapproved:
                offenders.setdefault(str(path), []).extend(unapproved)
    assert not offenders, offenders


# =====================================================================
# 5. tool_call_id never returned, extended to all six tools (D14)
# =====================================================================


def _memory_runtime() -> McpRuntime:
    from app.adapters.memory import build_in_memory_repository_bundle
    from app.adapters.memory_analyst import build_in_memory_analyst_repository_bundle
    from app.adapters.memory_retrieval import build_in_memory_retrieval_repository_bundle

    return McpRuntime(
        backend="memory",
        memory_bundle=build_in_memory_repository_bundle(),
        engine=None,
        session_factory=None,
        memory_retrieval_bundle=build_in_memory_retrieval_repository_bundle(),
        memory_analyst_bundle=build_in_memory_analyst_repository_bundle(),
    )


def _ctx(runtime: McpRuntime) -> Any:
    from types import SimpleNamespace

    return SimpleNamespace(lifespan_context=runtime)


def _params(name: str, arguments: dict[str, object] | None = None) -> Any:
    import mcp_types as types

    return types.CallToolRequestParams(name=name, arguments=arguments)


@pytest.mark.parametrize(
    "tool_name,arguments",
    [
        ("get_system_readiness", {}),
        ("get_assessment", {"assessment_id": str(uuid4())}),
        ("list_assessments", {}),
        ("get_review_packet", {"assessment_id": str(uuid4())}),
        ("get_human_review_disposition", {"assessment_id": str(uuid4())}),
        ("get_audit_history", {"assessment_id": str(uuid4())}),
    ],
)
async def test_tool_call_id_is_never_returned_for_any_of_the_six_tools(
    tool_name: str, arguments: dict[str, object]
) -> None:
    """Extends the existing single-tool proof (``test_tool_call_completed_event.py``,
    which exercises only ``get_system_readiness``) to all six tools,
    including the not-found/error-result paths for the identifier-based
    tools -- proving the property holds regardless of success or error."""
    runtime = _memory_runtime()
    result = await _handle_call_tool(_ctx(runtime), _params(tool_name, arguments))
    for block in result.content:
        assert "tool_call_id" not in block.text  # type: ignore[union-attr]


# =====================================================================
# 6. correlation_id / tool_call_id deterministic separation (D14)
# =====================================================================


async def test_mcp_call_never_acquires_an_ambient_correlation_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert get_correlation_id() is None
    runtime = _memory_runtime()
    with caplog.at_level(logging.INFO, logger="app.mcp"):
        await _handle_call_tool(_ctx(runtime), _params("get_system_readiness", {}))

    assert get_correlation_id() is None
    completed = [r for r in caplog.records if r.name == "app.mcp"]
    assert len(completed) == 1
    payload = JsonFormatter().format(completed[0])
    import json

    assert "correlation_id" not in json.loads(payload)


async def test_mcp_call_does_not_reset_or_overwrite_a_pre_existing_correlation_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Non-interference proof: an ambient correlation_id (as would exist if
    an MCP call somehow executed inside an active HTTP request's context --
    not how this system is actually deployed, but a defense-in-depth
    check) is left completely untouched by an MCP tool call."""
    token = _set_correlation_id("PRE_EXISTING_CORRELATION_SENTINEL")
    try:
        runtime = _memory_runtime()
        with caplog.at_level(logging.INFO, logger="app.mcp"):
            await _handle_call_tool(_ctx(runtime), _params("get_system_readiness", {}))
        assert get_correlation_id() == "PRE_EXISTING_CORRELATION_SENTINEL"
    finally:
        _reset_correlation_id(token)
    assert get_correlation_id() is None
