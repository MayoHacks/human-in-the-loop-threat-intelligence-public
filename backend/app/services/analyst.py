"""Phase 6 analyst application services (ADR-0014, Task 6E).

``GenerateAnalystNarrative`` is the one mutating use case: it constructs an
``app.analyst.agent.AnalystAgent`` from real dependencies, calls
``agent.generate()`` (entirely in memory, no I/O beyond the trusted reads
``AnalystAgent`` itself performs and the one provider call), then --
mirroring ``app.services.review_packet.BuildHumanReviewPacket``'s own
"persist the aggregate, then append the audit event after that write
succeeds" precedent -- writes the result through Task 6D's
``AnalystRepositoryBundle`` in one transaction and appends the post-commit
audit event(s) via ``app.audit.analyst_events``.

``GetAnalystOutput``/``GetVerificationResult``/``ListGenerationAttempts``
are thin, read-only wrappers over Task 6D's repositories -- pure lookups,
per ``app.services.commands``'s convention, take a plain identifier
directly on ``execute`` rather than a Command DTO. None of the three
appends an audit event (mirrors ``GetHumanReviewPacket``'s identical
read-only convention).

CLI-only mutation boundary (ADR-0014 "API and CLI boundary" / D-API-CLI):
nothing in this module is ever wired into an HTTP route that accepts a
document or triggers generation -- ``GenerateAnalystNarrative`` is
constructed and invoked only from ``backend/scripts/generate_analyst_narrative.py``.
"""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Literal
from uuid import UUID

from app.analyst.agent import AnalystAgent, AnalystAgentResult
from app.analyst.interfaces import AnalystModelProvider
from app.analyst.providers.deterministic_template import (
    PROVIDER_ADAPTER_VERSION as DETERMINISTIC_PROVIDER_ADAPTER_VERSION,
)
from app.analyst.providers.deterministic_template import (
    PROVIDER_ID as DETERMINISTIC_PROVIDER_ID,
)
from app.analyst.providers.deterministic_template import DeterministicTemplateAnalystProvider
from app.audit.analyst_events import (
    analyst_generation_attempt_failed_event,
    analyst_generation_attempt_succeeded_event,
    analyst_verification_recorded_event,
)
from app.clock import Clock
from app.config import get_analyst_provider
from app.repositories.analyst_bundle import AnalystRepositoryBundle
from app.repositories.analyst_interfaces import (
    AnalystOutputRepository,
    GenerationAttemptRepository,
    VerificationResultRepository,
)
from app.repositories.interfaces import AuditRepository
from app.repositories.retrieval_interfaces import (
    EvidenceBundleRepository,
    ExplanationRepository,
    HumanReviewPacketRepository,
)
from app.schemas.analyst import (
    AnalystContextBudget,
    AnalystOutput,
    AttemptStatus,
    GenerationAttempt,
    VerificationResult,
)
from app.services.analyst_commands import GenerateAnalystNarrativeCommand

DEFAULT_ANALYST_PROMPT_ID = "analyst_v1"
DEFAULT_ANALYST_PROMPT_VERSION = "1.0"
DEFAULT_ANALYST_CONTEXT_BUDGET_VERSION = "budget-v1"
_DEFAULT_ACTOR = "analyst-agent"


def default_analyst_context_budget() -> AnalystContextBudget:
    """The Phase 6 default ``AnalystContextBudget`` -- ``budget_version``
    only; ``max_claims``/``max_segments``/``max_output_tokens`` use the
    schema's own ADR-0014 D10 defaults (12/24/2048)."""
    return AnalystContextBudget(budget_version=DEFAULT_ANALYST_CONTEXT_BUDGET_VERSION)


