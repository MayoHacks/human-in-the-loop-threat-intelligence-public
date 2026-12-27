"""Integration tests wiring the real ``AnthropicAnalystProvider`` class
(Phase 6 Task 6F, ADR-0014 D4/D7) through ``app.services.analyst``'s
``resolve_configured_analyst_provider``/``GenerateAnalystNarrative`` --
persistence, audit, and the full ``AnalystAgent`` orchestration/
``GroundingVerifier`` pipeline -- using a fake, in-process network client
(``tests.unit.analyst.test_anthropic_provider_structural``'s duck-typed
fakes). No test in this file opens a real network connection or requires
``ANTHROPIC_API_KEY``.

Distinct from:

- ``tests/unit/analyst/test_anthropic_provider_structural.py`` -- exercises
  ``AnthropicAnalystProvider.generate_narrative`` in isolation (request
  shaping, response normalization, error mapping) without any orchestration,
  persistence, or audit layer.
- ``tests/integration/test_anthropic_provider_live.py`` -- exercises the real
  ``anthropic`` SDK against the live Anthropic API (skipped unless
  ``ANTHROPIC_API_KEY`` is set).

Mirrors ``tests/integration/test_generate_analyst_narrative_service.py``'s
identical persistence/audit assertion shape for the deterministic provider,
applied here to the real ``AnthropicAnalystProvider`` class instead of a bare
test-double ``AnalystModelProvider``.
"""

import ast
from collections.abc import Callable
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import anthropic
import pytest

from app.adapters.memory import InMemoryRepositoryBundle, build_in_memory_repository_bundle
from app.adapters.memory_analyst import (
    InMemoryAnalystRepositoryBundle,
    build_in_memory_analyst_repository_bundle,
)
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
    build_in_memory_retrieval_repository_bundle,
)
from app.analyst.errors import AnthropicCredentialMissingError, AnthropicModelIdMissingError
from app.analyst.interfaces import AnalystModelProvider
from app.analyst.providers.anthropic import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    AnthropicAnalystProvider,
)
from app.analyst.providers.deterministic_template import (
    PROVIDER_ADAPTER_VERSION as DETERMINISTIC_PROVIDER_ADAPTER_VERSION,
)
from app.analyst.providers.deterministic_template import PROVIDER_ID as DETERMINISTIC_PROVIDER_ID
from app.clock import FixedClock
from app.repositories.errors import RecordNotFoundError
from app.schemas.analyst import (
    AnalystSegmentKind,
    AttemptStatus,
    FailureCategory,
    VerificationStatus,
)
from app.schemas.enums import AuditAction
from app.services.analyst import (
    GenerateAnalystNarrative,
    default_analyst_context_budget,
    in_memory_analyst_repository_session_factory,
    resolve_configured_analyst_provider,
)
from app.services.analyst_commands import GenerateAnalystNarrativeCommand
from tests.fixtures.analyst.memory_seed import seed_human_review_packet_in_memory
from tests.unit.analyst.test_agent import FIXTURE_TIME, _SequentialIdFactory
from tests.unit.analyst.test_anthropic_provider_structural import (
    _FIXTURE_API_KEY,
    _FIXTURE_MODEL_ID,
    _FakeAsyncAnthropicClient,
    _FakeMessage,
    _FakeTextBlock,
    _text_response,
)

_ABSTENTION_RESPONSE = _text_response(
    [
        {
            "segment_kind": AnalystSegmentKind.ABSTENTION_STATEMENT.value,
            "text": "No grounded citation was available in scope for this assessment.",
            "cited_citation_ids": [],
        }
    ]
)


def _build_service(
    retrieval_bundle: InMemoryRetrievalRepositoryBundle,
    main_bundle: InMemoryRepositoryBundle,
    analyst_bundle: InMemoryAnalystRepositoryBundle,
    *,
    provider_factory: Callable[[], AnalystModelProvider],
    id_factory: Callable[[], UUID] | None = None,
) -> GenerateAnalystNarrative:
    return GenerateAnalystNarrative(
        human_review_packets=retrieval_bundle.human_review_packets,
        explanations=retrieval_bundle.explanations,
        evidence_bundles=retrieval_bundle.evidence_bundles,
        repository_session_factory=in_memory_analyst_repository_session_factory(analyst_bundle),
        audit=main_bundle.audit,
        clock=FixedClock(start=FIXTURE_TIME),
        id_factory=id_factory if id_factory is not None else _SequentialIdFactory(),
        provider_id=PROVIDER_ID,
        provider_adapter_version=PROVIDER_ADAPTER_VERSION,
        provider_factory=provider_factory,
        context_budget=default_analyst_context_budget(),
        prompt_id="analyst_v1",
        prompt_version="1.0",
    )


