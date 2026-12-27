"""Phase 6 Task 6A analyst domain contracts (ADR-0014).

This module defines the provider-independent domain contracts for the
single LLM-backed "analyst" narrative-synthesis step that Phase 6 adds on
top of Phase 5A's already-persisted ``HumanReviewPacket``/``AnalysisClaim``/
``EvidenceCitation`` records. It defines schema shapes only -- no provider
implementation, no verifier logic, and no persistence code live here (see
``app.analyst.interfaces``, and Task 6B/6C/6D/6E/6F for everything else).

**Provider-neutral vs. persisted-domain-identity split.** Mirrors the split
already established for ``LogisticExplanation``/``RuleBasedExplanation``
(``app.schemas.explanation``) and ``AnalysisClaim`` (``app.schemas.claims``):
a provider (an implementation of ``app.analyst.interfaces
.AnalystModelProvider``, Task 6B/6F) returns an
``AnalystGenerationResult`` composed of ``AnalystNarrativeSegmentDraft``
values -- pure, in-memory, un-identified data with no minted UUID, no
timestamp, no schema version, and no abstention/uncertainty-band
determination. A later task's ``AnalystAgent`` (Task 6E) is the *only* code
path ever permitted to hydrate that transient result into the persisted
shapes defined below (``AnalystOutput``/``AnalystNarrativeSegment``), by
minting identity (``output_id``/``segment_id``/``attempt_id``), assigning
``created_at``, resolving ``schema_version``, and computing
``should_abstain``/``abstention_reason_codes``/``uncertainty_lower``/
``uncertainty_upper`` from the deterministic verifier's result. The provider
itself never touches any of those fields -- see the module docstring on
``app.analyst.interfaces`` for the corresponding responsibility boundary.

Task 6A defines only the *shape* of the persisted types below; it mints no
identity and performs no timestamp assignment anywhere in this module (no
``default_factory=uuid4``, no ``Clock`` import, no id-minting helper) --
every identity/timestamp field on ``AnalystOutput``/``GenerationAttempt``/
``VerificationResult`` is a plain required field with no default, exactly
mirroring ``ExplanationPacket``/``HumanReviewPacket``'s existing
``checksum: str`` (no computed default, no validator -- the actual SHA-256
computation lives in a later persistence-layer mapper module, not here).

**``FailureCategory`` has no ``VERIFICATION_FAILED`` member.** A provider
invocation "succeeding" (the provider returned a well-formed
``AnstlystGenerationResult``) and the deterministic verifier subsequently
finding that result ungrounded are two different events on two different
records: ``GenerationAttempt.status``/``failure_category`` records only
whether the *provider invocation itself* succeeded or failed (credential
missing, timeout, malformed response, etc.); a verification failure is
recorded exclusively on the separate ``VerificationResult.overall_status``,
never retroactively folded back onto the attempt record that already
succeeded from the provider's point of view.

**``ANALYST_DISCLOSURE_TEXT`` is the single canonical constant** every
``disclosure`` field on the three persisted types below
(``AnalystOutput``/``GenerationAttempt``/``VerificationResult``) is expected
to be constructed with, mirroring ``EXPLANATION_DISCLOSURE_TEXT``
(``app.schemas.explanation``) and ``HUMAN_REVIEW_PACKET_DISCLOSURE_TEXT``
(``app.schemas.claims``)'s identical role. As with those precedents, the
``disclosure: str = Field(min_length=1)`` field itself carries no default --
callers pass the constant explicitly at construction time -- so this module
does not enforce that every disclosure equals this constant; it only
publishes the one value callers are expected to use.
"""

from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.schemas.provenance import Provenance
from app.schemas.validators import (
    FiniteFloat,
    NonActionableText,
    UtcDatetime,
    reject_real_data_indicators,
)

ANALYST_DISCLOSURE_TEXT = (
    "This analyst narrative and its verification result are synthetic-corpus "
    "decision-support artifacts; they do not establish real-world or military "
    "predictive validity, are not themselves a review decision, and authorize "
    "no operational or autonomous action. The human reviewer retains final "
    "authority over every assessment, escalation, and response decision."
)

