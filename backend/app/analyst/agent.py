"""``AnalystAgent`` -- the Phase 6 Task 6E orchestration layer (ADR-0014 D7).

Ties Task 6B's context builder, an injected ``AnalystModelProvider``
instance (via an injected, credential-checking ``provider_factory``,
constructed *inside* ``generate()``, never at DI/startup time -- ADR-0014
D7's "pipeline ordering" note), Task 6C's ``GroundingVerifier``, and this
project's established ``Clock``/``id_factory`` identifier-minting pattern
into one five-stage, entirely-in-memory orchestration:

1. mint ``attempt_id`` and build context (no provider credential needed;
   always runs first);
2. construct/validate the configured ``AnalystModelProvider`` (per
   invocation, inside this class);
3. call the provider;
4. hydrate the transient ``AnalystGenerationResult`` into a persisted
   ``AnalystOutput`` (minting ``output_id``/every ``segment_id``);
5. run ``GroundingVerifier.verify()``.

**Deliberately performs no persistence and appends no audit event** --
``generate()`` returns an ``AnalystAgentResult`` (``attempt`` plus optional
``output``/``verification``) entirely in memory. The caller
(``app.services.analyst.GenerateAnalystNarrative``) is responsible for
writing the result through Task 6D's ``AnalystRepositoryBundle`` in one
transaction and appending the post-commit audit event(s) -- mirroring
``app.services.review_packet.BuildHumanReviewPacket``'s own "I/O-composition
class does its own persistence and audit" precedent, and keeping this class
importable/testable with zero database dependency. See this task's own
final report for the full rationale of this split.

Every identifier (``attempt_id``, ``output_id``, each ``segment_id``,
``verification_id``) is minted via the injected ``id_factory`` before any
value derived from it is used; every timestamp is read once, at the very
start of ``generate()``, from the injected ``Clock`` and reused for every
record produced by that one call -- so a ``FixedClock`` plus a
deterministic ``id_factory`` make one ``generate()`` call byte-for-byte
reproducible (ADR-0014 D2's F-1 resolution).

``failure_detail`` is populated *exclusively* by calling
``app.analyst.diagnostics.build_failure_detail`` -- never by direct string
construction from a caught exception or provider response (ADR-0014 D6's
diagnostic-message construction contract, SEC-1).

Dependency boundary: imports only Task 6A-6D modules, plus the read-only
``HumanReviewPacketRepository``/``ExplanationRepository``/
``EvidenceBundleRepository`` protocols this class is composed against
(``EvidenceBundleRepository`` is required by ADR-0014 D8's verifier
contract -- Task 6C's ``verify()`` takes the packet's own resolved
``EvidenceBundle`` directly, never fetching it itself). Never imports
``app.repositories.analyst_bundle``/``app.adapters.postgres
.analyst_unit_of_work``/``app.audit.*``/``app.services.review_packet`` --
persistence and audit are the caller's job, not this class's.
"""

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from pydantic import ValidationError

from app.adapters.postgres.analyst_mappers import (
    recompute_analyst_output_checksum,
    recompute_generation_attempt_checksum,
)
from app.analyst.context_builder import (
    CONTEXT_BUILDER_VERSION,
    build_analyst_generation_request,
    compute_minimum_required_context_hash,
)
from app.analyst.diagnostics import build_failure_detail
from app.analyst.errors import (
    AnalystProviderError,
    AnalystProviderRateLimitError,
    AnalystProviderResponseInvalidError,
    AnalystProviderTimeoutError,
    AnthropicCredentialMissingError,
    AnthropicModelIdMissingError,
    ContextBudgetExceededError,
)
from app.analyst.interfaces import AnalystModelProvider
from app.analyst.verifier import GROUNDING_VERIFIER_VERSION, verify
from app.clock import Clock
from app.repositories.retrieval_interfaces import (
    EvidenceBundleRepository,
    ExplanationRepository,
    HumanReviewPacketRepository,
)
from app.schemas.analyst import (
    ANALYST_DISCLOSURE_TEXT,
    AnalystContextBudget,
    AnalystGenerationRequest,
    AnalystGenerationResult,
    AnalystNarrativeSegment,
    AnalystOutput,
    AttemptStatus,
    FailureCategory,
    GenerationAttempt,
    VerificationResult,
)
from app.schemas.claims import HumanReviewPacket
from app.schemas.provenance import Provenance