def _make_anthropic_provider(client: _FakeAsyncAnthropicClient) -> AnthropicAnalystProvider:
    """Constructs the real ``AnthropicAnalystProvider`` class with a fake,
    duck-typed ``client``. The ``cast`` only satisfies mypy's declared
    ``AsyncAnthropic | None`` parameter type -- no test in this file opens a
    real network connection."""
    return AnthropicAnalystProvider(
        api_key=_FIXTURE_API_KEY,
        model_id=_FIXTURE_MODEL_ID,
        client=cast(anthropic.AsyncAnthropic, client),
    )


# --- resolve_configured_analyst_provider dispatch ---------------------------


def test_resolve_configured_analyst_provider_defaults_to_deterministic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANALYST_PROVIDER", raising=False)
    provider_id, provider_adapter_version, factory = resolve_configured_analyst_provider()
    assert provider_id == DETERMINISTIC_PROVIDER_ID
    assert provider_adapter_version == DETERMINISTIC_PROVIDER_ADAPTER_VERSION
    assert factory().provider_id == DETERMINISTIC_PROVIDER_ID


def test_resolve_configured_analyst_provider_dispatches_to_anthropic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANALYST_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", _FIXTURE_API_KEY)
    monkeypatch.setenv("ANALYST_MODEL_ID", _FIXTURE_MODEL_ID)
    provider_id, provider_adapter_version, factory = resolve_configured_analyst_provider()
    assert provider_id == PROVIDER_ID
    assert provider_adapter_version == PROVIDER_ADAPTER_VERSION

    provider = factory()
    assert isinstance(provider, AnthropicAnalystProvider)
    assert provider.provider_id == PROVIDER_ID


