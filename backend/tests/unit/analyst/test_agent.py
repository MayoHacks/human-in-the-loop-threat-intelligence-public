"""``AnalystAgent`` orchestration tests covering ADR-0014 D7's full ten-path
lifecycle table (Phase 6, Task 6E).

Uses real 6B (context builder, prompt registry, deterministic provider) and
real 6C (``GroundingVerifier``) components wherever a real trigger is
genuinely constructible; test-double providers/provider-factories are used
specifically for the provider-construction/invocation failure paths and for
the verifier-``FAILED``/verifier-``PASSED`` paths (see the module-level notes
on each, and this task's final report for the full rationale).

``AnalystAgent`` performs no persistence and appends no audit event (see
``app.analyst.agent``'s module docstring) -- every test here exercises
``AnalystAgent.generate()`` directly and inspects the returned
``AnalystAgentResult``; persistence/audit are covered separately in
``tests/integration/test_generate_analyst_narrative_service.py``.
"""

import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from itertools import count
from uuid import UUID

import pytest

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_retrieval import build_in_memory_retrieval_repository_bundle
from app.analyst.agent import AnalystAgent, AnalystAgentResult
from app.analyst.errors import (
    AnalystProviderError,
    AnalystProviderRateLimitError,
    AnalystProviderResponseInvalidError,
    AnalystProviderTimeoutError,
    AnthropicCredentialMissingError,
    AnthropicModelIdMissingError,
)
from app.analyst.interfaces import AnalystModelProvider
from app.analyst.providers.deterministic_template import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    DeterministicTemplateAnalystProvider,
)
from app.clock import FixedClock
from app.schemas.analyst import (
    AnalystContextBudget,
    AnalystGenerationRequest,
    AnalystGenerationResult,
    AnalystNarrativeSegmentDraft,
    AnalystSegmentKind,
    AttemptStatus,
    FailureCategory,
    VerificationStatus,
)
from tests.fixtures.analyst.memory_seed import seed_human_review_packet_in_memory

FIXTURE_TIME = datetime(2026, 1, 1, tzinfo=UTC)


class _SequentialIdFactory:
    """Deterministic, reproducible ``id_factory`` -- returns
    ``UUID(int=n)`` for an internally incrementing ``n``, starting from a
    caller-chosen offset so two independently constructed factories can
    produce byte-for-byte identical sequences (reproducibility test)."""

    def __init__(self, start: int = 1) -> None:
        self._counter: Iterator[int] = count(start)

    def __call__(self) -> UUID:
        return UUID(int=next(self._counter))


class _StubProvider:
    """A test-double ``AnalystModelProvider`` -- either raises a
    caller-supplied exception, or returns a caller-supplied
    ``AnalystGenerationResult``. Tracks ``call_count`` for the
    exactly-one-invocation / no-hidden-retry tests."""

    provider_id = "stub-provider"
    provider_adapter_version = "stub-provider-v1"

    def __init__(
        self,
        *,
        result: AnalystGenerationResult | None = None,
        raise_error: Exception | None = None,
    ) -> None:
        self._result = result
        self._raise_error = raise_error
        self.call_count = 0

    async def generate_narrative(
        self, request: AnalystGenerationRequest
    ) -> AnalystGenerationResult:
        self.call_count += 1
        if self._raise_error is not None:
            raise self._raise_error
        assert self._result is not None
        return self._result


def _static_factory(provider: AnalystModelProvider) -> Callable[[], AnalystModelProvider]:
    calls = {"n": 0}

    def factory() -> AnalystModelProvider:
        calls["n"] += 1
        return provider

    factory.calls = calls  # type: ignore[attr-defined]
    return factory


def _raising_factory(exc: Exception) -> Callable[[], AnalystModelProvider]:
    def factory() -> AnalystModelProvider:
        raise exc

    return factory


async def _seed(packet_overrides: dict[str, object] | None = None) -> tuple[object, object, UUID]:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(
        retrieval_bundle, main_bundle, packet_overrides=packet_overrides
    )
    return retrieval_bundle, main_bundle, packet_id


