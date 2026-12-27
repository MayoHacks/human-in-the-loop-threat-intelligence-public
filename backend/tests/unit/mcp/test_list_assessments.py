"""Focused tests for the ``list_assessments`` MCP tool (ADR-0020 D5, Task
13C sections G/H/T).

Exercises ``app.mcp.tools.list_assessments`` directly (bound/prefix
behavior) and ``app.mcp.server._dispatch_tool_call`` (input-validation
boundary): the ``limit`` bound is applied AFTER the underlying unbounded
``ListAssessments.execute()`` read, never inside the service/repository
call itself, and the returned, bounded result is a deterministic PREFIX of
that unbounded read -- not merely a count assertion.
"""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.adapters.memory import build_in_memory_repository_bundle
from app.mcp import tools
from app.mcp.schemas import AssessmentSummaryOutput, ListAssessmentsInput
from app.mcp.server import McpRuntime, _dispatch_tool_call
from app.services.assessments import ListAssessments
from tests.unit.schemas.factories import make_assessment


def _memory_runtime() -> McpRuntime:
    return McpRuntime(
        backend="memory",
        memory_bundle=build_in_memory_repository_bundle(),
        engine=None,
        session_factory=None,
    )


async def _seed(runtime: McpRuntime, count: int) -> None:
    assert runtime.memory_bundle is not None
    for _ in range(count):
        await runtime.memory_bundle.assessments.add(make_assessment(assessment_id=uuid4()))


# --- default/bound behavior --------------------------------------------------


async def test_default_limit_returns_at_most_fifty() -> None:
    runtime = _memory_runtime()
    await _seed(runtime, 75)
    assert runtime.memory_bundle is not None
    service = ListAssessments(runtime.memory_bundle.assessments)

    result = await tools.list_assessments(service, ListAssessmentsInput())

    assert len(result) == 50
    assert all(isinstance(item, AssessmentSummaryOutput) for item in result)


async def test_limit_one_returns_exactly_one() -> None:
    runtime = _memory_runtime()
    await _seed(runtime, 10)
    assert runtime.memory_bundle is not None
    service = ListAssessments(runtime.memory_bundle.assessments)

    result = await tools.list_assessments(service, ListAssessmentsInput(limit=1))

    assert len(result) == 1


async def test_limit_two_hundred_is_accepted_and_returns_up_to_two_hundred() -> None:
    runtime = _memory_runtime()
    await _seed(runtime, 10)
    assert runtime.memory_bundle is not None
    service = ListAssessments(runtime.memory_bundle.assessments)

    result = await tools.list_assessments(service, ListAssessmentsInput(limit=200))

    assert len(result) == 10


async def test_result_is_the_deterministic_prefix_of_the_unbounded_service_result() -> None:
    """Section H's hard requirement: for a source list containing MORE THAN
    200 assessments, the returned, bounded data must equal the exact
    prefix of the unbounded ``ListAssessments.execute()`` result -- proving
    the underlying read really is unbounded and the tool truncates
    afterward, never merely asserting a returned count."""
    runtime = _memory_runtime()
    await _seed(runtime, 205)
    assert runtime.memory_bundle is not None
    service = ListAssessments(runtime.memory_bundle.assessments)

    unbounded = await service.execute()
    assert len(unbounded) == 205

    bounded = await tools.list_assessments(service, ListAssessmentsInput(limit=200))

    assert len(bounded) == 200
    assert [item.assessment_id for item in bounded] == [
        assessment.assessment_id for assessment in unbounded[:200]
    ]


# --- input-validation boundary (via _dispatch_tool_call) ---------------------


async def test_limit_two_hundred_and_one_is_rejected() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, "list_assessments", {"limit": 201})
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]


async def test_limit_zero_is_rejected() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, "list_assessments", {"limit": 0})
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]


async def test_negative_limit_is_rejected() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, "list_assessments", {"limit": -1})
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]


async def test_unexpected_field_is_rejected_via_extra_forbid() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(
        runtime, "list_assessments", {"limit": 10, "unexpected": "value"}
    )
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]


def test_schema_rejects_out_of_bounds_limits_directly() -> None:
    with pytest.raises(ValidationError):
        ListAssessmentsInput(limit=0)
    with pytest.raises(ValidationError):
        ListAssessmentsInput(limit=-1)
    with pytest.raises(ValidationError):
        ListAssessmentsInput(limit=201)
    ListAssessmentsInput(limit=200)
    ListAssessmentsInput(limit=1)


# --- via _dispatch_tool_call success path ------------------------------------


async def test_dispatch_tool_call_returns_bounded_items_envelope() -> None:
    runtime = _memory_runtime()
    await _seed(runtime, 3)
    result = await _dispatch_tool_call(runtime, "list_assessments", {"limit": 2})
    assert result.is_error is False
    assert isinstance(result.structured_content, dict)
    assert len(result.structured_content["items"]) == 2
