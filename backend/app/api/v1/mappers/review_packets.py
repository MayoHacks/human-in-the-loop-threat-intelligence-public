"""Mapper from a stored ``HumanReviewPacket`` aggregate to its response DTO
(ADR-0013, Task 5A-5).

Additively widened (ADR-0014, Task 6E, resolves AR-2) to also map the
optional analyst ``(AnalystOutput, VerificationResult)`` sibling pair --
``None``/``None`` when absent.

Further widened (ADR-0014 D7 point 4, Task 6E defect fix) to faithfully
serialize whichever ``AnalystCompositionAvailability`` the already-gated
``GetHumanReviewPacket.execute`` result carries. This module never
re-derives eligibility itself -- ``analyst_composition`` is trusted exactly
as given: if the caller passes a non-``None`` composition, its narrative is
mapped; the service is solely responsible for never passing an ineligible
one."""

from app.api.v1.mappers.analyst import analyst_output_to_response, verification_result_to_response
from app.api.v1.mappers.reviews import human_review_to_response
from app.api.v1.schemas.review_packets import (
    AnalysisClaimResponse,
    ClaimEvidenceLinkResponse,
    EvidenceCitationResponse,
    HumanReviewPacketResponse,
)
from app.schemas.analyst import AnalystCompositionAvailability, AnalystOutput, VerificationResult
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.schemas.review import HumanReview


def analysis_claim_to_response(claim: AnalysisClaim) -> AnalysisClaimResponse:
    return AnalysisClaimResponse(
        claim_id=claim.claim_id,
        claim_type=claim.claim_type.value,
        claim_text=claim.claim_text,
        support_level=claim.support_level.value,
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


def evidence_citation_to_response(citation: EvidenceCitation) -> EvidenceCitationResponse:
    return EvidenceCitationResponse(
        citation_id=citation.citation_id,
        chunk_id=citation.chunk_id,
        document_id=citation.document_id,
        quoted_excerpt=citation.quoted_excerpt,
        source_chunk_checksum=citation.source_chunk_checksum,
        retrieval_score=citation.retrieval_score,
        classification=citation.classification.value,
        is_synthetic=citation.is_synthetic,
        created_at=citation.created_at,
        provenance=citation.provenance.model_dump(mode="json"),
    )


def claim_evidence_link_to_response(link: ClaimEvidenceLink) -> ClaimEvidenceLinkResponse:
    return ClaimEvidenceLinkResponse(
        link_id=link.link_id,
        claim_id=link.claim_id,
        citation_id=link.citation_id,
        relationship=link.relationship.value,
        link_version=link.link_version,
        is_synthetic=link.is_synthetic,
        created_at=link.created_at,
        provenance=link.provenance.model_dump(mode="json"),
    )


def human_review_packet_to_response(
    packet: HumanReviewPacket,
    claims: list[AnalysisClaim],
    citations: list[EvidenceCitation],
    links: list[ClaimEvidenceLink],
    analyst_composition: tuple[AnalystOutput, VerificationResult] | None = None,
    analyst_composition_availability: AnalystCompositionAvailability = (
        AnalystCompositionAvailability.NOT_GENERATED
    ),
    current_human_review: HumanReview | None = None,
) -> HumanReviewPacketResponse:
    analyst_output_response = (
        analyst_output_to_response(analyst_composition[0])
        if analyst_composition is not None
        else None
    )
    verification_result_response = (
        verification_result_to_response(analyst_composition[1])
        if analyst_composition is not None
        else None
    )
    current_human_review_response = (
        human_review_to_response(current_human_review)
        if current_human_review is not None
        else None
    )
    return HumanReviewPacketResponse(
        packet_id=packet.packet_id,
        schema_version=packet.schema_version,
        dataset_snapshot_id=packet.dataset_snapshot_id,
        scenario_id=packet.scenario_id,
        assessment_id=packet.assessment_id,
        explanation_id=packet.explanation_id,
        evidence_bundle_id=packet.evidence_bundle_id,
        explanation_kind=packet.explanation_kind.value,
        raw_probability=packet.raw_probability,
        calibrated_probability=packet.calibrated_probability,
        risk_score=packet.risk_score,
        risk_tier=packet.risk_tier.value if packet.risk_tier is not None else None,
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
        decision=packet.decision.value if packet.decision is not None else None,
        reviewer_id=packet.reviewer_id,
        rationale=packet.rationale,
        decided_at=packet.decided_at,
        created_at=packet.created_at,
        disclosure=packet.disclosure,
        checksum=packet.checksum,
        provenance=packet.provenance.model_dump(mode="json"),
        claims=[analysis_claim_to_response(claim) for claim in claims],
        citations=[evidence_citation_to_response(citation) for citation in citations],
        links=[claim_evidence_link_to_response(link) for link in links],
        analyst_output=analyst_output_response,
        verification_result=verification_result_response,
        analyst_composition_availability=analyst_composition_availability.value,
        current_human_review=current_human_review_response,
    )