# Composed validator types mirroring AnalysisClaimText's exact composition
# pattern (app.schemas.claims): NonActionableText's operational-language
# check PLUS SafeText's real-data-indicator check. Applied to every
# generated-narrative-prose field below (segment text, bounded diagnostic
# excerpts) so a provider's output cannot bypass the same domain-safety
# checks this codebase's existing generated/authored text already enforces.
AnalystNarrativeText = Annotated[NonActionableText, AfterValidator(reject_real_data_indicators)]
AnalystDiagnosticText = Annotated[NonActionableText, AfterValidator(reject_real_data_indicators)]


class AnalystSegmentKind(StrEnum):
    """A narrative segment's allowlisted, exactly-one-value discriminator --
    never a free-form or caller-supplied segment kind."""

    SUPPORTING_SYNTHESIS = "supporting_synthesis"
    CONTRADICTING_SYNTHESIS = "contradicting_synthesis"
    UNCERTAINTY_STATEMENT = "uncertainty_statement"
    ABSTENTION_STATEMENT = "abstention_statement"
    LIMITATION_STATEMENT = "limitation_statement"


class AttemptStatus(StrEnum):
    """``GenerationAttempt.status``'s allowlisted, exactly-one-value
    discriminator: whether the provider invocation itself succeeded or
    failed. See module docstring for why this is disjoint from
    verification outcome."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"


class FailureCategory(StrEnum):
    """``GenerationAttempt.failure_category``'s allowlisted set of
    provider-invocation failure reasons.

    Deliberately has **no** ``VERIFICATION_FAILED`` member: verification
    failing is never an attempt-invocation failure -- it is recorded only
    on the separate ``VerificationResult.overall_status``, never
    retroactively on this record. See module docstring.
    """

    CREDENTIAL_MISSING = "credential_missing"
    MODEL_ID_MISSING = "model_id_missing"
    CONTEXT_BUDGET_EXCEEDED = "context_budget_exceeded"
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_RATE_LIMITED = "provider_rate_limited"
    PROVIDER_RESPONSE_INVALID = "provider_response_invalid"
    UNKNOWN_PROVIDER_ERROR = "unknown_provider_error"


class VerificationCheckId(StrEnum):
    """The fixed, allowlisted catalog of individual deterministic-verifier
    check identifiers a ``VerificationResult`` may report on (Task 6C
    implements the checks themselves; this module only names them)."""

    SCHEMA_VERSION_SUPPORTED = "schema_version_supported"
    CITATION_EXISTENCE = "citation_existence"
    CITATION_MEMBERSHIP = "citation_membership"
    EVIDENCE_BUNDLE_OWNERSHIP = "evidence_bundle_ownership"
    SNAPSHOT_SCENARIO_CONSISTENCY = "snapshot_scenario_consistency"
    CLAIM_CITATION_LINKAGE = "claim_citation_linkage"
    UNSUPPORTED_CLAIM_DETECTION = "unsupported_claim_detection"
    REQUIRED_CITATION_PRESENCE = "required_citation_presence"
    UNCERTAINTY_PRESERVATION = "uncertainty_preservation"
    ABSTENTION_PRESERVATION = "abstention_preservation"
    PROHIBITED_FIELD_CHECK = "prohibited_field_check"
    PROHIBITED_LANGUAGE_CHECK = "prohibited_language_check"
    ENTITY_VOCABULARY_CONSISTENCY = "entity_vocabulary_consistency"
    OUTPUT_BOUNDS = "output_bounds"
    PROVENANCE_PRESENCE = "provenance_presence"
    MODEL_PROVIDER_VERSION_LINKAGE = "model_provider_version_linkage"
    PROMPT_VERSION_LINKAGE = "prompt_version_linkage"
    SYNTHETIC_DISCLOSURE_PRESENCE = "synthetic_disclosure_presence"
    HUMAN_AUTHORITY_DISCLOSURE_PRESENCE = "human_authority_disclosure_presence"


class VerificationStatus(StrEnum):
    """``VerificationResult.overall_status``'s allowlisted, exactly-one-
    value discriminator."""

    PASSED = "passed"
    PASSED_WITH_UNVERIFIED_PROPERTIES = "passed_with_unverified_properties"
    FAILED = "failed"


class AnalystCompositionAvailability(StrEnum):
    """Whether an analyst narrative is present in the *default* composed
    view of a ``HumanReviewPacket`` (ADR-0014 D7 point 4, Task 6E defect
    fix). A purely machine-readable composition-eligibility signal -- never
    a human review decision, an "accepted"/"rejected" disposition, or any
    form of autonomous authorization; it says only whether an
    already-persisted analyst artifact is eligible to be shown by default.

    ``NOT_GENERATED``: no analyst-narrative generation attempt has produced
    a persisted ``AnalystOutput`` for this packet yet -- a legitimate,
    expected state, never an error.

    ``AGENT_NARRATIVE_UNAVAILABLE``: an ``AnalystOutput``/``VerificationResult``
    pair exists for this packet, but the ``VerificationResult.overall_status``
    is not on the default-composition allowlist (currently only ``FAILED``,
    see ``app.services.review_packet``), so its narrative content is
    withheld from the default view -- the artifact itself remains fully
    persisted and retrievable through its dedicated by-id read path
    (``GetAnalystOutput``/``GetVerificationResult``).

    ``AVAILABLE``: an eligible ``AnalystOutput``/``VerificationResult`` pair
    was composed into the default view.
    """

    NOT_GENERATED = "not_generated"
    AGENT_NARRATIVE_UNAVAILABLE = "agent_narrative_unavailable"
    AVAILABLE = "available"


class AnalystNarrativeSegmentDraft(BaseModel):
    """One narrative segment as returned directly by an
    ``AnalystModelProvider`` -- pure, in-memory, un-identified data (no
    ``segment_id``, no sequence position beyond list order). Never persisted
    directly; ``AnalystAgent`` (Task 6E) hydrates this into a persisted
    ``AnalystNarrativeSegment`` by minting a ``segment_id`` and assigning
    ``sequence_index``. See module docstring."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    segment_kind: AnalystSegmentKind
    text: AnalystNarrativeText
    cited_citation_ids: tuple[UUID, ...] = Field(default_factory=tuple)