_LONG_ABSTENTION_REASON_CODES = tuple(f"reason-code-{i}-padding-text-here" for i in range(40))


def _build_agent(
    retrieval_bundle: object,
    *,
    id_factory: Callable[[], UUID] | None = None,
    clock: FixedClock | None = None,
    provider_factory: Callable[[], AnalystModelProvider] | None = None,
    provider_id: str = PROVIDER_ID,
    provider_adapter_version: str = PROVIDER_ADAPTER_VERSION,
    context_budget: AnalystContextBudget | None = None,
) -> AnalystAgent:
    return AnalystAgent(
        human_review_packets=retrieval_bundle.human_review_packets,  # type: ignore[attr-defined]
        explanations=retrieval_bundle.explanations,  # type: ignore[attr-defined]
        evidence_bundles=retrieval_bundle.evidence_bundles,  # type: ignore[attr-defined]
        clock=clock if clock is not None else FixedClock(start=FIXTURE_TIME),
        id_factory=id_factory if id_factory is not None else _SequentialIdFactory(),
        provider_id=provider_id,
        provider_adapter_version=provider_adapter_version,
        provider_factory=(
            provider_factory
            if provider_factory is not None
            else _static_factory(DeterministicTemplateAnalystProvider())
        ),
        context_budget=context_budget if context_budget is not None else AnalystContextBudget(
            budget_version="test-budget-v1"
        ),
        prompt_id="analyst_v1",
        prompt_version="1.0",
    )


def _assert_failed(result: AnalystAgentResult, category: FailureCategory) -> None:
    assert result.attempt.status is AttemptStatus.FAILED
    assert result.attempt.failure_category is category
    assert result.attempt.failure_detail is not None
    assert result.attempt.analyst_output_id is None
    assert result.attempt.verification_id is None
    assert result.output is None
    assert result.verification is None


# --- pre-verification failure paths (7) -----------------------------------


async def test_context_budget_exceeded_failure_path() -> None:
    """No provider double needed at all -- a genuinely too-small
    ``max_output_tokens`` combined with a long ``abstention_reason_codes``
    list forces the real context builder to raise
    ``ContextBudgetExceededError`` before any provider call."""
    retrieval_bundle, _main, packet_id = await _seed(
        packet_overrides={"abstention_reason_codes": _LONG_ABSTENTION_REASON_CODES}
    )

    provider_factory = _static_factory(DeterministicTemplateAnalystProvider())
    agent = _build_agent(
        retrieval_bundle,
        provider_factory=provider_factory,
        context_budget=AnalystContextBudget(budget_version="tiny", max_output_tokens=256),
    )
    result = await agent.generate(packet_id)

    _assert_failed(result, FailureCategory.CONTEXT_BUDGET_EXCEEDED)
    assert result.attempt.provider_model_id is None
    assert result.attempt.failure_detail is not None
    assert "max_claims=" in result.attempt.failure_detail
    # Stage 2 never runs -- no provider call is made (ADR-0014 D7).
    assert provider_factory.calls["n"] == 0  # type: ignore[attr-defined]


async def test_credential_missing_failure_path() -> None:
    retrieval_bundle, _main, packet_id = await _seed()
    provider_factory = _raising_factory(AnthropicCredentialMissingError("missing"))
    agent = _build_agent(retrieval_bundle, provider_factory=provider_factory)
    result = await agent.generate(packet_id)
    _assert_failed(result, FailureCategory.CREDENTIAL_MISSING)


async def test_model_id_missing_failure_path() -> None:
    retrieval_bundle, _main, packet_id = await _seed()
    provider_factory = _raising_factory(AnthropicModelIdMissingError("missing"))
    agent = _build_agent(retrieval_bundle, provider_factory=provider_factory)
    result = await agent.generate(packet_id)
    _assert_failed(result, FailureCategory.MODEL_ID_MISSING)


