"""Unit tests for ``app.analyst.context_builder`` (ADR-0014 D10, Phase 6
Task 6B): priority-order assembly, deterministic tie-break, ``max_claims``/
``max_segments`` truncation and disclosure, ``ContextBudgetExceededError``,
``input_context_hash`` reproducibility/sensitivity, and evaluation-truth
isolation.
"""

import ast
import inspect
from typing import Any
from uuid import UUID

import pytest

import app.analyst.context_builder as context_builder_module
from app.analyst.context_builder import (
    build_analyst_generation_request,
    compute_minimum_required_context_hash,
)
from app.analyst.errors import ContextBudgetExceededError
from app.schemas.analyst import AnalystContextBudget
from app.schemas.enums import EvidenceReliability
from app.schemas.metadata_visibility import EVALUATION_ONLY_FIELD_NAMES
from tests.fixtures.analyst.packet_fixtures import (
    CITATION_1_ID,
    CITATION_2_ID,
    CITATION_3_ID,
    CLAIM_HIGH_A_ID,
    CLAIM_HIGH_B_ID,
    CLAIM_MEDIUM_ID,
    build_fixture_bundle,
    make_citation,
    make_claim,
    make_packet,
)

PROMPT_ID = "analyst_v1"
PROMPT_VERSION = "1.0"


def make_budget(**overrides: Any) -> AnalystContextBudget:
    defaults: dict[str, Any] = {"budget_version": "budget-v1"}
    defaults.update(overrides)
    return AnalystContextBudget(**defaults)


# --- priority-order assembly ---


def test_priority_order_assembles_claims_by_support_level_then_citation_count() -> None:
    packet, claims, citations, links = build_fixture_bundle()
    request = build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    # Expected order per build_fixture_bundle's docstring: CLAIM_HIGH_A_ID
    # (HIGH, 2 citations) -> CLAIM_HIGH_B_ID (HIGH, 1 citation) ->
    # CLAIM_MEDIUM_ID (MEDIUM, 1 citation).
    assert str(CLAIM_HIGH_A_ID) in request.rendered_prompt
    idx_a = request.rendered_prompt.index(str(CLAIM_HIGH_A_ID))
    idx_b = request.rendered_prompt.index(str(CLAIM_HIGH_B_ID))
    idx_medium = request.rendered_prompt.index(str(CLAIM_MEDIUM_ID))
    assert idx_a < idx_b < idx_medium


def test_priority_order_deduplicated_citation_ids_match_expected_order() -> None:
    packet, claims, citations, links = build_fixture_bundle()
    request = build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    assert request.available_citation_ids == (CITATION_1_ID, CITATION_2_ID, CITATION_3_ID)


def test_core_assessment_and_disclosure_appear_in_rendered_prompt() -> None:
    packet, claims, citations, links = build_fixture_bundle()
    request = build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    assert "risk_score=0.6200" in request.rendered_prompt
    assert "risk_tier=high" in request.rendered_prompt
    assert str(packet.packet_id) in request.rendered_prompt


# --- deterministic tie-break ---