# ADR-0014 D6 registers only one currently-supported AnalystOutput schema
# version ("1.0", app.analyst.schema_registry) -- this is the version every
# hydrated AnalystOutput this task produces carries.
ANALYST_OUTPUT_SCHEMA_VERSION = "1.0"

# ADR-0014 D6: AnalystOutput.generator_id is fixed at "analyst_agent" by the
# schema's own default; this is the paired generator_version constant this
# task defines, per the delegating prompt's own suggestion.
GENERATOR_VERSION = "analyst-agent-v1"

_PROVENANCE_SOURCE_SYSTEM = "analyst-agent"


def _provenance_for(record_id: UUID, created_at: datetime) -> Provenance:
    """Mirrors ``app.services.claims._claim_provenance``'s/
    ``app.services.review_packet``'s identical per-record ``Provenance``
    construction pattern: ``source_id`` is the record's own freshly-minted
    id, ``retrieved_or_ingested_at`` is the one ``Clock`` read this whole
    ``generate()`` call shares."""
    return Provenance(
        source_system=_PROVENANCE_SOURCE_SYSTEM,
        source_id=str(record_id),
        retrieved_or_ingested_at=created_at,
    )


def _compute_normalized_output_hash(segments: tuple[AnalystNarrativeSegment, ...]) -> str:
    """SHA-256 hex digest over a canonical (sorted-key, compact-separator)
    JSON serialization of ``segments`` only -- never over any runtime field
    (``created_at``, ids minted for the *owning* ``AnalystOutput``/
    ``GenerationAttempt`` themselves). Mirrors
    ``app.analyst.context_builder._canonical_hash``/``app.analyst.verifier
    .compute_verification_checksum``'s identical canonical-JSON + SHA-256
    approach (``sort_keys=True``, ``separators=(",", ":")``) -- the two
    modules this task's delegating prompt named to mirror, not Task 6D's own
    ``analyst_mappers.py`` checksum functions, which deliberately use
    ``sort_keys=False`` instead."""
    payload = [
        {
            "segment_id": str(segment.segment_id),
            "sequence_index": segment.sequence_index,
            "segment_kind": segment.segment_kind.value,
            "text": segment.text,
            "cited_citation_ids": [str(cid) for cid in segment.cited_citation_ids],
        }
        for segment in segments
    ]
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _category_for_provider_error(exc: AnalystProviderError) -> FailureCategory:
    """Maps a caught ``AnalystProviderError`` to its ``FailureCategory``,
    restoring ADR-0014 D7's 1:1 correspondence for the five named subtypes.
    A bare ``AnalystProviderError`` (or any subtype this module does not
    explicitly recognize -- e.g. a test double raising the base class
    directly) maps to ``UNKNOWN_PROVIDER_ERROR``, which is this category's
    only real trigger given every named subtype already has its own
    dedicated category."""
    if isinstance(exc, AnthropicCredentialMissingError):
        return FailureCategory.CREDENTIAL_MISSING
    if isinstance(exc, AnthropicModelIdMissingError):
        return FailureCategory.MODEL_ID_MISSING
    if isinstance(exc, AnalystProviderTimeoutError):
        return FailureCategory.PROVIDER_TIMEOUT
    if isinstance(exc, AnalystProviderRateLimitError):
        return FailureCategory.PROVIDER_RATE_LIMITED
    if isinstance(exc, AnalystProviderResponseInvalidError):
        return FailureCategory.PROVIDER_RESPONSE_INVALID
    return FailureCategory.UNKNOWN_PROVIDER_ERROR