async def test_provider_timeout_failure_path() -> None:
    retrieval_bundle, _main, packet_id = await _seed()
    provider = _StubProvider(raise_error=AnalystProviderTimeoutError("timed out"))
    agent = _build_agent(retrieval_bundle, provider_factory=_static_factory(provider))
    result = await agent.generate(packet_id)
    _assert_failed(result, FailureCategory.PROVIDER_TIMEOUT)
    assert result.attempt.failure_detail is not None
    assert re.fullmatch(r"provider call timed out after \d+ms\.", result.attempt.failure_detail)
    assert provider.call_count == 1


async def test_provider_rate_limited_failure_path() -> None:
    retrieval_bundle, _main, packet_id = await _seed()
    provider = _StubProvider(raise_error=AnalystProviderRateLimitError("rate limited"))
    agent = _build_agent(retrieval_bundle, provider_factory=_static_factory(provider))
    result = await agent.generate(packet_id)
    _assert_failed(result, FailureCategory.PROVIDER_RATE_LIMITED)


async def test_provider_response_invalid_at_provider_layer_failure_path() -> None:
    """``AnalystProviderResponseInvalidError`` raised by the provider's own
    adapter-layer parsing (layer 1 of D2's three-layer validation)."""
    retrieval_bundle, _main, packet_id = await _seed()
    provider = _StubProvider(raise_error=AnalystProviderResponseInvalidError("malformed"))
    agent = _build_agent(retrieval_bundle, provider_factory=_static_factory(provider))
    result = await agent.generate(packet_id)
    _assert_failed(result, FailureCategory.PROVIDER_RESPONSE_INVALID)


async def test_unknown_provider_error_failure_path() -> None:
    """A bare ``AnalystProviderError`` (not one of the five named subtypes)
    is this category's genuine trigger -- every named subtype already has
    its own dedicated category (ADR-0014 D7's restored 1:1 correspondence)."""
    retrieval_bundle, _main, packet_id = await _seed()
    provider = _StubProvider(raise_error=AnalystProviderError("unclassified"))
    agent = _build_agent(retrieval_bundle, provider_factory=_static_factory(provider))
    result = await agent.generate(packet_id)
    _assert_failed(result, FailureCategory.UNKNOWN_PROVIDER_ERROR)