def test_resolve_configured_analyst_provider_defers_credential_check_to_the_factory_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-0014 D7: reading ``ANALYST_PROVIDER`` never checks credentials --
    ``resolve_configured_analyst_provider()`` itself must not raise even when
    ``ANTHROPIC_API_KEY`` is unset; only calling the returned factory does."""
    monkeypatch.setenv("ANALYST_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("ANALYST_MODEL_ID", _FIXTURE_MODEL_ID)

    provider_id, _adapter_version, factory = resolve_configured_analyst_provider()
    assert provider_id == PROVIDER_ID
    with pytest.raises(AnthropicCredentialMissingError):
        factory()


def test_resolve_configured_analyst_provider_defers_model_id_check_to_the_factory_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANALYST_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", _FIXTURE_API_KEY)
    monkeypatch.delenv("ANALYST_MODEL_ID", raising=False)

    _provider_id, _adapter_version, factory = resolve_configured_analyst_provider()
    with pytest.raises(AnthropicModelIdMissingError):
        factory()


def test_app_services_analyst_module_never_imports_the_anthropic_provider_at_module_level() -> None:
    """AST-based structural check: ``from app.analyst.providers.anthropic
    import ...`` must appear only inside a function body (the ``"anthropic"``
    branch of ``resolve_configured_analyst_provider``), never at
    ``app.services.analyst``'s own module top level -- otherwise importing
    ``app.services.analyst`` would unconditionally require the optional
    ``anthropic`` package to be installed (ADR-0014 D4)."""
    import app.services.analyst as analyst_service_module

    source_path = Path(analyst_service_module.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))

    for node in tree.body:  # module-level statements ONLY -- not ast.walk
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            assert not node.module.startswith("app.analyst.providers.anthropic"), (
                f"module-level import of {node.module!r} found in "
                f"{source_path} -- must be function-local"
            )


# --- full agent/service pipeline with the real provider class --------------


async def test_successful_generation_through_real_anthropic_provider_class() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)

    fake_client = _FakeAsyncAnthropicClient(response=_ABSTENTION_RESPONSE)
    service = _build_service(
        retrieval_bundle,
        main_bundle,
        analyst_bundle,
        provider_factory=lambda: _make_anthropic_provider(fake_client),
    )
    command = GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
    result = await service.execute(command)

    assert result.attempt.status is AttemptStatus.SUCCEEDED
    assert result.attempt.provider_id == PROVIDER_ID
    assert result.output is not None
    assert result.output.provider_id == PROVIDER_ID
    assert result.output.provider_model_id == "fixture-served-model"
    assert len(result.output.segments) == 1
    assert result.output.segments[0].segment_kind == AnalystSegmentKind.ABSTENTION_STATEMENT
    assert result.verification is not None
    assert (
        result.verification.overall_status is VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES
    )
    assert len(fake_client.messages.calls) == 1

    stored_attempt = await analyst_bundle.generation_attempts.get(result.attempt.attempt_id)
    assert stored_attempt == result.attempt
    stored_output = await analyst_bundle.analyst_outputs.get(result.output.output_id)
    assert stored_output == result.output
    stored_verification = await analyst_bundle.verification_results.get(
        result.verification.verification_id
    )
    assert stored_verification == result.verification

    audit_events = await main_bundle.audit.list_for_subject(result.attempt.attempt_id)
    assert len(audit_events) == 1
    assert audit_events[0].action is AuditAction.ANALYST_GENERATION_ATTEMPT_SUCCEEDED


async def test_rate_limited_generation_through_real_anthropic_provider_class() -> None:
    import anthropic
    import httpx2

    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)

    rate_limit_exc = anthropic.RateLimitError(
        "rate limited, do not retry with the same request payload",
        response=httpx2.Response(
            429, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        ),
        body=None,
    )
    fake_client = _FakeAsyncAnthropicClient(exception=rate_limit_exc)
    service = _build_service(
        retrieval_bundle,
        main_bundle,
        analyst_bundle,
        provider_factory=lambda: _make_anthropic_provider(fake_client),
    )
    command = GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
    result = await service.execute(command)

    assert result.attempt.status is AttemptStatus.FAILED
    assert result.attempt.failure_category is FailureCategory.PROVIDER_RATE_LIMITED
    assert result.output is None
    assert result.verification is None

    stored_attempt = await analyst_bundle.generation_attempts.get(result.attempt.attempt_id)
    assert stored_attempt == result.attempt
    with pytest.raises(RecordNotFoundError):
        await analyst_bundle.analyst_outputs.get(uuid4())

    audit_events = await main_bundle.audit.list_for_subject(result.attempt.attempt_id)
    assert len(audit_events) == 1
    assert audit_events[0].action is AuditAction.ANALYST_GENERATION_ATTEMPT_FAILED
    assert (
        audit_events[0].details["failure_category"] == FailureCategory.PROVIDER_RATE_LIMITED.value
    )
    # Never the raw SDK exception message, on either the persisted attempt or
    # the audit trail (ADR-0014 D6's diagnostic-message construction contract).
    assert "do not retry with the same request payload" not in (
        result.attempt.failure_detail or ""
    )
    assert "do not retry with the same request payload" not in str(audit_events[0].details)


async def test_credential_missing_through_real_anthropic_provider_class(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The construction-time failure path, exercised through
    ``resolve_configured_analyst_provider``'s own factory closure rather than
    a hand-built lambda -- the shape a real CLI invocation with
    ``ANALYST_PROVIDER=anthropic`` and no ``ANTHROPIC_API_KEY`` takes."""
    monkeypatch.setenv("ANALYST_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("ANALYST_MODEL_ID", _FIXTURE_MODEL_ID)

    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)

    provider_id, provider_adapter_version, provider_factory = resolve_configured_analyst_provider()
    service = GenerateAnalystNarrative(
        human_review_packets=retrieval_bundle.human_review_packets,
        explanations=retrieval_bundle.explanations,
        evidence_bundles=retrieval_bundle.evidence_bundles,
        repository_session_factory=in_memory_analyst_repository_session_factory(analyst_bundle),
        audit=main_bundle.audit,
        clock=FixedClock(start=FIXTURE_TIME),
        id_factory=_SequentialIdFactory(),
        provider_id=provider_id,
        provider_adapter_version=provider_adapter_version,
        provider_factory=provider_factory,
        context_budget=default_analyst_context_budget(),
        prompt_id="analyst_v1",
        prompt_version="1.0",
    )
    command = GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
    result = await service.execute(command)

    assert result.attempt.status is AttemptStatus.FAILED
    assert result.attempt.failure_category is FailureCategory.CREDENTIAL_MISSING
    assert result.output is None
    assert result.verification is None

    audit_events = await main_bundle.audit.list_for_subject(result.attempt.attempt_id)
    assert len(audit_events) == 1
    assert audit_events[0].action is AuditAction.ANALYST_GENERATION_ATTEMPT_FAILED


