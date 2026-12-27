"""Bounded, MCP-owned Pydantic schemas for the six-tool ADR-0020 D5
allowlist (D9, D10).

Task 13B defined ``GetAssessmentInput``/``AssessmentOutput`` (and nested
component schemas, structurally mirroring ``AssessmentDetailResponse``'s
exact, complete field set) and ``SystemReadinessOutput``. Task 13C adds the
remaining four tools' bounded input/output schemas: ``list_assessments``
(``ListAssessmentsInput``/``AssessmentSummaryOutput``), ``get_audit_history``
(``GetAuditHistoryInput``/``AuditEventOutput``),
``get_human_review_disposition``
(``GetHumanReviewDispositionInput``/``HumanReviewOutput``), and
``get_review_packet`` (``GetReviewPacketInput``/``ReviewPacketOutput`` and
its nested claim/citation/link/analyst/verification component schemas).

This module deliberately never imports the third-party ``mcp`` package
(enforced by ``backend/tests/unit/mcp/test_mcp_sdk_import_isolation.py``)
and never imports an HTTP DTO class from ``app.api.v1.schemas.*`` --
every class below is independently defined, structurally similar by
design, not by subclassing or reuse, so this protocol layer's output
shape can never silently drift with an HTTP DTO change (ADR-0020 D10).
Domain models (``app.schemas.assessment.Assessment``,
``app.schemas.audit.AuditEvent``, ``app.schemas.review.HumanReview``,
``app.schemas.claims.*``, ``app.schemas.analyst.*``, plus the shared enum
vocabulary already reused by both the domain and the HTTP layer,
``app.schemas.enums``) are used only as *input* types to this module's own
``*_to_mcp_output``/``*_to_mcp_summary_output`` mapping functions -- never
returned as, or embedded inside, any tool output themselves.

A ``provenance``-like field that the corresponding HTTP DTO types as
``dict[str, object]`` (every nested claim/citation/link/analyst-output/
verification-result provenance field, per the existing
``app.api.v1.schemas.review_packets``/``app.api.v1.schemas.analyst`` truth)
stays ``dict[str, object]`` here too -- never upgraded to the nested
``ProvenanceOutput`` model merely for convenience (per the Task 13C
implementation brief's field-fidelity rule). ``ProvenanceOutput`` remains
reserved for the one place the
existing HTTP layer itself types provenance as a nested object:
``Assessment``/``AuditEvent``.

Every schema below is ``ConfigDict(frozen=True, extra="forbid")``: no
caller can supply an unrecognized field on input, and no accidental extra
field can ever silently appear on output.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.analyst import (
    AnalystCompositionAvailability,
    AnalystNarrativeSegment,
    AnalystOutput,
    AnalystSegmentKind,
    VerificationCheckId,
    VerificationCheckResult,
    VerificationResult,
    VerificationStatus,
)
from app.schemas.assessment import Assessment
from app.schemas.audit import AuditEvent
from app.schemas.claims import (
    AnalysisClaim,
    ClaimEvidenceLink,
    EvidenceCitation,
    HumanReviewPacket,
)
from app.schemas.enums import (
    AuditAction,
    ClaimEvidenceRelationship,
    ClaimType,
    EvidenceReliability,
    EvidentiaryStance,
    ExplanationKind,
    ProvenanceOrigin,
    ReviewStatus,
    RiskTier,
    UncertaintyLevel,
)
from app.schemas.review import HumanReview

# --- get_system_readiness -----------------------------------------------


class SystemReadinessOutput(BaseModel):
    """Bounded readiness signal mirroring ``GET /ready``'s exact semantics
    (ADR-0020 D5's ``get_system_readiness`` entry). Never a business/
    domain/mission readiness concept."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: str = Field(pattern="^(ready|not_ready)$")


# --- get_assessment: input ------------------------------------------------


class GetAssessmentInput(BaseModel):
    """The ``get_assessment`` tool's sole input (ADR-0020 D5/D9): one
    ``assessment_id``, nothing else."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    assessment_id: UUID


# --- get_assessment: output (recursive parity with AssessmentDetailResponse) --


class RiskFactorOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    description: str
    weight: float
    supporting_evidence_ids: list[UUID]


class ConfidenceOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    score: float
    basis: str


class UncertaintyOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    level: UncertaintyLevel
    lower_bound: float | None
    upper_bound: float | None
    rationale: str


class GenerationMetadataOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    generator_name: str
    generator_version: str
    seed: int
    generated_at: datetime


class ProvenanceOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source_system: str
    source_id: str
    retrieved_or_ingested_at: datetime
    transformation_chain: list[str]
    is_synthetic: bool
    origin_type: ProvenanceOrigin
    generation_metadata: GenerationMetadataOutput | None = None


class AssessmentOutput(BaseModel):
    """The ``get_assessment`` tool's output: structurally identical, field
    for field (recursively), to ``AssessmentDetailResponse`` -- verified by
    ``backend/tests/unit/mcp/test_get_assessment.py``'s recursive key-set
    parity test. No broader, no ORM object, no domain ``__dict__``, no
    private/internal field, no provider internal."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    assessment_id: UUID
    risk_score: float
    risk_tier: RiskTier
    review_status: ReviewStatus
    human_approved: bool
    is_synthetic: bool
    generated_at: datetime
    model_version: str
    risk_factors: list[RiskFactorOutput]
    confidence: ConfidenceOutput
    uncertainty: UncertaintyOutput
    narrative: str
    information_gaps: list[str]
    evidence_ids: list[UUID]
    subject_entity_ids: list[UUID]
    provenance: ProvenanceOutput


def assessment_to_mcp_output(assessment: Assessment) -> AssessmentOutput:
    """Maps a domain ``Assessment`` to this module's own, independent
    ``AssessmentOutput`` -- mirrors ``app.api.v1.mappers.assessments
    .assessment_to_detail_response``'s identical field-for-field shape
    without importing that HTTP-layer module (ADR-0020 D10)."""
    generation_metadata = assessment.provenance.generation_metadata
    return AssessmentOutput(
        assessment_id=assessment.assessment_id,
        risk_score=assessment.risk_score,
        risk_tier=assessment.risk_tier,
        review_status=assessment.review_status,
        human_approved=assessment.human_approved,
        is_synthetic=assessment.is_synthetic,
        generated_at=assessment.generated_at,
        model_version=assessment.model_version,
        risk_factors=[
            RiskFactorOutput(
                description=factor.description,
                weight=factor.weight,
                supporting_evidence_ids=list(factor.supporting_evidence_ids),
            )
            for factor in assessment.risk_factors
        ],
        confidence=ConfidenceOutput(
            score=assessment.confidence.score,
            basis=assessment.confidence.basis,
        ),
        uncertainty=UncertaintyOutput(
            level=assessment.uncertainty.level,
            lower_bound=assessment.uncertainty.lower_bound,
            upper_bound=assessment.uncertainty.upper_bound,
            rationale=assessment.uncertainty.rationale,
        ),
        narrative=assessment.narrative,
        information_gaps=list(assessment.information_gaps),
        evidence_ids=list(assessment.evidence_ids),
        subject_entity_ids=list(assessment.subject_entity_ids),
        provenance=ProvenanceOutput(
            source_system=assessment.provenance.source_system,
            source_id=assessment.provenance.source_id,
            retrieved_or_ingested_at=assessment.provenance.retrieved_or_ingested_at,
            transformation_chain=list(assessment.provenance.transformation_chain),
            is_synthetic=assessment.provenance.is_synthetic,
            origin_type=assessment.provenance.origin_type,
            generation_metadata=(
                GenerationMetadataOutput(
                    generator_name=generation_metadata.generator_name,
                    generator_version=generation_metadata.generator_version,
                    seed=generation_metadata.seed,
                    generated_at=generation_metadata.generated_at,
                )
                if generation_metadata is not None
                else None
            ),
        ),
    )


# --- list_assessments -------------------------------------------------------


class ListAssessmentsInput(BaseModel):
    """The ``list_assessments`` tool's sole input (ADR-0020 D5): a bounded
    ``limit`` applied AFTER ``ListAssessments.execute()`` returns every
    stored assessment -- the underlying service/repository read itself is
    unbounded before this truncation (documented tradeoff, not silently
    hidden; see ``app.mcp.tools.list_assessments``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    limit: int = Field(default=50, ge=1, le=200)


class AssessmentSummaryOutput(BaseModel):
    """The ``list_assessments`` tool's per-item output: exactly the
    approved HTTP/operator summary field set (structurally identical to
    ``AssessmentSummaryResponse``) -- no broader fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    assessment_id: UUID
    risk_score: float
    risk_tier: RiskTier
    review_status: ReviewStatus
    human_approved: bool
    is_synthetic: bool
    generated_at: datetime
    model_version: str


class ListAssessmentsOutput(BaseModel):
    """Wire-envelope-only wrapper used solely for this tool's declared MCP
    ``output_schema``/``structured_content`` (a JSON-RPC tool result's
    structured content is conventionally an object, not a bare array) --
    ``app.mcp.tools.list_assessments`` itself returns the bounded
    ``list[AssessmentSummaryOutput]`` directly; ``app.mcp.server`` wraps it
    under this single ``items`` key at the protocol boundary."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: list[AssessmentSummaryOutput]


def assessment_to_mcp_summary_output(assessment: Assessment) -> AssessmentSummaryOutput:
    return AssessmentSummaryOutput(
        assessment_id=assessment.assessment_id,
        risk_score=assessment.risk_score,
        risk_tier=assessment.risk_tier,
        review_status=assessment.review_status,
        human_approved=assessment.human_approved,
        is_synthetic=assessment.is_synthetic,
        generated_at=assessment.generated_at,
        model_version=assessment.model_version,
    )


# --- get_audit_history -------------------------------------------------------


class GetAuditHistoryInput(BaseModel):
    """The ``get_audit_history`` tool's sole input (ADR-0020 D5): one
    ``assessment_id``, nothing else."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    assessment_id: UUID


class AuditEventOutput(BaseModel):
    """One ``get_audit_history`` result item: structurally identical to
    ``AuditEventResponse``. Read-only visibility into the append-only
    ``AuditEvent`` trail -- this tool never appends one (ADR-0020 D7)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: UUID
    action: AuditAction
    occurred_at: datetime
    actor: str
    actor_type: str
    subject_type: str
    subject_id: UUID
    previous_state: str | None
    new_state: str | None
    reason: str | None
    ruleset_version: str | None
    details: dict[str, str]
    is_synthetic: bool
    provenance: ProvenanceOutput | None


class AuditHistoryOutput(BaseModel):
    """Wire-envelope-only wrapper -- see ``ListAssessmentsOutput``'s
    identical rationale."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: list[AuditEventOutput]


def audit_event_to_mcp_output(event: AuditEvent) -> AuditEventOutput:
    provenance = (
        ProvenanceOutput(
            source_system=event.provenance.source_system,
            source_id=event.provenance.source_id,
            retrieved_or_ingested_at=event.provenance.retrieved_or_ingested_at,
            transformation_chain=list(event.provenance.transformation_chain),
            is_synthetic=event.provenance.is_synthetic,
            origin_type=event.provenance.origin_type,
            generation_metadata=(
                GenerationMetadataOutput(
                    generator_name=event.provenance.generation_metadata.generator_name,
                    generator_version=event.provenance.generation_metadata.generator_version,
                    seed=event.provenance.generation_metadata.seed,
                    generated_at=event.provenance.generation_metadata.generated_at,
                )
                if event.provenance.generation_metadata is not None
                else None
            ),
        )
        if event.provenance is not None
        else None
    )
    return AuditEventOutput(
        event_id=event.event_id,
        action=event.action,
        occurred_at=event.occurred_at,
        actor=event.actor,
        actor_type=event.actor_type,
        subject_type=event.subject_type,
        subject_id=event.subject_id,
        previous_state=event.previous_state,
        new_state=event.new_state,
        reason=event.reason,
        ruleset_version=event.ruleset_version,
        details=dict(event.details),
        is_synthetic=event.is_synthetic,
        provenance=provenance,
    )


# --- get_human_review_disposition -------------------------------------------


class GetHumanReviewDispositionInput(BaseModel):
    """The ``get_human_review_disposition`` tool's sole input (ADR-0020
    D5/D6): one ``assessment_id``, nothing else -- NEVER a ``reviewer_id``
    or any other actor-identity field."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    assessment_id: UUID


class HumanReviewOutput(BaseModel):
    """One stored ``HumanReview`` (structurally identical to
    ``HumanReviewResponse``) -- read-only visibility into the existing,
    authoritative disposition history. Never itself a decision, and never
    computed from ``current_disposition()`` (ADR-0020 D6)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    review_id: UUID
    assessment_id: UUID
    reviewer_id: str
    decision: ReviewStatus
    rationale: str
    reviewed_at: datetime
    revised_assessment: AssessmentOutput | None = None
    escalation_reason: str | None = None
    is_synthetic: bool
    reviewed_packet_id: UUID | None = None


class HumanReviewDispositionOutput(BaseModel):
    """Wire-envelope-only wrapper -- see ``ListAssessmentsOutput``'s
    identical rationale."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: list[HumanReviewOutput]


def human_review_to_mcp_output(review: HumanReview) -> HumanReviewOutput:
    revised_assessment = (
        assessment_to_mcp_output(review.revised_assessment)
        if review.revised_assessment is not None
        else None
    )
    return HumanReviewOutput(
        review_id=review.review_id,
        assessment_id=review.assessment_id,
        reviewer_id=review.reviewer_id,
        decision=review.decision,
        rationale=review.rationale,
        reviewed_at=review.reviewed_at,
        revised_assessment=revised_assessment,
        escalation_reason=review.escalation_reason,
        is_synthetic=review.is_synthetic,
        reviewed_packet_id=review.reviewed_packet_id,
    )


# --- get_review_packet -------------------------------------------------------


class GetReviewPacketInput(BaseModel):
    """The ``get_review_packet`` tool's sole input (ADR-0020 D5): one
    ``assessment_id``, nothing else -- resolves via
    ``GetHumanReviewPacket.execute_for_assessment``, the latest packet for
    that assessment (never by ``packet_id``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    assessment_id: UUID


class AnalysisClaimOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    claim_id: UUID
    claim_type: ClaimType
    claim_text: str
    support_level: EvidenceReliability
    supporting_citation_ids: list[UUID]
    contradicting_citation_ids: list[UUID]
    has_sufficient_support: bool
    insufficient_support_reason: str | None
    generator_id: str
    generator_version: str
    dataset_snapshot_id: UUID
    scenario_id: UUID
    assessment_id: UUID | None
    is_synthetic: bool
    provenance: dict[str, object]


class EvidenceCitationOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    citation_id: UUID
    chunk_id: UUID
    document_id: UUID
    quoted_excerpt: str
    source_chunk_checksum: str
    retrieval_score: float
    classification: EvidentiaryStance
    is_synthetic: bool
    created_at: datetime
    provenance: dict[str, object]


class ClaimEvidenceLinkOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    link_id: UUID
    claim_id: UUID
    citation_id: UUID
    relationship: ClaimEvidenceRelationship
    link_version: str
    is_synthetic: bool
    created_at: datetime
    provenance: dict[str, object]


class AnalystNarrativeSegmentOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    segment_id: UUID
    sequence_index: int
    segment_kind: AnalystSegmentKind
    text: str
    cited_citation_ids: list[UUID]


class AnalystOutputOutput(BaseModel):
    """Structurally identical to ``AnalystOutputResponse`` -- never carries
    ``diagnostic_excerpt`` (ADR-0014 D11's default-exclusion policy, unchanged
    by Phase 13)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    output_id: UUID
    schema_version: str
    human_review_packet_id: UUID
    attempt_id: UUID
    segments: list[AnalystNarrativeSegmentOutput]
    should_abstain: bool
    abstention_reason_codes: list[str]
    uncertainty_lower: float | None
    uncertainty_upper: float | None
    provider_id: str
    provider_adapter_version: str
    provider_model_id: str
    prompt_id: str
    prompt_version: str
    context_builder_version: str
    generator_id: str
    generator_version: str
    input_context_hash: str
    normalized_output_hash: str
    finish_reason: str | None
    provider_request_id: str | None
    token_usage_prompt: int | None
    token_usage_completion: int | None
    token_usage_total: int | None
    latency_ms: int | None
    is_synthetic: bool
    provenance: dict[str, object]
    created_at: datetime
    disclosure: str
    checksum: str


class VerificationCheckResultOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    check_id: VerificationCheckId
    passed: bool
    is_deterministically_checkable: bool
    detail: str


class VerificationResultOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    verification_id: UUID
    analyst_output_id: UUID
    verifier_id: str
    verifier_version: str
    checks: list[VerificationCheckResultOutput]
    overall_status: VerificationStatus
    is_synthetic: bool
    provenance: dict[str, object]
    created_at: datetime
    disclosure: str
    checksum: str


class ReviewPacketOutput(BaseModel):
    """The ``get_review_packet`` tool's output: structurally identical,
    field for field, to ``HumanReviewPacketResponse`` -- verified by
    ``backend/tests/unit/mcp/test_get_review_packet.py``'s recursive
    key-set parity test. ``decision``/``reviewer_id``/``rationale``/
    ``decided_at`` are the FROZEN packet-build-time snapshot (ADR-0020
    the Task 13C implementation brief's packet/current-review distinction)
    -- never live ``HumanReview`` authority; only
    ``current_human_review`` is freshly resolved visibility."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    packet_id: UUID
    schema_version: str
    dataset_snapshot_id: UUID | None
    scenario_id: UUID | None
    assessment_id: UUID | None
    explanation_id: UUID
    evidence_bundle_id: UUID
    explanation_kind: ExplanationKind
    raw_probability: float | None
    calibrated_probability: float | None
    risk_score: float | None
    risk_tier: RiskTier | None
    threshold: float | None
    should_abstain: bool
    abstention_reason_codes: list[str]
    uncertainty_lower: float | None
    uncertainty_upper: float | None
    supporting_evidence_count: int
    contradicting_evidence_count: int
    missing_evidence_indicators: bool
    baseline_vs_trained_comparison: dict[str, float] | None
    model_version: str | None
    ruleset_version: str | None
    is_synthetic: bool
    decision: ReviewStatus | None
    reviewer_id: str | None
    rationale: str | None
    decided_at: datetime | None
    created_at: datetime
    disclosure: str = Field(min_length=1)
    checksum: str
    provenance: dict[str, object]
    claims: list[AnalysisClaimOutput]
    citations: list[EvidenceCitationOutput]
    links: list[ClaimEvidenceLinkOutput]
    analyst_output: AnalystOutputOutput | None = None
    verification_result: VerificationResultOutput | None = None
    analyst_composition_availability: AnalystCompositionAvailability = (
        AnalystCompositionAvailability.NOT_GENERATED
    )
    current_human_review: HumanReviewOutput | None = None


def analysis_claim_to_mcp_output(claim: AnalysisClaim) -> AnalysisClaimOutput:
    return AnalysisClaimOutput(
        claim_id=claim.claim_id,
        claim_type=claim.claim_type,
        claim_text=claim.claim_text,
        support_level=claim.support_level,
        supporting_citation_ids=list(claim.supporting_citation_ids),
        contradicting_citation_ids=list(claim.contradicting_citation_ids),
        has_sufficient_support=claim.has_sufficient_support,
        insufficient_support_reason=claim.insufficient_support_reason,
        generator_id=claim.generator_id,
        generator_version=claim.generator_version,
        dataset_snapshot_id=claim.dataset_snapshot_id,
        scenario_id=claim.scenario_id,
        assessment_id=claim.assessment_id,
        is_synthetic=claim.is_synthetic,
        provenance=claim.provenance.model_dump(mode="json"),
    )


def evidence_citation_to_mcp_output(citation: EvidenceCitation) -> EvidenceCitationOutput:
    return EvidenceCitationOutput(
        citation_id=citation.citation_id,
        chunk_id=citation.chunk_id,
        document_id=citation.document_id,
        quoted_excerpt=citation.quoted_excerpt,
        source_chunk_checksum=citation.source_chunk_checksum,
        retrieval_score=citation.retrieval_score,
        classification=citation.classification,
        is_synthetic=citation.is_synthetic,
        created_at=citation.created_at,
        provenance=citation.provenance.model_dump(mode="json"),
    )


def claim_evidence_link_to_mcp_output(link: ClaimEvidenceLink) -> ClaimEvidenceLinkOutput:
    return ClaimEvidenceLinkOutput(
        link_id=link.link_id,
        claim_id=link.claim_id,
        citation_id=link.citation_id,
        relationship=link.relationship,
        link_version=link.link_version,
        is_synthetic=link.is_synthetic,
        created_at=link.created_at,
        provenance=link.provenance.model_dump(mode="json"),
    )


def analyst_narrative_segment_to_mcp_output(
    segment: AnalystNarrativeSegment,
) -> AnalystNarrativeSegmentOutput:
    return AnalystNarrativeSegmentOutput(
        segment_id=segment.segment_id,
        sequence_index=segment.sequence_index,
        segment_kind=segment.segment_kind,
        text=segment.text,
        cited_citation_ids=list(segment.cited_citation_ids),
    )


def analyst_output_to_mcp_output(output: AnalystOutput) -> AnalystOutputOutput:
    return AnalystOutputOutput(
        output_id=output.output_id,
        schema_version=output.schema_version,
        human_review_packet_id=output.human_review_packet_id,
        attempt_id=output.attempt_id,
        segments=[
            analyst_narrative_segment_to_mcp_output(segment) for segment in output.segments
        ],
        should_abstain=output.should_abstain,
        abstention_reason_codes=list(output.abstention_reason_codes),
        uncertainty_lower=output.uncertainty_lower,
        uncertainty_upper=output.uncertainty_upper,
        provider_id=output.provider_id,
        provider_adapter_version=output.provider_adapter_version,
        provider_model_id=output.provider_model_id,
        prompt_id=output.prompt_id,
        prompt_version=output.prompt_version,
        context_builder_version=output.context_builder_version,
        generator_id=output.generator_id,
        generator_version=output.generator_version,
        input_context_hash=output.input_context_hash,
        normalized_output_hash=output.normalized_output_hash,
        finish_reason=output.finish_reason,
        provider_request_id=output.provider_request_id,
        token_usage_prompt=output.token_usage_prompt,
        token_usage_completion=output.token_usage_completion,
        token_usage_total=output.token_usage_total,
        latency_ms=output.latency_ms,
        is_synthetic=output.is_synthetic,
        provenance=output.provenance.model_dump(mode="json"),
        created_at=output.created_at,
        disclosure=output.disclosure,
        checksum=output.checksum,
    )


def verification_check_result_to_mcp_output(
    check: VerificationCheckResult,
) -> VerificationCheckResultOutput:
    return VerificationCheckResultOutput(
        check_id=check.check_id,
        passed=check.passed,
        is_deterministically_checkable=check.is_deterministically_checkable,
        detail=check.detail,
    )


def verification_result_to_mcp_output(result: VerificationResult) -> VerificationResultOutput:
    return VerificationResultOutput(
        verification_id=result.verification_id,
        analyst_output_id=result.analyst_output_id,
        verifier_id=result.verifier_id,
        verifier_version=result.verifier_version,
        checks=[verification_check_result_to_mcp_output(check) for check in result.checks],
        overall_status=result.overall_status,
        is_synthetic=result.is_synthetic,
        provenance=result.provenance.model_dump(mode="json"),
        created_at=result.created_at,
        disclosure=result.disclosure,
        checksum=result.checksum,
    )


def review_packet_to_mcp_output(
    packet: HumanReviewPacket,
    claims: list[AnalysisClaim],
    citations: list[EvidenceCitation],
    links: list[ClaimEvidenceLink],
    analyst_composition: tuple[AnalystOutput, VerificationResult] | None,
    analyst_composition_availability: AnalystCompositionAvailability,
    current_human_review: HumanReview | None,
) -> ReviewPacketOutput:
    analyst_output_output = (
        analyst_output_to_mcp_output(analyst_composition[0])
        if analyst_composition is not None
        else None
    )
    verification_result_output = (
        verification_result_to_mcp_output(analyst_composition[1])
        if analyst_composition is not None
        else None
    )
    current_human_review_output = (
        human_review_to_mcp_output(current_human_review)
        if current_human_review is not None
        else None
    )
    return ReviewPacketOutput(
        packet_id=packet.packet_id,
        schema_version=packet.schema_version,
        dataset_snapshot_id=packet.dataset_snapshot_id,
        scenario_id=packet.scenario_id,
        assessment_id=packet.assessment_id,
        explanation_id=packet.explanation_id,
        evidence_bundle_id=packet.evidence_bundle_id,
        explanation_kind=packet.explanation_kind,
        raw_probability=packet.raw_probability,
        calibrated_probability=packet.calibrated_probability,
        risk_score=packet.risk_score,
        risk_tier=packet.risk_tier,
        threshold=packet.threshold,
        should_abstain=packet.should_abstain,
        abstention_reason_codes=list(packet.abstention_reason_codes),
        uncertainty_lower=packet.uncertainty_lower,
        uncertainty_upper=packet.uncertainty_upper,
        supporting_evidence_count=packet.supporting_evidence_count,
        contradicting_evidence_count=packet.contradicting_evidence_count,
        missing_evidence_indicators=packet.missing_evidence_indicators,
        baseline_vs_trained_comparison=packet.baseline_vs_trained_comparison,
        model_version=packet.model_version,
        ruleset_version=packet.ruleset_version,
        is_synthetic=packet.is_synthetic,
        decision=packet.decision,
        reviewer_id=packet.reviewer_id,
        rationale=packet.rationale,
        decided_at=packet.decided_at,
        created_at=packet.created_at,
        disclosure=packet.disclosure,
        checksum=packet.checksum,
        provenance=packet.provenance.model_dump(mode="json"),
        claims=[analysis_claim_to_mcp_output(claim) for claim in claims],
        citations=[evidence_citation_to_mcp_output(citation) for citation in citations],
        links=[claim_evidence_link_to_mcp_output(link) for link in links],
        analyst_output=analyst_output_output,
        verification_result=verification_result_output,
        analyst_composition_availability=analyst_composition_availability,
        current_human_review=current_human_review_output,
    )