class AnalystContextBudget(BaseModel):
    """Bounds on how much retrieved/composed context a single provider
    invocation may be given, enforced by Task 6B's context builder (not
    implemented here)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    budget_version: str
    max_claims: int = Field(default=12, ge=1, le=50)
    max_segments: int = Field(default=24, ge=1, le=100)
    max_output_tokens: int = Field(default=2048, ge=256, le=8192)


class AnalystGenerationRequest(BaseModel):
    """The provider-neutral request passed to
    ``AnalystModelProvider.generate_narrative``. Composed by Task 6B's
    context builder (not implemented here) from an already-built
    ``HumanReviewPacket``'s claim/citation set; carries no domain-identity
    fields of its own beyond the ``human_review_packet_id`` it was built
    from."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    human_review_packet_id: UUID
    rendered_prompt: str = Field(min_length=1)
    available_citation_ids: tuple[UUID, ...]
    prompt_id: str
    prompt_version: str
    context_builder_version: str
    input_context_hash: str
    context_budget: AnalystContextBudget


class AnalystGenerationResult(BaseModel):
    """The provider-neutral result returned by
    ``AnalystModelProvider.generate_narrative`` -- pure, in-memory,
    un-identified data (no ``output_id``/``attempt_id``/``created_at``/
    ``schema_version``/``should_abstain``/``abstention_reason_codes``/
    ``uncertainty_lower``/``uncertainty_upper``). Never persisted directly;
    ``AnalystAgent`` (Task 6E) hydrates this into a persisted
    ``AnalystOutput``. See module docstring."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider_id: str
    provider_adapter_version: str
    provider_model_id: str
    segments: tuple[AnalystNarrativeSegmentDraft, ...]
    finish_reason: str | None = None
    provider_request_id: str | None = None
    token_usage_prompt: int | None = Field(default=None, ge=0)
    token_usage_completion: int | None = Field(default=None, ge=0)
    token_usage_total: int | None = Field(default=None, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)


class AnalystNarrativeSegment(BaseModel):
    """A persisted narrative segment, addressable only through its owning
    ``AnalystOutput``. Identical field shape to
    ``AnalystNarrativeSegmentDraft`` plus its minted ``segment_id`` and
    assigned ``sequence_index`` (Task 6E only)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    segment_id: UUID
    sequence_index: int = Field(ge=0)
    segment_kind: AnalystSegmentKind
    text: AnalystNarrativeText
    cited_citation_ids: tuple[UUID, ...] = Field(default_factory=tuple)