async def test_provider_response_invalid_through_real_anthropic_provider_class() -> None:
    """A malformed structured-output payload (invalid JSON) surfaces through
    the whole pipeline as ``PROVIDER_RESPONSE_INVALID``, never a raw
    exception escaping ``AnalystAgent.generate()``."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)

    malformed_response = _FakeMessage(content=[_FakeTextBlock("not valid json {")])
    fake_client = _FakeAsyncAnthropicClient(response=malformed_response)
    service = _build_service(
        retrieval_bundle,
        main_bundle,
        analyst_bundle,
        provider_factory=lambda: _make_anthropic_provider(fake_client),
    )
    command = GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
    result = await service.execute(command)

    assert result.attempt.status is AttemptStatus.FAILED
    assert result.attempt.failure_category is FailureCategory.PROVIDER_RESPONSE_INVALID
    assert result.output is None
    assert result.verification is None


async def test_grounding_verifier_failure_through_real_anthropic_provider_class() -> None:
    """A mocked Anthropic response that hydrates into a structurally valid
    ``AnalystOutput`` (schema-valid segment, real citation ids -- no
    out-of-bundle citation, which the per-request schema enum makes
    unreachable honestly) but trips a deterministic ``GroundingVerifier``
    check must still record the attempt as SUCCEEDED, never FAILED: a
    verification failure is never an attempt-invocation failure (ADR-0014
    D7). The segment text below contains "rationale" -- an
    ``EVALUATION_ONLY_FIELD_NAMES`` entry -- which trips
    ``PROHIBITED_FIELD_CHECK`` deterministically (mirrors
    ``test_verifier.py::test_prohibited_field_check_negative``'s identical
    fixture text) without needing any Pydantic-validation bypass, since this
    text passes ``AnalystNarrativeText``'s own constructor-time validation
    cleanly -- proving the lifecycle table's "Provider success, verifier
    FAILED" row holds identically regardless of which provider produced the
    output."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)

    prohibited_field_response = _text_response(
        [
            {
                "segment_kind": AnalystSegmentKind.SUPPORTING_SYNTHESIS.value,
                "text": (
                    "The qualitative rationale behind this assessment is documented "
                    "for review."
                ),
                "cited_citation_ids": [],
            }
        ]
    )
    fake_client = _FakeAsyncAnthropicClient(response=prohibited_field_response)
    service = _build_service(
        retrieval_bundle,
        main_bundle,
        analyst_bundle,
        provider_factory=lambda: _make_anthropic_provider(fake_client),
    )
    command = GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
    result = await service.execute(command)

    assert result.attempt.status is AttemptStatus.SUCCEEDED
    assert result.output is not None
    assert result.verification is not None
    assert result.verification.overall_status is VerificationStatus.FAILED


async def test_abstention_and_uncertainty_preserved_through_real_anthropic_provider_class() -> None:
    """``should_abstain``/``abstention_reason_codes``/``uncertainty_lower``/
    ``uncertainty_upper`` on ``AnalystOutput`` are copied verbatim from the
    ``HumanReviewPacket`` by ``AnalystAgent`` -- never influenced by anything
    the Anthropic provider's mocked response contains. The mocked response's
    segment deliberately carries no abstention/uncertainty information of its
    own (the schema/domain model gives the provider no field for that at
    all), so this proves the copy is packet-sourced, not provider-sourced."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(
        retrieval_bundle,
        main_bundle,
        packet_overrides={
            "should_abstain": True,
            "abstention_reason_codes": ("uncertainty_band_spans_threshold",),
            "uncertainty_lower": 0.2,
            "uncertainty_upper": 0.6,
        },
    )

    fake_client = _FakeAsyncAnthropicClient(response=_ABSTENTION_RESPONSE)
    service = _build_service(
        retrieval_bundle,
        main_bundle,
        analyst_bundle,
        provider_factory=lambda: _make_anthropic_provider(fake_client),
    )
    command = GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
    result = await service.execute(command)

    assert result.attempt.status is AttemptStatus.SUCCEEDED
    assert result.output is not None

    packet, _claims, _citations, _links = await retrieval_bundle.human_review_packets.get(
        packet_id
    )
    assert result.output.should_abstain == packet.should_abstain is True
    assert result.output.abstention_reason_codes == tuple(packet.abstention_reason_codes)
    assert result.output.abstention_reason_codes == ("uncertainty_band_spans_threshold",)
    assert result.output.uncertainty_lower == packet.uncertainty_lower == 0.2
    assert result.output.uncertainty_upper == packet.uncertainty_upper == 0.6
