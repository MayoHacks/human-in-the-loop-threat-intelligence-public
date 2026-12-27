"""Focused tests for the ``get_human_review_disposition`` MCP tool
(ADR-0020 D5/D6).

Exercises ``app.mcp.tools.get_human_review_disposition`` directly and
``app.mcp.server._dispatch_tool_call`` (input-validation boundary): the
FULL ``HumanReview`` history is returned (never
``current_disposition()``/a synthetic live decision), the empty-list case
(never mapped to ``record_not_found``), that ``reviewer_id`` is never an
accepted input field, and that ``ESCALATED`` is preserved as a non-terminal
disposition in the returned history (never specially collapsed/filtered).
"""

from datetime import timedelta
from uuid import uuid4

from app.adapters.memory import build_in_memory_repository_bundle
from app.mcp import tools
from app.mcp.schemas import GetHumanReviewDispositionInput, HumanReviewOutput
from app.mcp.server import McpRuntime, _dispatch_tool_call
from app.schemas.enums import ReviewStatus
from app.services import ListAssessmentReviews
from tests.unit.schemas.factories import SAMPLE_TIME, make_human_review


def _memory_runtime() -> McpRuntime:
    return McpRuntime(
        backend="memory",
        memory_bundle=build_in_memory_repository_bundle(),
        engine=None,
        session_factory=None,
    )


# --- empty-history semantics --------------------------------------------------


async def test_no_reviews_returns_empty_list_not_an_error() -> None:
    runtime = _memory_runtime()
    assert runtime.memory_bundle is not None
    service = ListAssessmentReviews(runtime.memory_bundle.reviews)

    result = await tools.get_human_review_disposition(
        service, GetHumanReviewDispositionInput(assessment_id=uuid4())
    )

    assert result == []


async def test_dispatch_tool_call_maps_empty_history_to_success_never_record_not_found() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(
        runtime, "get_human_review_disposition", {"assessment_id": str(uuid4())}
    )
    assert result.is_error is False
    assert result.structured_content == {"items": []}


# --- full-history semantics: multiple reviews, never a single live decision --


async def test_returns_full_review_history_not_only_the_current_disposition() -> None:
    runtime = _memory_runtime()
    assert runtime.memory_bundle is not None
    assessment_id = uuid4()
    earlier = make_human_review(
        assessment_id=assessment_id,
        decision=ReviewStatus.ESCALATED,
        escalation_reason="Needs a second opinion.",
        reviewed_at=SAMPLE_TIME,
    )
    later = make_human_review(
        assessment_id=assessment_id,
        decision=ReviewStatus.APPROVED,
        reviewed_at=SAMPLE_TIME + timedelta(minutes=5),
    )
    await runtime.memory_bundle.reviews.add(earlier)
    await runtime.memory_bundle.reviews.add(later)
    service = ListAssessmentReviews(runtime.memory_bundle.reviews)

    result = await tools.get_human_review_disposition(
        service, GetHumanReviewDispositionInput(assessment_id=assessment_id)
    )

    assert len(result) == 2
    review_ids = {output.review_id for output in result}
    assert review_ids == {earlier.review_id, later.review_id}
    assert all(isinstance(output, HumanReviewOutput) for output in result)


async def test_escalated_disposition_is_preserved_as_non_terminal_in_the_history() -> None:
    """ADR-0020 D6 (via the Task 13C implementation brief): ESCALATED stays non-terminal -- it
    appears in the returned history like any other disposition, never
    filtered out or treated as a final state by this read-only tool."""
    runtime = _memory_runtime()
    assert runtime.memory_bundle is not None
    assessment_id = uuid4()
    escalated = make_human_review(
        assessment_id=assessment_id,
        decision=ReviewStatus.ESCALATED,
        escalation_reason="Needs a second opinion.",
        reviewed_at=SAMPLE_TIME,
    )
    await runtime.memory_bundle.reviews.add(escalated)
    service = ListAssessmentReviews(runtime.memory_bundle.reviews)

    result = await tools.get_human_review_disposition(
        service, GetHumanReviewDispositionInput(assessment_id=assessment_id)
    )

    assert len(result) == 1
    assert result[0].decision == ReviewStatus.ESCALATED
    assert result[0].escalation_reason == "Needs a second opinion."


# --- HumanReview authority: read-only, never a decision-making path ---------


async def test_reading_disposition_history_does_not_add_or_remove_reviews() -> None:
    runtime = _memory_runtime()
    assert runtime.memory_bundle is not None
    assessment_id = uuid4()
    await runtime.memory_bundle.reviews.add(make_human_review(assessment_id=assessment_id))
    service = ListAssessmentReviews(runtime.memory_bundle.reviews)

    before = await runtime.memory_bundle.reviews.list_for_assessment(assessment_id)
    await tools.get_human_review_disposition(
        service, GetHumanReviewDispositionInput(assessment_id=assessment_id)
    )
    after = await runtime.memory_bundle.reviews.list_for_assessment(assessment_id)

    assert len(before) == len(after) == 1
    assert before[0].review_id == after[0].review_id


# --- input-validation boundary: no reviewer_id, malformed UUID, extra field -


async def test_reviewer_id_is_never_an_accepted_input_field() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(
        runtime,
        "get_human_review_disposition",
        {"assessment_id": str(uuid4()), "reviewer_id": "analyst-1"},
    )
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]


async def test_malformed_uuid_is_rejected() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(
        runtime, "get_human_review_disposition", {"assessment_id": "not-a-uuid"}
    )
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]


async def test_extra_field_is_rejected_via_extra_forbid() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(
        runtime,
        "get_human_review_disposition",
        {"assessment_id": str(uuid4()), "unexpected": "value"},
    )
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]
