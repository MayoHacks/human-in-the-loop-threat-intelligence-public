"""Live-network smoke test for ``AnthropicAnalystProvider`` (Phase 6 Task
6F, ADR-0014 D4) against the real Anthropic API.

**Skipped by default.** Every test in this module is skipped unless both
``ANTHROPIC_API_KEY`` and ``ANALYST_MODEL_ID`` are set in the environment --
this file is the one place in the whole test suite that makes a real,
billed network call, and the repository's default test run (no credential of
any kind, ADR-0014 D3) must never depend on it. To run it locally::

    ANTHROPIC_API_KEY=sk-ant-... ANALYST_MODEL_ID=claude-haiku-4-5 \\
        uv run pytest backend/tests/integration/test_anthropic_provider_live.py -v

``ANALYST_MODEL_ID`` must name a model that supports structured outputs
(``output_config.format``) -- see the Anthropic API's structured-outputs
documentation for the current supported-model list. A small, cheap model
(e.g. ``claude-haiku-4-5``) is sufficient to exercise this pipeline and keeps
the cost of running this file low.

Scope deliberately kept to genuinely live-only assertions -- structural
request/response-shaping behavior (already fully covered against a fake
client, with zero network dependency and zero flakiness) lives in
``tests/unit/analyst/test_anthropic_provider_structural.py``; persistence/
audit/orchestration wiring lives in
``tests/integration/test_anthropic_provider_integration.py``. This file only
proves the real ``anthropic`` SDK round trip actually produces a response
this codebase's own normalization/verification pipeline accepts.

No assertion in this file pins the model's own *verification outcome*
(``VerificationResult.overall_status``) to a specific value -- a real
model's output is not guaranteed to satisfy every deterministically-checked
grounding rule on every run, and that variability is not this file's concern
(``GroundingVerifier``'s own exhaustive fixture-based positive/negative
matrix, run with zero network dependency, is
``tests/unit/analyst/test_verifier.py``). This file only asserts that
verification *runs to completion* over a real response.

Every claim/citation/entity referenced in the fixture request sent to the
live API is fully synthetic, per ``docs/safety-and-scope.md``.
"""

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.analyst.context_builder import build_analyst_generation_request
from app.analyst.providers.anthropic import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    AnthropicAnalystProvider,
)
from app.analyst.verifier import GROUNDING_VERIFIER_VERSION, verify
from app.schemas.analyst import ANALYST_DISCLOSURE_TEXT, AnalystContextBudget, VerificationResult
from app.schemas.provenance import Provenance
from tests.contract.test_analyst_provider_contract import assert_provider_conforms
from tests.fixtures.analyst.packet_fixtures import build_fixture_bundle
from tests.fixtures.analyst.verifier_fixtures import make_evidence_bundle

_REQUIRED_ENV_VARS = ("ANTHROPIC_API_KEY", "ANALYST_MODEL_ID")

pytestmark = pytest.mark.skipif(
    not all(os.environ.get(name) for name in _REQUIRED_ENV_VARS),
    reason=(
        "live Anthropic API test -- requires ANTHROPIC_API_KEY and "
        "ANALYST_MODEL_ID to be set; skipped by default (ADR-0014 D3: the "
        "default test run carries no credential of any kind)"
    ),
)

PROMPT_ID = "analyst_v1"
PROMPT_VERSION = "1.0"
LIVE_TEST_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _small_budget() -> AnalystContextBudget:
    # Small on purpose -- this is a real, billed API call. Bounds the prompt
    # and the requested max_tokens to keep every live test run cheap.
    return AnalystContextBudget(
        budget_version="live-test-budget-v1",
        max_claims=3,
        max_segments=3,
        max_output_tokens=1024,
    )


async def test_live_generate_narrative_returns_well_formed_result() -> None:
    packet, claims, citations, links = build_fixture_bundle()
    request = build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=_small_budget(),
    )

    provider = AnthropicAnalystProvider()
    result = await provider.generate_narrative(request)

    assert result.provider_id == PROVIDER_ID
    assert result.provider_adapter_version == PROVIDER_ADAPTER_VERSION
    assert result.provider_model_id
    assert result.finish_reason == "end_turn"
    assert result.token_usage_prompt is not None and result.token_usage_prompt > 0
    assert result.token_usage_completion is not None and result.token_usage_completion > 0
    assert result.latency_ms is not None and result.latency_ms >= 0

    available = set(request.available_citation_ids)
    for segment in result.segments:
        # Structurally guaranteed by the per-request json_schema enum
        # (app.analyst.providers.anthropic._segments_response_schema) --
        # asserting it here is a live end-to-end proof that the schema
        # constraint the API enforces server-side actually held.
        assert set(segment.cited_citation_ids) <= available


