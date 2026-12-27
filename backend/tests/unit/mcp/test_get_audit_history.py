"""Focused tests for the ``get_audit_history`` MCP tool (ADR-0020 D5/D7).

Exercises ``app.mcp.tools.get_audit_history`` directly and
``app.mcp.server._dispatch_tool_call`` (input-validation boundary): the
empty-list case (never mapped to ``record_not_found``), the exact
``AuditEventOutput`` field mirror of ``AuditEventResponse``, and the
AuditEvent no-append proof (ADR-0020 D7) -- reading audit history must
never construct or append a new ``AuditEvent``.
"""

from uuid import uuid4

from app.adapters.memory import build_in_memory_repository_bundle
from app.mcp import tools
from app.mcp.schemas import AuditEventOutput, GetAuditHistoryInput
from app.mcp.server import McpRuntime, _dispatch_tool_call
from app.services.audit import GetAssessmentAuditHistory
from tests.unit.schemas.factories import make_audit_event


def _memory_runtime() -> McpRuntime:
    return McpRuntime(
        backend="memory",
        memory_bundle=build_in_memory_repository_bundle(),
        engine=None,
        session_factory=None,
    )


# --- empty-history semantics --------------------------------------------------


async def test_no_events_returns_empty_list_not_an_error() -> None:
    runtime = _memory_runtime()
    assert runtime.memory_bundle is not None
    service = GetAssessmentAuditHistory(runtime.memory_bundle.audit)

    result = await tools.get_audit_history(service, GetAuditHistoryInput(assessment_id=uuid4()))

    assert result == []


async def test_dispatch_tool_call_maps_empty_history_to_success_never_record_not_found() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(
        runtime, "get_audit_history", {"assessment_id": str(uuid4())}
    )
    assert result.is_error is False
    assert result.structured_content == {"items": []}


# --- populated case + field mirror -------------------------------------------


async def test_returns_events_for_the_matching_assessment_only() -> None:
    runtime = _memory_runtime()
    assert runtime.memory_bundle is not None
    assessment_id = uuid4()
    other_id = uuid4()
    matching = make_audit_event(subject_id=assessment_id)
    other = make_audit_event(subject_id=other_id)
    await runtime.memory_bundle.audit.append(matching)
    await runtime.memory_bundle.audit.append(other)
    service = GetAssessmentAuditHistory(runtime.memory_bundle.audit)

    result = await tools.get_audit_history(
        service, GetAuditHistoryInput(assessment_id=assessment_id)
    )

    assert len(result) == 1
    output = result[0]
    assert isinstance(output, AuditEventOutput)
    assert output.event_id == matching.event_id
    assert output.action == matching.action
    assert output.subject_id == assessment_id
    assert output.details == dict(matching.details)


# --- AuditEvent no-append proof (ADR-0020 D7) --------------------------------


async def test_reading_audit_history_never_appends_a_new_audit_event() -> None:
    runtime = _memory_runtime()
    assert runtime.memory_bundle is not None
    assessment_id = uuid4()
    await runtime.memory_bundle.audit.append(make_audit_event(subject_id=assessment_id))
    service = GetAssessmentAuditHistory(runtime.memory_bundle.audit)

    before = await runtime.memory_bundle.audit.list_all()
    await tools.get_audit_history(service, GetAuditHistoryInput(assessment_id=assessment_id))
    after = await runtime.memory_bundle.audit.list_all()

    assert len(before) == len(after) == 1
    assert [event.event_id for event in before] == [event.event_id for event in after]


async def test_dispatch_tool_call_reading_audit_history_never_appends_via_full_path() -> None:
    """Same no-append proof, through the real ``_dispatch_tool_call``
    protocol-level path (not merely the bare tool function)."""
    runtime = _memory_runtime()
    assert runtime.memory_bundle is not None
    assessment_id = uuid4()
    await runtime.memory_bundle.audit.append(make_audit_event(subject_id=assessment_id))

    before_count = len(await runtime.memory_bundle.audit.list_all())
    result = await _dispatch_tool_call(
        runtime, "get_audit_history", {"assessment_id": str(assessment_id)}
    )
    after_count = len(await runtime.memory_bundle.audit.list_all())

    assert result.is_error is False
    assert before_count == after_count == 1


# --- input-validation boundary ------------------------------------------------


async def test_malformed_uuid_is_rejected() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(
        runtime, "get_audit_history", {"assessment_id": "not-a-uuid"}
    )
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]


async def test_extra_field_is_rejected_via_extra_forbid() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(
        runtime, "get_audit_history", {"assessment_id": str(uuid4()), "unexpected": "value"}
    )
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]