async def test_provider_response_invalid_at_hydration_failure_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Domain-construction-validation failure (D2 layer 2) at Task 6E's own
    hydration step, distinct from the provider-adapter-layer trigger above.

    **Discovered non-blocking observation (documented in this task's final
    report, not a 6A-6D contract conflict):** a genuine ``ValidationError``
    at this exact hydration step is structurally very hard to construct from
    realistic provider output alone -- ``AnalystNarrativeSegmentDraft.text``
    already carries the identical ``AnalystNarrativeText`` validator
    ``AnalystNarrativeSegment.text`` does, so invalid text is already
    rejected at draft-construction time, *inside* the provider, before
    ``AnalystAgent`` ever sees it; and ``AnalystOutput``'s one cross-field
    validator (uncertainty-band ordering) mirrors an identical validator
    already present on ``HumanReviewPacket`` itself, so a genuinely invalid
    packet cannot reach this step either. This is a byproduct of layer 2
    already being enforced consistently upstream (arguably a *good* safety
    property), not a defect. This test therefore monkeypatches
    ``app.analyst.agent.AnalystNarrativeSegment`` to a stand-in that raises a
    genuine ``pydantic.ValidationError`` (obtained from a real failed
    construction elsewhere), proving ``AnalystAgent``'s own catch/mapping
    behavior at this step is correct, independent of whether a real trigger
    is constructible today."""
    from pydantic import ValidationError

    import app.analyst.agent as agent_module

    real_error: ValidationError | None = None
    try:
        AnalystContextBudget(budget_version="x", max_claims=999)
    except ValidationError as exc:
        real_error = exc
    assert real_error is not None

    def _raising_segment(*args: object, **kwargs: object) -> None:
        raise real_error

    monkeypatch.setattr(agent_module, "AnalystNarrativeSegment", _raising_segment)

    retrieval_bundle, _main, packet_id = await _seed()
    draft = AnalystNarrativeSegmentDraft(
        segment_kind=AnalystSegmentKind.ABSTENTION_STATEMENT,
        text="No grounded citation was available in scope for this assessment.",
        cited_citation_ids=(),
    )
    provider_result = AnalystGenerationResult(
        provider_id="stub-provider",
        provider_adapter_version="stub-provider-v1",
        provider_model_id="stub-model-v1",
        segments=(draft,),
        finish_reason="stub_complete",
        provider_request_id="req-123",
        token_usage_prompt=10,
        token_usage_completion=5,
        token_usage_total=15,
        latency_ms=42,
    )
    provider = _StubProvider(result=provider_result)
    agent = _build_agent(retrieval_bundle, provider_factory=_static_factory(provider))
    result = await agent.generate(packet_id)

    _assert_failed(result, FailureCategory.PROVIDER_RESPONSE_INVALID)
    # Result-derived fields ARE populated here -- unlike every pre-call
    # failure above, the provider call itself succeeded.
    assert result.attempt.provider_model_id == "stub-model-v1"
    assert result.attempt.provider_request_id == "req-123"
    assert result.attempt.token_usage_prompt == 10
    assert result.attempt.latency_ms == 42


# --- provider-success paths (3 verifier outcomes) --------------------------


async def test_provider_success_verifier_passed_with_unverified_properties_path() -> None:
    """The real deterministic provider against a packet with no linked
    citations produces an ``ABSTENTION_STATEMENT`` segment; every
    deterministic check trivially passes, but ``UNSUPPORTED_CLAIM_DETECTION``
    is always ``is_deterministically_checkable=False`` (ADR-0014 D8) --
    driving the expected steady-state ``PASSED_WITH_UNVERIFIED_PROPERTIES``,
    never a plain ``PASSED`` (see the next test's note)."""
    retrieval_bundle, _main, packet_id = await _seed()
    agent = _build_agent(retrieval_bundle)
    result = await agent.generate(packet_id)

    assert result.attempt.status is AttemptStatus.SUCCEEDED
    assert result.attempt.failure_category is None
    assert result.attempt.failure_detail is None
    assert result.output is not None
    assert result.verification is not None
    assert result.attempt.analyst_output_id == result.output.output_id
    assert result.attempt.verification_id == result.verification.verification_id
    expected_status = VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES
    assert result.verification.overall_status is expected_status


async def test_provider_success_verifier_failed_path() -> None:
    """A test-double provider citing a citation id absent from the packet's
    citation set (``CITATION_EXISTENCE``, deterministically checkable) drives
    a genuine verifier ``FAILED`` outcome. Per ADR-0014 D7, this must never
    retroactively fail the already-succeeded ``GenerationAttempt``."""
    retrieval_bundle, _main, packet_id = await _seed()
    bogus_citation_id = UUID(int=999999)
    draft = AnalystNarrativeSegmentDraft(
        segment_kind=AnalystSegmentKind.SUPPORTING_SYNTHESIS,
        text="This cites a citation that does not exist in the packet.",
        cited_citation_ids=(bogus_citation_id,),
    )
    provider_result = AnalystGenerationResult(
        provider_id="stub-provider",
        provider_adapter_version="stub-provider-v1",
        provider_model_id="stub-model-v1",
        segments=(draft,),
    )
    provider = _StubProvider(result=provider_result)
    agent = _build_agent(retrieval_bundle, provider_factory=_static_factory(provider))
    result = await agent.generate(packet_id)

    assert result.attempt.status is AttemptStatus.SUCCEEDED
    assert result.attempt.failure_category is None
    assert result.output is not None
    assert result.verification is not None
    assert result.verification.overall_status is VerificationStatus.FAILED
    failing_checks = [c for c in result.verification.checks if not c.passed]
    assert any(c.check_id.value == "citation_existence" for c in failing_checks)


async def test_provider_success_verifier_passed_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """**Discovered non-blocking observation (documented in this task's
    final report):** a plain ``VerificationStatus.PASSED`` overall status is
    structurally unreachable via the real, already-committed
    ``GroundingVerifier`` -- ``UNSUPPORTED_CLAIM_DETECTION`` unconditionally
    sets ``is_deterministically_checkable=False`` on every invocation (ADR-0014
    D8's own "documented inherent limitation, unchanged from the original
    design"), so ``_compute_overall_status`` can never return plain
    ``PASSED`` for any input. This exactly matches the ADR's own framing of
    ``PASSED_WITH_UNVERIFIED_PROPERTIES`` as "the expected steady state,
    never treated as a plain PASSED" -- not a defect to fix (6C is
    already-committed and out of this task's scope to alter). This test
    therefore monkeypatches ``app.analyst.agent.verify`` to return a
    hand-built ``VerificationResult`` with ``overall_status=PASSED``, proving
    ``AnalystAgent`` routes a ``PASSED`` result through identically to
    ``PASSED_WITH_UNVERIFIED_PROPERTIES`` -- ``GenerationAttempt.status`` is
    never derived from ``overall_status`` in either case."""
    from app.analyst.verifier import verify as real_verify
    from app.schemas.analyst import VerificationResult

    def _passed_verify(**kwargs: object) -> VerificationResult:
        real_result = real_verify(**kwargs)  # type: ignore[arg-type]
        return real_result.model_copy(update={"overall_status": VerificationStatus.PASSED})

    monkeypatch.setattr("app.analyst.agent.verify", _passed_verify)

    retrieval_bundle, _main, packet_id = await _seed()
    agent = _build_agent(retrieval_bundle)
    result = await agent.generate(packet_id)

    assert result.attempt.status is AttemptStatus.SUCCEEDED
    assert result.output is not None
    assert result.verification is not None
    assert result.verification.overall_status is VerificationStatus.PASSED


# --- no-hidden-retry / exactly-one-invocation ------------------------------


async def test_exactly_one_provider_invocation_on_success() -> None:
    retrieval_bundle, _main, packet_id = await _seed()
    provider = _StubProvider(
        result=AnalystGenerationResult(
            provider_id=PROVIDER_ID,
            provider_adapter_version=PROVIDER_ADAPTER_VERSION,
            provider_model_id="stub-model",
            segments=(
                AnalystNarrativeSegmentDraft(
                    segment_kind=AnalystSegmentKind.ABSTENTION_STATEMENT,
                    text="No grounded citation was available in scope for this assessment.",
                    cited_citation_ids=(),
                ),
            ),
        )
    )
    agent = _build_agent(retrieval_bundle, provider_factory=_static_factory(provider))
    result = await agent.generate(packet_id)
    assert result.attempt.status is AttemptStatus.SUCCEEDED
    assert provider.call_count == 1


async def test_no_hidden_retry_on_provider_failure() -> None:
    retrieval_bundle, _main, packet_id = await _seed()
    provider = _StubProvider(raise_error=AnalystProviderTimeoutError("timed out"))
    agent = _build_agent(retrieval_bundle, provider_factory=_static_factory(provider))
    await agent.generate(packet_id)
    assert provider.call_count == 1


# --- reproducibility (F-1) --------------------------------------------------


async def test_reproducibility_fixed_clock_and_id_factory_yield_identical_ids() -> None:
    retrieval_bundle, _main, packet_id = await _seed()

    async def _run() -> AnalystAgentResult:
        agent = _build_agent(
            retrieval_bundle,
            clock=FixedClock(start=FIXTURE_TIME),
            id_factory=_SequentialIdFactory(start=1),
        )
        return await agent.generate(packet_id)

    first = await _run()
    second = await _run()

    assert first.attempt.attempt_id == second.attempt.attempt_id
    assert first.attempt.created_at == second.attempt.created_at
    assert first.output is not None and second.output is not None
    assert first.output.output_id == second.output.output_id
    assert first.output.created_at == second.output.created_at
    assert [s.segment_id for s in first.output.segments] == [
        s.segment_id for s in second.output.segments
    ]
    assert first.verification is not None and second.verification is not None
    assert first.verification.verification_id == second.verification.verification_id
    assert first.output.checksum == second.output.checksum
    assert first.attempt.checksum == second.attempt.checksum


# --- abstention/uncertainty preservation ------------------------------------


async def test_abstention_and_uncertainty_preserved_verbatim_from_packet() -> None:
    """The packet abstains; a test-double provider draft that looks like a
    confident supporting synthesis cannot flip ``should_abstain`` -- Task 6E
    copies these four fields verbatim from the packet, never from the
    provider (ADR-0014 D2/D6)."""
    retrieval_bundle, _main, packet_id = await _seed(
        packet_overrides={
            "should_abstain": True,
            "abstention_reason_codes": ("insufficient_evidence",),
            "uncertainty_lower": 0.1,
            "uncertainty_upper": 0.9,
        }
    )

    draft = AnalystNarrativeSegmentDraft(
        segment_kind=AnalystSegmentKind.SUPPORTING_SYNTHESIS,
        text="This is a confident supporting synthesis segment.",
        cited_citation_ids=(),
    )
    provider = _StubProvider(
        result=AnalystGenerationResult(
            provider_id="stub-provider",
            provider_adapter_version="stub-provider-v1",
            provider_model_id="stub-model-v1",
            segments=(draft,),
        )
    )
    agent = _build_agent(retrieval_bundle, provider_factory=_static_factory(provider))
    result = await agent.generate(packet_id)

    assert result.output is not None
    assert result.output.should_abstain is True
    assert result.output.abstention_reason_codes == ("insufficient_evidence",)
    assert result.output.uncertainty_lower == 0.1
    assert result.output.uncertainty_upper == 0.9


# --- diagnostics-construction-contract enforcement --------------------------


async def test_every_failure_category_produces_a_registered_diagnostics_template_output() -> None:
    """Registry-membership check (not merely a length/validator check): for
    every ``FailureCategory`` this orchestration can produce, the persisted
    ``failure_detail`` is exactly a member of ``diagnostics.py``'s registered
    template outputs."""
    from app.analyst.diagnostics import build_failure_detail

    # CONTEXT_BUDGET_EXCEEDED
    retrieval_bundle, _main, packet_id = await _seed(
        packet_overrides={"abstention_reason_codes": _LONG_ABSTENTION_REASON_CODES}
    )
    budget = AnalystContextBudget(budget_version="tiny", max_output_tokens=256)
    agent = _build_agent(retrieval_bundle, context_budget=budget)
    result = await agent.generate(packet_id)
    expected = build_failure_detail(
        FailureCategory.CONTEXT_BUDGET_EXCEEDED,
        max_claims=budget.max_claims,
        max_segments=budget.max_segments,
    )
    assert result.attempt.failure_detail == expected

    # CREDENTIAL_MISSING / MODEL_ID_MISSING / PROVIDER_RATE_LIMITED /
    # PROVIDER_RESPONSE_INVALID / UNKNOWN_PROVIDER_ERROR -- fixed templates,
    # no substitution.
    for category, exc in (
        (FailureCategory.CREDENTIAL_MISSING, AnthropicCredentialMissingError("x")),
        (FailureCategory.MODEL_ID_MISSING, AnthropicModelIdMissingError("x")),
        (FailureCategory.PROVIDER_RATE_LIMITED, AnalystProviderRateLimitError("x")),
        (FailureCategory.PROVIDER_RESPONSE_INVALID, AnalystProviderResponseInvalidError("x")),
        (FailureCategory.UNKNOWN_PROVIDER_ERROR, AnalystProviderError("x")),
    ):
        retrieval_bundle2, _main2, packet_id2 = await _seed()
        agent2 = _build_agent(retrieval_bundle2, provider_factory=_raising_factory(exc))
        result2 = await agent2.generate(packet_id2)
        assert result2.attempt.failure_detail == build_failure_detail(category)