@dataclass(frozen=True)
class AnalystAgentResult:
    """The complete, entirely-in-memory result of one ``AnalystAgent
    .generate()`` call -- never itself persisted or audited (see module
    docstring). ``output``/``verification`` are both ``None`` on every
    pre-verification failure path (ADR-0014 D7's lifecycle table); both are
    non-``None`` on every path where the provider invocation succeeded and
    produced a structurally valid ``AnalystOutput``, regardless of
    ``verification.overall_status``."""

    attempt: GenerationAttempt
    output: AnalystOutput | None
    verification: VerificationResult | None


class AnalystAgent:
    """See module docstring for the full five-stage pipeline and the
    persistence/audit split this class deliberately does not own."""

    def __init__(
        self,
        *,
        human_review_packets: HumanReviewPacketRepository,
        explanations: ExplanationRepository,
        evidence_bundles: EvidenceBundleRepository,
        clock: Clock,
        id_factory: Callable[[], UUID],
        provider_id: str,
        provider_adapter_version: str,
        provider_factory: Callable[[], AnalystModelProvider],
        context_budget: AnalystContextBudget,
        prompt_id: str,
        prompt_version: str,
    ) -> None:
        self._human_review_packets = human_review_packets
        self._explanations = explanations
        self._evidence_bundles = evidence_bundles
        self._clock = clock
        self._id_factory = id_factory
        self._provider_id = provider_id
        self._provider_adapter_version = provider_adapter_version
        self._provider_factory = provider_factory
        self._context_budget = context_budget
        self._prompt_id = prompt_id
        self._prompt_version = prompt_version

    async def generate(self, human_review_packet_id: UUID) -> AnalystAgentResult:
        attempt_id = self._id_factory()
        now = self._clock.now()
        packet, claims, citations, links = await self._human_review_packets.get(
            human_review_packet_id
        )

        # --- Stage 1: build context (no provider credential needed). ---
        try:
            request = build_analyst_generation_request(
                packet,
                claims,
                citations,
                links,
                prompt_id=self._prompt_id,
                prompt_version=self._prompt_version,
                context_budget=self._context_budget,
            )
        except ContextBudgetExceededError:
            input_context_hash = compute_minimum_required_context_hash(
                packet, self._context_budget
            )
            attempt = self._failed_attempt(
                attempt_id=attempt_id,
                packet_id=human_review_packet_id,
                now=now,
                context_builder_version=CONTEXT_BUILDER_VERSION,
                input_context_hash=input_context_hash,
                category=FailureCategory.CONTEXT_BUDGET_EXCEEDED,
                max_claims=self._context_budget.max_claims,
                max_segments=self._context_budget.max_segments,
            )
            return AnalystAgentResult(attempt=attempt, output=None, verification=None)

        # --- Stage 2: construct/validate the configured provider. ---
        start = time.monotonic()
        try:
            provider = self._provider_factory()
        except AnalystProviderError as exc:
            category = _category_for_provider_error(exc)
            elapsed_ms = int((time.monotonic() - start) * 1000)
            attempt = self._failed_attempt(
                attempt_id=attempt_id,
                packet_id=human_review_packet_id,
                now=now,
                context_builder_version=request.context_builder_version,
                input_context_hash=request.input_context_hash,
                category=category,
                elapsed_ms=elapsed_ms,
            )
            return AnalystAgentResult(attempt=attempt, output=None, verification=None)

        # --- Stage 3: call the provider. ---
        start = time.monotonic()
        try:
            result = await provider.generate_narrative(request)
        except AnalystProviderError as exc:
            category = _category_for_provider_error(exc)
            elapsed_ms = int((time.monotonic() - start) * 1000)
            attempt = self._failed_attempt(
                attempt_id=attempt_id,
                packet_id=human_review_packet_id,
                now=now,
                context_builder_version=request.context_builder_version,
                input_context_hash=request.input_context_hash,
                category=category,
                elapsed_ms=elapsed_ms,
            )
            return AnalystAgentResult(attempt=attempt, output=None, verification=None)

        # --- Stage 4: hydrate AnalystOutput. ---
        try:
            output = self._hydrate_output(
                packet=packet, attempt_id=attempt_id, request=request, result=result, now=now
            )
        except ValidationError:
            attempt = self._failed_attempt(
                attempt_id=attempt_id,
                packet_id=human_review_packet_id,
                now=now,
                context_builder_version=request.context_builder_version,
                input_context_hash=request.input_context_hash,
                category=FailureCategory.PROVIDER_RESPONSE_INVALID,
                provider_model_id=result.provider_model_id,
                provider_request_id=result.provider_request_id,
                token_usage_prompt=result.token_usage_prompt,
                token_usage_completion=result.token_usage_completion,
                latency_ms=result.latency_ms,
            )
            return AnalystAgentResult(attempt=attempt, output=None, verification=None)

        # --- Stage 5: verify. ---
        explanation, _feature_contributions, _rule_components = await self._explanations.get(
            packet.explanation_id
        )
        evidence_bundle = await self._evidence_bundles.get(packet.evidence_bundle_id)
        verification_id = self._id_factory()
        verification_result = verify(
            analyst_output=output,
            human_review_packet=packet,
            claims=tuple(claims),
            citations=tuple(citations),
            claim_evidence_links=tuple(links),
            evidence_bundle=evidence_bundle,
            context_budget=self._context_budget,
            resolved_explanation_id=explanation.explanation_id,
            verifier_version=GROUNDING_VERIFIER_VERSION,
            verification_id=verification_id,
            created_at=now,
            provenance=_provenance_for(verification_id, now),
            disclosure=ANALYST_DISCLOSURE_TEXT,
        )

        attempt = self._succeeded_attempt(
            attempt_id=attempt_id,
            packet=packet,
            now=now,
            request=request,
            result=result,
            output_id=output.output_id,
            verification_id=verification_result.verification_id,
        )
        return AnalystAgentResult(attempt=attempt, output=output, verification=verification_result)

    # --- hydration -----------------------------------------------------

    def _hydrate_output(
        self,
        *,
        packet: HumanReviewPacket,
        attempt_id: UUID,
        request: AnalystGenerationRequest,
        result: AnalystGenerationResult,
        now: datetime,
    ) -> AnalystOutput:
        output_id = self._id_factory()
        segments = tuple(
            AnalystNarrativeSegment(
                segment_id=self._id_factory(),
                sequence_index=index,
                segment_kind=draft.segment_kind,
                text=draft.text,
                cited_citation_ids=draft.cited_citation_ids,
            )
            for index, draft in enumerate(result.segments)
        )
        normalized_output_hash = _compute_normalized_output_hash(segments)
        output = AnalystOutput(
            output_id=output_id,
            schema_version=ANALYST_OUTPUT_SCHEMA_VERSION,
            human_review_packet_id=packet.packet_id,
            attempt_id=attempt_id,
            segments=segments,
            should_abstain=packet.should_abstain,
            abstention_reason_codes=tuple(packet.abstention_reason_codes),
            uncertainty_lower=packet.uncertainty_lower,
            uncertainty_upper=packet.uncertainty_upper,
            provider_id=result.provider_id,
            provider_adapter_version=result.provider_adapter_version,
            provider_model_id=result.provider_model_id,
            prompt_id=self._prompt_id,
            prompt_version=self._prompt_version,
            context_builder_version=request.context_builder_version,
            generator_id="analyst_agent",
            generator_version=GENERATOR_VERSION,
            input_context_hash=request.input_context_hash,
            normalized_output_hash=normalized_output_hash,
            finish_reason=result.finish_reason,
            provider_request_id=result.provider_request_id,
            token_usage_prompt=result.token_usage_prompt,
            token_usage_completion=result.token_usage_completion,
            token_usage_total=result.token_usage_total,
            latency_ms=result.latency_ms,
            diagnostic_excerpt=None,
            is_synthetic=True,
            provenance=_provenance_for(output_id, now),
            created_at=now,
            disclosure=ANALYST_DISCLOSURE_TEXT,
            checksum="pending",
        )
        checksum = recompute_analyst_output_checksum(output)
        return output.model_copy(update={"checksum": checksum})

    # --- attempt construction -------------------------------------------

    def _build_detail(
        self,
        category: FailureCategory,
        *,
        elapsed_ms: int | None,
        max_claims: int | None,
        max_segments: int | None,
    ) -> str:
        if category is FailureCategory.CONTEXT_BUDGET_EXCEEDED:
            assert max_claims is not None and max_segments is not None
            return build_failure_detail(category, max_claims=max_claims, max_segments=max_segments)
        if category is FailureCategory.PROVIDER_TIMEOUT:
            resolved_elapsed_ms = elapsed_ms if elapsed_ms is not None else 0
            return build_failure_detail(category, elapsed_ms=resolved_elapsed_ms)
        return build_failure_detail(category)

    def _failed_attempt(
        self,
        *,
        attempt_id: UUID,
        packet_id: UUID,
        now: datetime,
        context_builder_version: str,
        input_context_hash: str,
        category: FailureCategory,
        provider_model_id: str | None = None,
        provider_request_id: str | None = None,
        token_usage_prompt: int | None = None,
        token_usage_completion: int | None = None,
        latency_ms: int | None = None,
        elapsed_ms: int | None = None,
        max_claims: int | None = None,
        max_segments: int | None = None,
    ) -> GenerationAttempt:
        detail = self._build_detail(
            category, elapsed_ms=elapsed_ms, max_claims=max_claims, max_segments=max_segments
        )
        attempt = GenerationAttempt(
            attempt_id=attempt_id,
            human_review_packet_id=packet_id,
            provider_id=self._provider_id,
            provider_adapter_version=self._provider_adapter_version,
            provider_model_id=provider_model_id,
            prompt_id=self._prompt_id,
            prompt_version=self._prompt_version,
            context_builder_version=context_builder_version,
            input_context_hash=input_context_hash,
            status=AttemptStatus.FAILED,
            failure_category=category,
            failure_detail=detail,
            provider_request_id=provider_request_id,
            token_usage_prompt=token_usage_prompt,
            token_usage_completion=token_usage_completion,
            latency_ms=latency_ms,
            analyst_output_id=None,
            verification_id=None,
            is_synthetic=True,
            provenance=_provenance_for(attempt_id, now),
            created_at=now,
            disclosure=ANALYST_DISCLOSURE_TEXT,
            checksum="pending",
        )
        checksum = recompute_generation_attempt_checksum(attempt)
        return attempt.model_copy(update={"checksum": checksum})

    def _succeeded_attempt(
        self,
        *,
        attempt_id: UUID,
        packet: HumanReviewPacket,
        now: datetime,
        request: AnalystGenerationRequest,
        result: AnalystGenerationResult,
        output_id: UUID,
        verification_id: UUID,
    ) -> GenerationAttempt:
        attempt = GenerationAttempt(
            attempt_id=attempt_id,
            human_review_packet_id=packet.packet_id,
            provider_id=self._provider_id,
            provider_adapter_version=self._provider_adapter_version,
            provider_model_id=result.provider_model_id,
            prompt_id=self._prompt_id,
            prompt_version=self._prompt_version,
            context_builder_version=request.context_builder_version,
            input_context_hash=request.input_context_hash,
            status=AttemptStatus.SUCCEEDED,
            failure_category=None,
            failure_detail=None,
            provider_request_id=result.provider_request_id,
            token_usage_prompt=result.token_usage_prompt,
            token_usage_completion=result.token_usage_completion,
            latency_ms=result.latency_ms,
            analyst_output_id=output_id,
            verification_id=verification_id,
            is_synthetic=True,
            provenance=_provenance_for(attempt_id, now),
            created_at=now,
            disclosure=ANALYST_DISCLOSURE_TEXT,
            checksum="pending",
        )
        checksum = recompute_generation_attempt_checksum(attempt)
        return attempt.model_copy(update={"checksum": checksum})
