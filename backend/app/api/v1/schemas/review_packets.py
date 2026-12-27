"""Phase 5A human-review-packet API v1 DTOs (ADR-0013, Task 5A-5).

Read-only: no request DTO -- review packets are produced out-of-band via
``build_review_packet.py``/``BuildHumanReviewPacket``, never via HTTP
(decision W.5). This module never carries a ``HumanReview.review_status``
mutation of any kind -- it is a strict read of an already-built,
already-persisted aggregate. ``disclosure`` is mandatory and non-empty.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.schemas.analyst import AnalystOutputResponse, VerificationResultResponse
from app.api.v1.schemas.reviews import HumanReviewResponse


class AnalysisClaimResponse(BaseModel):
    """Response-side mirror of one stored ``AnalysisClaim``."""

    model_config = ConfigDict(frozen=True)

    claim_id: UUID
    claim_type: str
    claim_text: str
    support_level: str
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


class EvidenceCitationResponse(BaseModel):
    """Response-side mirror of one stored ``EvidenceCitation``."""

    model_config = ConfigDict(frozen=True)

    citation_id: UUID
    chunk_id: UUID
    document_id: UUID
    quoted_excerpt: str
    source_chunk_checksum: str
    retrieval_score: float
    classification: str
    is_synthetic: bool
    created_at: datetime
    provenance: dict[str, object]


class ClaimEvidenceLinkResponse(BaseModel):
    """Response-side mirror of one stored ``ClaimEvidenceLink``."""

    model_config = ConfigDict(frozen=True)

    link_id: UUID
    claim_id: UUID
    citation_id: UUID
    relationship: str
    link_version: str
    is_synthetic: bool
    created_at: datetime
    provenance: dict[str, object]


class HumanReviewPacketResponse(BaseModel):
    """Response-side mirror of a stored ``HumanReviewPacket`` aggregate,
    including its claims/citations/links (plan section N/J). Never carries a
    ``RetrievalGroundTruthLabel`` field (layer 5/5 of the evaluation-truth
    isolation guarantee, plan section K).

    ``analyst_output``/``verification_result`` (ADR-0014, Task 6E, resolves
    AR-2) are new, purely **additive** optional fields -- ``None`` when no
    analyst narrative has been generated yet for this packet, a legitimate,
    expected state, never an error. No existing field on this response DTO
    is altered. Neither ``AnalystOutputResponse`` nor
    ``VerificationResultResponse`` ever carries ``diagnostic_excerpt``/
    ``failure_detail`` (ADR-0014 D11's default-exclusion policy).

    ``analyst_composition_availability`` (ADR-0014 D7 point 4, Task 6E defect
    fix) is a purely additive, machine-readable
    ``AnalystCompositionAvailability`` value that always distinguishes "no
    analyst attempt exists yet" (``not_generated``) from "an attempt exists
    but its ``VerificationResult.overall_status`` is not eligible for
    default composition" (``agent_narrative_unavailable``) from "composed
    normally" (``available``); ``analyst_output``/``verification_result``
    are both ``None`` in the first two states and are never populated from
    an ineligible artifact -- never a human review decision or autonomous
    disposition.

    ``current_human_review`` (Task 8E, ADR-0016) is a purely additive
    optional field carrying the *current*, freshly resolved ``HumanReview``
    for this packet's assessment (the latest by ``reviewed_at``, via
    ``GetHumanReviewPacket.get_current_review``), or ``None`` if no review
    exists yet. It is distinct from -- and never conflated with -- the flat
    ``decision``/``reviewer_id``/``rationale``/``decided_at`` fields above:
    those are a frozen, build-time snapshot captured when this packet was
    composed and never change afterward, while ``current_human_review``
    reflects whatever the latest disposition is at the moment this response
    is served, even if a review was completed after the packet was built."""

    model_config = ConfigDict(frozen=True)

    packet_id: UUID
    schema_version: str
    dataset_snapshot_id: UUID | None
    scenario_id: UUID | None
    assessment_id: UUID | None
    explanation_id: UUID
    evidence_bundle_id: UUID
    explanation_kind: str
    raw_probability: float | None
    calibrated_probability: float | None
    risk_score: float | None
    risk_tier: str | None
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
    decision: str | None
    reviewer_id: str | None
    rationale: str | None
    decided_at: datetime | None
    created_at: datetime
    disclosure: str = Field(min_length=1)
    checksum: str
    provenance: dict[str, object]
    claims: list[AnalysisClaimResponse]
    citations: list[EvidenceCitationResponse]
    links: list[ClaimEvidenceLinkResponse]
    analyst_output: AnalystOutputResponse | None = None
    verification_result: VerificationResultResponse | None = None
    analyst_composition_availability: str = "not_generated"
    current_human_review: HumanReviewResponse | None = None