class AnalystOutput(BaseModel):
    """The persisted aggregate root for one analyst-narrative generation,
    hydrated exclusively by ``AnalystAgent`` (Task 6E) from an
    ``AnalystGenerationResult`` plus the deterministic verifier's
    determination of ``should_abstain``/``abstention_reason_codes``/
    ``uncertainty_lower``/``uncertainty_upper``. Task 6A defines the schema
    shape only -- see module docstring for what this task does and does not
    implement."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    output_id: UUID
    schema_version: str
    human_review_packet_id: UUID
    attempt_id: UUID
    segments: tuple[AnalystNarrativeSegment, ...]
    should_abstain: bool
    abstention_reason_codes: tuple[str, ...] = Field(default_factory=tuple)
    uncertainty_lower: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    uncertainty_upper: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    provider_id: str
    provider_adapter_version: str
    provider_model_id: str
    prompt_id: str
    prompt_version: str
    context_builder_version: str
    generator_id: str = "analyst_agent"
    generator_version: str
    input_context_hash: str
    normalized_output_hash: str
    finish_reason: str | None = None
    provider_request_id: str | None = None
    token_usage_prompt: int | None = Field(default=None, ge=0)
    token_usage_completion: int | None = Field(default=None, ge=0)
    token_usage_total: int | None = Field(default=None, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)
    diagnostic_excerpt: AnalystDiagnosticText | None = Field(default=None, max_length=500)
    is_synthetic: Literal[True] = True
    provenance: Provenance
    created_at: UtcDatetime
    disclosure: str = Field(min_length=1)
    checksum: str

    @model_validator(mode="after")
    def _check_uncertainty_band_ordered(self) -> Self:
        if (
            self.uncertainty_lower is not None
            and self.uncertainty_upper is not None
            and self.uncertainty_lower > self.uncertainty_upper
        ):
            raise ValueError("uncertainty_lower must not exceed uncertainty_upper")
        return self


class GenerationAttempt(BaseModel):
    """A persisted, append-only record of one provider-invocation attempt
    (succeeded or failed), minted only by ``AnalystAgent`` (Task 6E). Task
    6A defines the schema shape only."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    attempt_id: UUID
    human_review_packet_id: UUID
    provider_id: str
    provider_adapter_version: str
    provider_model_id: str | None = None
    prompt_id: str | None = None
    prompt_version: str | None = None
    context_builder_version: str
    input_context_hash: str
    status: AttemptStatus
    failure_category: FailureCategory | None = None
    failure_detail: AnalystDiagnosticText | None = Field(default=None, max_length=500)
    provider_request_id: str | None = None
    token_usage_prompt: int | None = Field(default=None, ge=0)
    token_usage_completion: int | None = Field(default=None, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)
    analyst_output_id: UUID | None = None
    verification_id: UUID | None = None
    is_synthetic: Literal[True] = True
    provenance: Provenance
    created_at: UtcDatetime
    disclosure: str = Field(min_length=1)
    checksum: str

    @model_validator(mode="after")
    def _check_failure_category_required_iff_failed(self) -> Self:
        if self.status is AttemptStatus.FAILED and self.failure_category is None:
            raise ValueError("failure_category is required when status == FAILED")
        if self.status is AttemptStatus.SUCCEEDED and self.failure_category is not None:
            raise ValueError("failure_category must be None when status == SUCCEEDED")
        return self


class VerificationCheckResult(BaseModel):
    """One individual deterministic-verifier check outcome, composed into a
    ``VerificationResult.checks`` tuple. Task 6C implements the checks
    themselves; this module only defines the record shape."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    check_id: VerificationCheckId
    passed: bool
    is_deterministically_checkable: bool
    detail: str


class VerificationResult(BaseModel):
    """The persisted aggregate root for one deterministic-verifier run over
    an ``AnalystOutput``, minted only by ``AnalystAgent``/Task 6C's
    ``GroundingVerifier`` (neither implemented here). Task 6A defines the
    schema shape only."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    verification_id: UUID
    analyst_output_id: UUID
    verifier_id: str = "grounding_verifier"
    verifier_version: str
    checks: tuple[VerificationCheckResult, ...]
    overall_status: VerificationStatus
    is_synthetic: Literal[True] = True
    provenance: Provenance
    created_at: UtcDatetime
    disclosure: str = Field(min_length=1)
    checksum: str
