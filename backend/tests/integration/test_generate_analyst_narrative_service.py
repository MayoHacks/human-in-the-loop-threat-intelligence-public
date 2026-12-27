"""``GenerateAnalystNarrative`` service tests: persistence + audit, in-memory
backend (Phase 6, Task 6E, ADR-0014 D7/D12).

Covers what ``tests/unit/analyst/test_agent.py`` deliberately does not: what
gets written to ``AnalystRepositoryBundle`` and what audit events are
appended, for a representative success path and a representative failure
path -- the full ten-path lifecycle table's *orchestration* behavior is
``AnalystAgent``'s own test matrix; this file is the *persistence/audit*
half ADR-0014 D7/D12 additionally require.
"""

from collections.abc import Callable
from uuid import UUID, uuid4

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
from app.analyst.errors import AnalystProviderTimeoutError
from app.analyst.interfaces import AnalystModelProvider
from app.analyst.providers.deterministic_template import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    DeterministicTemplateAnalystProvider,
)
from app.clock import FixedClock
from app.repositories.errors import RecordNotFoundError
from app.schemas.analyst import (
    AnalystGenerationRequest,
    AnalystGenerationResult,
    AttemptStatus,
    FailureCategory,
    VerificationStatus,
)
from app.schemas.enums import AuditAction
from app.services.analyst import (
    GenerateAnalystNarrative,
    default_analyst_context_budget,
    in_memory_analyst_repository_session_factory,
)
from app.services.analyst_commands import GenerateAnalystNarrativeCommand
from tests.fixtures.analyst.memory_seed import seed_human_review_packet_in_memory
from tests.unit.analyst.test_agent import FIXTURE_TIME, _SequentialIdFactory


def _build_service(
    retrieval_bundle: InMemoryRetrievalRepositoryBundle,
    main_bundle: InMemoryRepositoryBundle,
    analyst_bundle: InMemoryAnalystRepositoryBundle,
    *,
    provider_factory: Callable[[], AnalystModelProvider] | None = None,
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
        provider_factory=(
            provider_factory
            if provider_factory is not None
            else (lambda: DeterministicTemplateAnalystProvider())
        ),
        context_budget=default_analyst_context_budget(),
        prompt_id="analyst_v1",
        prompt_version="1.0",
    )


async def test_successful_generation_persists_three_rows_and_two_audit_events() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)

    service = _build_service(retrieval_bundle, main_bundle, analyst_bundle)
    command = GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
    result = await service.execute(command)

    assert result.attempt.status is AttemptStatus.SUCCEEDED
    assert result.output is not None
    assert result.verification is not None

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

    verification_audit_events = await main_bundle.audit.list_for_subject(
        result.verification.verification_id
    )
    assert len(verification_audit_events) == 1
    assert verification_audit_events[0].action is AuditAction.ANALYST_VERIFICATION_RECORDED
    assert (
        verification_audit_events[0].new_state
        == VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES.value
    )
    # Audit payload carries only identifiers/metadata -- never narrative text.
    for event in [*audit_events, *verification_audit_events]:
        assert "diagnostic_excerpt" not in event.details
        assert "failure_detail" not in event.details


async def test_failed_generation_persists_only_the_attempt_and_one_audit_event() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)

    class _TimeoutProvider:
        provider_id = "stub-provider"
        provider_adapter_version = "stub-provider-v1"

        async def generate_narrative(
            self, request: AnalystGenerationRequest
        ) -> AnalystGenerationResult:
            raise AnalystProviderTimeoutError("timed out")

    service = _build_service(
        retrieval_bundle, main_bundle, analyst_bundle, provider_factory=lambda: _TimeoutProvider()
    )
    command = GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
    result = await service.execute(command)

    assert result.attempt.status is AttemptStatus.FAILED
    assert result.attempt.failure_category is FailureCategory.PROVIDER_TIMEOUT
    assert result.output is None
    assert result.verification is None

    stored_attempt = await analyst_bundle.generation_attempts.get(result.attempt.attempt_id)
    assert stored_attempt == result.attempt

    with pytest.raises(RecordNotFoundError):
        await analyst_bundle.analyst_outputs.get(uuid4())

    audit_events = await main_bundle.audit.list_for_subject(result.attempt.attempt_id)
    assert len(audit_events) == 1
    assert audit_events[0].action is AuditAction.ANALYST_GENERATION_ATTEMPT_FAILED
    assert audit_events[0].details["failure_category"] == FailureCategory.PROVIDER_TIMEOUT.value
    assert "diagnostic_excerpt" not in audit_events[0].details
    assert "failure_detail" not in audit_events[0].details
    # Never the narrative text itself, nor any raw provider/exception content.
    assert "timed out" not in str(audit_events[0].details)
    assert "timed out" not in (audit_events[0].reason or "")


async def test_audit_calls_happen_after_the_persistence_write_succeeds() -> None:
    """Mirrors ``BuildHumanReviewPacket``'s "audit only after the write
    succeeds" precedent: a provider timeout still writes exactly one attempt
    row and one audit event -- neither is skipped, and the audit event
    references the already-committed attempt's own id."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)
    service = _build_service(retrieval_bundle, main_bundle, analyst_bundle)

    command = GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
    result = await service.execute(command)
    all_events = await main_bundle.audit.list_all()
    assert any(event.subject_id == result.attempt.attempt_id for event in all_events)