def resolve_configured_analyst_provider() -> tuple[str, str, Callable[[], AnalystModelProvider]]:
    """Resolves the real, non-test ``AnalystModelProvider`` wiring for
    whichever provider ``ANALYST_PROVIDER`` (``app.config
    .get_analyst_provider``) currently selects: ``"deterministic"`` ->
    ``DeterministicTemplateAnalystProvider``, ``"anthropic"`` -> Task 6F's
    ``AnthropicAnalystProvider``. ``get_analyst_provider()`` itself already
    raises ``UnknownAnalystProviderError`` for any other value, so this
    function's own two-branch dispatch is exhaustive.

    Reading ``get_analyst_provider()`` here (once, at service-construction
    time) only resolves *which provider class* configuration selects -- a
    cheap, credential-free string read, never a construction. The actual,
    potentially credential-checking instantiation happens per invocation,
    inside ``AnalystAgent.generate()``, via the returned ``provider_factory``
    closure -- never here (ADR-0014 D7's "never at DI/startup time" rule):
    the ``lambda`` below is returned unevaluated, so
    ``AnthropicCredentialMissingError``/``AnthropicModelIdMissingError`` (if
    either environment variable is unset) surfaces only when
    ``AnalystAgent.generate()`` later calls it, never from this function
    itself.

    ``app.analyst.providers.anthropic`` (and, transitively, the optional
    ``anthropic`` SDK it is the sole importer of, ADR-0014 D4) is imported
    lazily, inside the ``"anthropic"`` branch only -- never at this module's
    top level -- so importing ``app.services.analyst`` (and everything that
    already imports it: ``backend/scripts/generate_analyst_narrative.py`` in
    particular) never requires the ``anthropic`` package to be installed
    unless ``ANALYST_PROVIDER=anthropic`` is actually selected. Mirrors
    ``app.analyst.prompts._load_registered_template_content``'s identical
    function-local-import discipline for keeping a module's own import graph
    a leaf with respect to an optional/heavier dependency.
    """
    provider_name = get_analyst_provider()
    if provider_name == "anthropic":
        from app.analyst.providers.anthropic import (
            PROVIDER_ADAPTER_VERSION as ANTHROPIC_PROVIDER_ADAPTER_VERSION,
        )
        from app.analyst.providers.anthropic import PROVIDER_ID as ANTHROPIC_PROVIDER_ID
        from app.analyst.providers.anthropic import AnthropicAnalystProvider

        return (
            ANTHROPIC_PROVIDER_ID,
            ANTHROPIC_PROVIDER_ADAPTER_VERSION,
            lambda: AnthropicAnalystProvider(),
        )
    return (
        DETERMINISTIC_PROVIDER_ID,
        DETERMINISTIC_PROVIDER_ADAPTER_VERSION,
        lambda: DeterministicTemplateAnalystProvider(),
    )


class InMemoryAnalystUnitOfWork:
    """Trivial async context manager wrapping an already-built
    ``AnalystRepositoryBundle`` (typically an
    ``InMemoryAnalystRepositoryBundle``) with no transaction semantics of
    its own -- the in-memory adapter has none to provide (Task 6D's own test
    matrix note: atomicity is a Postgres-only concern). Exists so
    ``GenerateAnalystNarrative`` can use the exact same
    ``async with self._repository_session_factory() as bundle:`` shape
    regardless of which backend is wired in -- mirroring
    ``app.adapters.postgres.analyst_unit_of_work.AnalystPostgresUnitOfWork``'s
    ``__aenter__``/``__aexit__`` shape structurally, without any commit/
    rollback/session behaviour of its own."""

    def __init__(self, bundle: AnalystRepositoryBundle) -> None:
        self._bundle = bundle

    async def __aenter__(self) -> AnalystRepositoryBundle:
        return self._bundle

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: object
    ) -> Literal[False]:
        return False


def in_memory_analyst_repository_session_factory(
    bundle: AnalystRepositoryBundle,
) -> Callable[[], AbstractAsyncContextManager[AnalystRepositoryBundle]]:
    """Builds a ``repository_session_factory`` suitable for
    ``GenerateAnalystNarrative`` backed by an already-constructed in-memory
    ``AnalystRepositoryBundle`` -- every call returns a fresh
    ``InMemoryAnalystUnitOfWork`` wrapping the *same* bundle instance, so
    writes accumulate in it exactly like every other in-memory repository in
    this codebase."""
    return lambda: InMemoryAnalystUnitOfWork(bundle)


