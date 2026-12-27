"""Unit tests for ``app.analyst.providers.deterministic_template`` (ADR-0014
D3, Phase 6 Task 6B): shared contract conformance, hand-pinned fixture
output, byte-for-byte repeatability, citation discipline (including the
empty-``available_citation_ids`` abstention path), and the no-network-import
structural check.
"""

import ast
import inspect
from typing import Any

import app.analyst.providers.deterministic_template as deterministic_template_module
from app.analyst.context_builder import build_analyst_generation_request
from app.analyst.providers.deterministic_template import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    PROVIDER_MODEL_ID,
    DeterministicTemplateAnalystProvider,
)
from app.schemas.analyst import AnalystContextBudget, AnalystGenerationRequest, AnalystSegmentKind
from tests.contract.test_analyst_provider_contract import assert_provider_conforms
from tests.fixtures.analyst.packet_fixtures import (
    CITATION_1_ID,
    CITATION_2_ID,
    CITATION_3_ID,
    build_fixture_bundle,
)

PROMPT_ID = "analyst_v1"
PROMPT_VERSION = "1.0"


def make_budget(**overrides: Any) -> AnalystContextBudget:
    defaults: dict[str, Any] = {"budget_version": "budget-v1"}
    defaults.update(overrides)
    return AnalystContextBudget(**defaults)


def build_fixture_request(**budget_overrides: Any) -> AnalystGenerationRequest:
    packet, claims, citations, links = build_fixture_bundle()
    return build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(**budget_overrides),
    )


# --- shared contract conformance ---


async def test_conforms_to_shared_provider_contract() -> None:
    provider = DeterministicTemplateAnalystProvider()
    request = build_fixture_request()
    await assert_provider_conforms(provider, request)


# --- hand-pinned fixture output ---


async def test_hand_pinned_result_for_fixture_request() -> None:
    provider = DeterministicTemplateAnalystProvider()
    request = build_fixture_request()
    result = await provider.generate_narrative(request)

    assert result.provider_id == PROVIDER_ID
    assert result.provider_adapter_version == PROVIDER_ADAPTER_VERSION
    assert result.provider_model_id == PROVIDER_MODEL_ID
    assert result.finish_reason == "deterministic_complete"
    assert len(result.segments) == 1

    segment = result.segments[0]
    assert segment.segment_kind == AnalystSegmentKind.SUPPORTING_SYNTHESIS
    assert segment.cited_citation_ids == (CITATION_1_ID, CITATION_2_ID, CITATION_3_ID)
    assert segment.text == (
        "The retrieved evidence set includes 3 citation(s) supporting this assessment; "
        "see cited references for detail."
    )


async def test_abstention_path_for_empty_available_citation_ids() -> None:
    provider = DeterministicTemplateAnalystProvider()
    packet, _claims, citations, links = build_fixture_bundle()
    request = build_analyst_generation_request(
        packet,
        [],
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    assert request.available_citation_ids == ()

    result = await provider.generate_narrative(request)
    assert len(result.segments) == 1
    segment = result.segments[0]
    assert segment.segment_kind == AnalystSegmentKind.ABSTENTION_STATEMENT
    assert segment.cited_citation_ids == ()
    assert segment.text == "No grounded citation was available in scope for this assessment."


# --- repeatability ---


async def test_repeated_calls_produce_byte_for_byte_identical_results() -> None:
    provider = DeterministicTemplateAnalystProvider()
    request = build_fixture_request()
    result_1 = await provider.generate_narrative(request)
    result_2 = await provider.generate_narrative(request)
    assert result_1.model_dump() == result_2.model_dump()
    assert result_1 == result_2


# --- citation discipline ---


async def test_cited_citation_ids_are_subset_of_available_citation_ids_populated() -> None:
    provider = DeterministicTemplateAnalystProvider()
    request = build_fixture_request()
    result = await provider.generate_narrative(request)
    available = set(request.available_citation_ids)
    for segment in result.segments:
        assert set(segment.cited_citation_ids) <= available


async def test_cited_citation_ids_are_subset_of_available_citation_ids_empty() -> None:
    provider = DeterministicTemplateAnalystProvider()
    packet, _claims, citations, links = build_fixture_bundle()
    request = build_analyst_generation_request(
        packet,
        [],
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    result = await provider.generate_narrative(request)
    available = set(request.available_citation_ids)
    for segment in result.segments:
        assert set(segment.cited_citation_ids) <= available


async def test_max_segments_bounds_cited_citation_ids() -> None:
    provider = DeterministicTemplateAnalystProvider()
    request = build_fixture_request(max_segments=2)
    result = await provider.generate_narrative(request)
    assert len(request.available_citation_ids) == 2
    for segment in result.segments:
        assert len(segment.cited_citation_ids) <= 2


# --- no network/credential import ---


def test_module_never_imports_a_networking_or_provider_sdk_library() -> None:
    source = inspect.getsource(deterministic_template_module)
    tree = ast.parse(source)
    imported_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported_names.add(node.module)
    forbidden_prefixes = ("anthropic", "httpx", "requests", "urllib", "socket")
    for name in imported_names:
        assert not name.startswith(forbidden_prefixes), f"forbidden import found: {name}"