def test_tie_break_orders_equal_priority_claims_by_claim_id_ascending() -> None:
    packet = make_packet()
    citation = make_citation(citation_id=CITATION_1_ID)
    claim_low_id = make_claim(
        claim_id=UUID("d0000000-0000-4000-8000-000000000001"),
        support_level=EvidenceReliability.HIGH,
        supporting_citation_ids=[CITATION_1_ID],
        contradicting_citation_ids=[],
    )
    claim_high_id = make_claim(
        claim_id=UUID("d0000000-0000-4000-8000-000000000002"),
        support_level=EvidenceReliability.HIGH,
        supporting_citation_ids=[CITATION_1_ID],
        contradicting_citation_ids=[],
    )
    # Two claims tied on support_level and citation count -- only claim_id
    # differs. Order supplied here is [claim_high_id, claim_low_id]
    # (descending claim_id) to prove the builder re-derives ascending
    # claim_id order itself, never merely preserving input order.
    request = build_analyst_generation_request(
        packet,
        [claim_high_id, claim_low_id],
        [citation],
        [],
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    idx_low = request.rendered_prompt.index(str(claim_low_id.claim_id))
    idx_high = request.rendered_prompt.index(str(claim_high_id.claim_id))
    assert idx_low < idx_high


def test_tie_break_is_independent_of_input_list_order() -> None:
    packet = make_packet()
    citation = make_citation(citation_id=CITATION_1_ID)
    claim_low_id = make_claim(
        claim_id=UUID("d0000000-0000-4000-8000-000000000001"),
        support_level=EvidenceReliability.HIGH,
        supporting_citation_ids=[CITATION_1_ID],
        contradicting_citation_ids=[],
    )
    claim_high_id = make_claim(
        claim_id=UUID("d0000000-0000-4000-8000-000000000002"),
        support_level=EvidenceReliability.HIGH,
        supporting_citation_ids=[CITATION_1_ID],
        contradicting_citation_ids=[],
    )

    def build(order: list[Any]) -> str:
        return build_analyst_generation_request(
            packet,
            order,
            [citation],
            [],
            prompt_id=PROMPT_ID,
            prompt_version=PROMPT_VERSION,
            context_budget=make_budget(),
        ).rendered_prompt

    rendered_ascending_input = build([claim_low_id, claim_high_id])
    rendered_descending_input = build([claim_high_id, claim_low_id])
    assert rendered_ascending_input == rendered_descending_input


# --- max_claims truncation and disclosure ---


def test_max_claims_truncation_emits_disclosed_limitation_note() -> None:
    packet = make_packet()
    citation = make_citation(citation_id=CITATION_1_ID)
    many_claims = [
        make_claim(
            claim_id=UUID(f"e0000000-0000-4000-8000-{i:012d}"),
            support_level=EvidenceReliability.MEDIUM,
            supporting_citation_ids=[CITATION_1_ID],
            contradicting_citation_ids=[],
        )
        for i in range(15)
    ]
    budget = make_budget(max_claims=12)
    request = build_analyst_generation_request(
        packet,
        many_claims,
        [citation],
        [],
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=budget,
    )
    assert "3 claim(s)" in request.rendered_prompt
    assert "max_claims=12" in request.rendered_prompt
    # Only the first 12 (by ascending claim_id tie-break) appear.
    included_claim_ids = sorted(claim.claim_id for claim in many_claims)[:12]
    for claim_id in included_claim_ids:
        assert str(claim_id) in request.rendered_prompt
    for claim_id in sorted(claim.claim_id for claim in many_claims)[12:]:
        assert str(claim_id) not in request.rendered_prompt


def test_no_truncation_emits_no_omission_note() -> None:
    packet, claims, citations, links = build_fixture_bundle()
    request = build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    assert "No claims or citations were omitted" in request.rendered_prompt


# --- max_segments truncation ---


def test_max_segments_truncates_available_citation_ids() -> None:
    packet = make_packet()
    claim = make_claim(
        claim_id=CLAIM_HIGH_A_ID,
        support_level=EvidenceReliability.HIGH,
        supporting_citation_ids=[CITATION_1_ID, CITATION_2_ID, CITATION_3_ID],
        contradicting_citation_ids=[],
    )
    citations = [
        make_citation(
            citation_id=CITATION_1_ID, chunk_id=UUID("f0000000-0000-4000-8000-000000000001")
        ),
        make_citation(
            citation_id=CITATION_2_ID, chunk_id=UUID("f0000000-0000-4000-8000-000000000002")
        ),
        make_citation(
            citation_id=CITATION_3_ID, chunk_id=UUID("f0000000-0000-4000-8000-000000000003")
        ),
    ]
    budget = make_budget(max_segments=2)
    request = build_analyst_generation_request(
        packet,
        [claim],
        citations,
        [],
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=budget,
    )
    assert request.available_citation_ids == (CITATION_1_ID, CITATION_2_ID)
    assert "1 citation(s)" in request.rendered_prompt
    assert "max_segments=2" in request.rendered_prompt


# --- ContextBudgetExceededError ---


def test_context_budget_exceeded_when_minimum_context_does_not_fit() -> None:
    packet = make_packet(
        abstention_reason_codes=tuple(f"reason-code-{i}-padding-text" for i in range(200)),
    )
    tiny_budget = make_budget(max_output_tokens=256)
    with pytest.raises(ContextBudgetExceededError):
        build_analyst_generation_request(
            packet,
            [],
            [],
            [],
            prompt_id=PROMPT_ID,
            prompt_version=PROMPT_VERSION,
            context_budget=tiny_budget,
        )


def test_no_context_budget_exceeded_for_ordinary_packet() -> None:
    packet, claims, citations, links = build_fixture_bundle()
    # Should not raise.
    build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )


# --- input_context_hash reproducibility / sensitivity ---


def test_input_context_hash_is_reproducible() -> None:
    packet, claims, citations, links = build_fixture_bundle()
    request_1 = build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    request_2 = build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    assert request_1.input_context_hash == request_2.input_context_hash


def test_input_context_hash_is_sensitive_to_material_input_change() -> None:
    packet, claims, citations, links = build_fixture_bundle()
    request_1 = build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    changed_packet = make_packet(risk_score=0.99)
    request_2 = build_analyst_generation_request(
        changed_packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    assert request_1.input_context_hash != request_2.input_context_hash


def test_minimum_required_context_hash_is_reproducible() -> None:
    packet = make_packet()
    budget = make_budget()
    hash_1 = compute_minimum_required_context_hash(packet, budget)
    hash_2 = compute_minimum_required_context_hash(packet, budget)
    assert hash_1 == hash_2


def test_minimum_required_context_hash_is_sensitive_to_packet_change() -> None:
    packet = make_packet()
    changed_packet = make_packet(risk_score=0.99)
    budget = make_budget()
    hash_1 = compute_minimum_required_context_hash(packet, budget)
    hash_2 = compute_minimum_required_context_hash(changed_packet, budget)
    assert hash_1 != hash_2


# --- evaluation-truth isolation ---


def test_generation_request_never_carries_an_evaluation_only_field_name() -> None:
    packet, claims, citations, links = build_fixture_bundle()
    request = build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    field_names = set(type(request).model_fields.keys())
    assert field_names.isdisjoint(EVALUATION_ONLY_FIELD_NAMES)


def test_context_builder_module_never_imports_retrieval_evaluation() -> None:
    """Parses this module's own real import statements (not its prose
    docstrings, which are permitted to *name* the forbidden modules while
    documenting that they are never imported) and asserts none of them
    resolve to a forbidden package."""
    source = inspect.getsource(context_builder_module)
    tree = ast.parse(source)
    imported_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported_names.add(node.module)
    forbidden_prefixes = ("app.repositories", "app.services", "app.schemas.retrieval_evaluation")
    for name in imported_names:
        assert not name.startswith(forbidden_prefixes), f"forbidden import found: {name}"