class GenerateAnalystNarrative:
    """Constructs an ``AnalystAgent`` from real dependencies, invokes it,
    persists the result, and audits it. See module docstring."""

    def __init__(
        self,
        *,
        human_review_packets: HumanReviewPacketRepository,
        explanations: ExplanationRepository,
        evidence_bundles: EvidenceBundleRepository,
        repository_session_factory: Callable[
            [], AbstractAsyncContextManager[AnalystRepositoryBundle]
        ],
        audit: AuditRepository,
        clock: Clock,
        id_factory: Callable[[], UUID],
        provider_id: str,
        provider_adapter_version: str,
        provider_factory: Callable[[], AnalystModelProvider],
        context_budget: AnalystContextBudget,
        prompt_id: str,
        prompt_version: str,
        actor: str = _DEFAULT_ACTOR,
    ) -> None:
        self._agent = AnalystAgent(
            human_review_packets=human_review_packets,
            explanations=explanations,
            evidence_bundles=evidence_bundles,
            clock=clock,
            id_factory=id_factory,
            provider_id=provider_id,
            provider_adapter_version=provider_adapter_version,
            provider_factory=provider_factory,
            context_budget=context_budget,
            prompt_id=prompt_id,
            prompt_version=prompt_version,
        )
        self._repository_session_factory = repository_session_factory
        self._audit = audit
        self._actor = actor

    async def execute(self, command: GenerateAnalystNarrativeCommand) -> AnalystAgentResult:
        result = await self._agent.generate(command.human_review_packet_id)

        async with self._repository_session_factory() as bundle:
            await bundle.generation_attempts.add(result.attempt)
            if result.output is not None:
                await bundle.analyst_outputs.add(result.output)
            if result.verification is not None:
                await bundle.verification_results.add(result.verification)

        if result.attempt.status is AttemptStatus.SUCCEEDED:
            await self._audit.append(
                analyst_generation_attempt_succeeded_event(
                    attempt=result.attempt,
                    actor=self._actor,
                    provenance=result.attempt.provenance,
                )
            )
        else:
            await self._audit.append(
                analyst_generation_attempt_failed_event(
                    attempt=result.attempt,
                    actor=self._actor,
                    provenance=result.attempt.provenance,
                )
            )

        if result.verification is not None:
            await self._audit.append(
                analyst_verification_recorded_event(
                    verification=result.verification,
                    human_review_packet_id=command.human_review_packet_id,
                    actor=self._actor,
                    provenance=result.verification.provenance,
                )
            )

        return result


class GetAnalystOutput:
    """Loads one ``AnalystOutput`` by ``output_id`` via
    ``AnalystOutputRepository.get`` (Task 6E). Read-only -- appends no audit
    event."""

    def __init__(self, analyst_outputs: AnalystOutputRepository) -> None:
        self._analyst_outputs = analyst_outputs

    async def execute(self, output_id: UUID) -> AnalystOutput:
        return await self._analyst_outputs.get(output_id)


class GetVerificationResult:
    """Loads one ``VerificationResult`` by ``verification_id`` via
    ``VerificationResultRepository.get`` (Task 6E). Read-only -- appends no
    audit event."""

    def __init__(self, verification_results: VerificationResultRepository) -> None:
        self._verification_results = verification_results

    async def execute(self, verification_id: UUID) -> VerificationResult:
        return await self._verification_results.get(verification_id)


class ListGenerationAttempts:
    """Lists every ``GenerationAttempt`` for one ``human_review_packet_id``
    via ``GenerationAttemptRepository.list_for_packet`` (Task 6E). Read-only
    -- appends no audit event."""

    def __init__(self, generation_attempts: GenerationAttemptRepository) -> None:
        self._generation_attempts = generation_attempts

    async def execute(self, human_review_packet_id: UUID) -> list[GenerationAttempt]:
        return await self._generation_attempts.list_for_packet(human_review_packet_id)