async def test_live_provider_conforms_to_shared_provider_contract() -> None:
    packet, claims, citations, links = build_fixture_bundle()
    request = build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=_small_budget(),
    )
    provider = AnthropicAnalystProvider()
    await assert_provider_conforms(provider, request)


async def test_live_response_abstains_cleanly_when_no_citations_are_available() -> None:
    """With an empty ``available_citation_ids`` set, the per-request schema's
    citation-id enum is empty, so a live response can never cite anything --
    this asserts that invariant holds against the real API rather than a
    fake client."""
    packet, _claims, citations, links = build_fixture_bundle()
    request = build_analyst_generation_request(
        packet,
        [],
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=_small_budget(),
    )
    assert request.available_citation_ids == ()

    provider = AnthropicAnalystProvider()
    result = await provider.generate_narrative(request)

    for segment in result.segments:
        assert segment.cited_citation_ids == ()


async def test_live_response_passes_through_full_hydration_and_verification() -> None:
    """End-to-end smoke test mirroring ``AnalystAgent``'s own hydration
    (Task 6E) and ``GroundingVerifier.verify()`` (Task 6C) steps by hand,
    over a genuine live response -- proving the real API's structured output
    is compatible with this codebase's own downstream pipeline, not just
    with ``AnalystGenerationResult`` construction."""
    from app.analyst.agent import _compute_normalized_output_hash
    from app.schemas.analyst import AnalystNarrativeSegment, AnalystOutput

    packet, claims, citations, links = build_fixture_bundle()
    budget = _small_budget()
    request = build_analyst_generation_request(
        packet, claims, citations, links, prompt_id=PROMPT_ID, prompt_version=PROMPT_VERSION,
        context_budget=budget,
    )
    provider = AnthropicAnalystProvider()
    generation_result = await provider.generate_narrative(request)

    output_id = uuid4()
    segments = tuple(
        AnalystNarrativeSegment(
            segment_id=uuid4(),
            sequence_index=index,
            segment_kind=draft.segment_kind,
            text=draft.text,
            cited_citation_ids=draft.cited_citation_ids,
        )
        for index, draft in enumerate(generation_result.segments)
    )
    output = AnalystOutput(
        output_id=output_id,
        schema_version="1.0",
        human_review_packet_id=packet.packet_id,
        attempt_id=uuid4(),
        segments=segments,
        should_abstain=packet.should_abstain,
        abstention_reason_codes=tuple(packet.abstention_reason_codes),
        uncertainty_lower=packet.uncertainty_lower,
        uncertainty_upper=packet.uncertainty_upper,
        provider_id=generation_result.provider_id,
        provider_adapter_version=generation_result.provider_adapter_version,
        provider_model_id=generation_result.provider_model_id,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_builder_version=request.context_builder_version,
        generator_version="anthropic-live-test-v1",
        input_context_hash=request.input_context_hash,
        normalized_output_hash=_compute_normalized_output_hash(segments),
        finish_reason=generation_result.finish_reason,
        provider_request_id=generation_result.provider_request_id,
        token_usage_prompt=generation_result.token_usage_prompt,
        token_usage_completion=generation_result.token_usage_completion,
        token_usage_total=generation_result.token_usage_total,
        latency_ms=generation_result.latency_ms,
        is_synthetic=True,
        provenance=Provenance(
            source_system="anthropic-live-test",
            source_id=str(output_id),
            retrieved_or_ingested_at=LIVE_TEST_TIME,
        ),
        created_at=LIVE_TEST_TIME,
        disclosure=ANALYST_DISCLOSURE_TEXT,
        checksum="live-test-checksum-placeholder",
    )

    evidence_bundle = make_evidence_bundle()
    verification_id = uuid4()
    verification = verify(
        analyst_output=output,
        human_review_packet=packet,
        claims=tuple(claims),
        citations=tuple(citations),
        claim_evidence_links=tuple(links),
        evidence_bundle=evidence_bundle,
        context_budget=budget,
        resolved_explanation_id=packet.explanation_id,
        verifier_version=GROUNDING_VERIFIER_VERSION,
        verification_id=verification_id,
        created_at=LIVE_TEST_TIME,
        provenance=Provenance(
            source_system="anthropic-live-test",
            source_id=str(verification_id),
            retrieved_or_ingested_at=LIVE_TEST_TIME,
        ),
        disclosure=ANALYST_DISCLOSURE_TEXT,
    )

    assert isinstance(verification, VerificationResult)
    assert verification.analyst_output_id == output_id
    assert len(verification.checks) == 19
