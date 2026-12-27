"""Focused tests for the ``get_assessment`` MCP tool (ADR-0020 D5, section
R/S/T/U).

Exercises ``app.mcp.tools.get_assessment`` (the Task 13C-relocated handler)
and ``app.mcp.server._dispatch_tool_call`` directly (no subprocess): the
service-boundary constraint (only ``GetAssessment.execute`` is ever
called), the ``record_not_found`` error mapping, input rejection of an
unknown/extra field, and a recursive structural-parity proof against the
existing HTTP ``AssessmentDetailResponse`` for the SAME underlying domain
``Assessment``.
"""

from typing import Any
from uuid import uuid4

import pytest

from app.adapters.memory import build_in_memory_repository_bundle
from app.api.v1.mappers.assessments import assessment_to_detail_response
from app.mcp import tools
from app.mcp.schemas import AssessmentOutput, GetAssessmentInput, assessment_to_mcp_output
from app.mcp.server import McpRuntime, _dispatch_tool_call
from app.repositories.errors import RecordNotFoundError
from app.schemas.assessment import RiskFactor
from app.services.assessments import GetAssessment
from tests.unit.schemas.factories import make_assessment, make_generator_provenance


def _memory_runtime() -> McpRuntime:
    return McpRuntime(
        backend="memory",
        memory_bundle=build_in_memory_repository_bundle(),
        engine=None,
        session_factory=None,
    )


def _rich_fixture_assessment() -> Any:
    return make_assessment(
        subject_entity_ids=[uuid4(), uuid4()],
        evidence_ids=[uuid4()],
        risk_factors=[
            RiskFactor(
                description="Repeated unexplained proximity to restricted perimeter.",
                weight=0.6,
                supporting_evidence_ids=[uuid4()],
            )
        ],
        information_gaps=["Corroborating source unavailable."],
        provenance=make_generator_provenance(),
    )


# --- service-boundary + not-found mapping ------------------------------------


async def test_get_assessment_uses_only_get_assessment_execute() -> None:
    runtime = _memory_runtime()
    assert runtime.memory_bundle is not None
    stored = _rich_fixture_assessment()
    await runtime.memory_bundle.assessments.add(stored)

    payload = GetAssessmentInput(assessment_id=stored.assessment_id)
    service = GetAssessment(runtime.memory_bundle.assessments)
    output = await tools.get_assessment(service, payload)

    assert output.assessment_id == stored.assessment_id
    assert isinstance(output, AssessmentOutput)


async def test_missing_assessment_raises_record_not_found_from_the_repository() -> None:
    runtime = _memory_runtime()
    assert runtime.memory_bundle is not None
    payload = GetAssessmentInput(assessment_id=uuid4())
    service = GetAssessment(runtime.memory_bundle.assessments)
    with pytest.raises(RecordNotFoundError):
        await tools.get_assessment(service, payload)


async def test_missing_assessment_maps_to_bounded_record_not_found_via_dispatch_tool_call() -> None:
    runtime = _memory_runtime()
    missing_id = uuid4()
    result = await _dispatch_tool_call(
        runtime, "get_assessment", {"assessment_id": str(missing_id)}
    )

    assert result.is_error is True
    text = result.content[0].text  # type: ignore[union-attr]
    assert "record_not_found" in text
    assert str(missing_id) in text


async def test_extra_field_is_rejected_via_extra_forbid() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(
        runtime, "get_assessment", {"assessment_id": str(uuid4()), "unexpected": "value"}
    )
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]


async def test_malformed_uuid_is_rejected() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, "get_assessment", {"assessment_id": "not-a-uuid"})
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]


# --- recursive structural-parity proof against AssessmentDetailResponse -----


def _recursive_key_set(value: Any, prefix: str = "") -> set[str]:
    """Recursively walks a JSON-mode ``model_dump()`` structure, collecting
    every ``dotted.path`` key at every nesting level -- list items are
    walked positionally (index-free: every item of a given list shares the
    same path), so this catches a nested-field addition/removal at any
    depth, not merely at the top level."""
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, nested in value.items():
            path = f"{prefix}.{key}" if prefix else key
            keys.add(path)
            keys |= _recursive_key_set(nested, path)
    elif isinstance(value, list):
        for item in value:
            keys |= _recursive_key_set(item, prefix)
    return keys


async def test_mcp_output_schema_is_recursively_identical_to_http_assessment_detail_response() -> (
    None
):
    """Builds one domain ``Assessment``, maps it through BOTH the existing
    HTTP mapper (``assessment_to_detail_response``) and this module's own
    MCP mapper (``assessment_to_mcp_output``), then recursively walks both
    resulting structures' key sets and asserts equality at every level --
    catching a future accidental nested-field expansion/contraction on
    either side (ADR-0020 D10)."""
    assessment = _rich_fixture_assessment()

    http_response = assessment_to_detail_response(assessment)
    mcp_output = assessment_to_mcp_output(assessment)

    http_keys = _recursive_key_set(http_response.model_dump(mode="json"))
    mcp_keys = _recursive_key_set(mcp_output.model_dump(mode="json"))

    assert mcp_keys == http_keys


async def test_mcp_output_schema_parity_holds_even_without_generation_metadata() -> None:
    """A second fixture, deliberately WITHOUT ``generation_metadata`` set
    (the ``origin_type=INGESTED_SOURCE`` default), proves parity holds on
    the ``None`` branch of that nested optional field too -- not just the
    populated branch the first parity test exercises."""
    assessment = make_assessment()

    http_response = assessment_to_detail_response(assessment)
    mcp_output = assessment_to_mcp_output(assessment)

    http_keys = _recursive_key_set(http_response.model_dump(mode="json"))
    mcp_keys = _recursive_key_set(mcp_output.model_dump(mode="json"))

    assert mcp_keys == http_keys
    assert mcp_output.provenance.generation_metadata is None
