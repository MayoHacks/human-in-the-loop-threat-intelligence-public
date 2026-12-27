"""Pure ``AnalysisClaim`` construction and ``HumanReviewPacket`` composition
(ADR-0013, Task 5A-4B, plan sections I/J).

``construct_claims`` builds the deterministic, rule-based claim set from an
already-loaded ``ExplanationPacket``/``EvidenceBundle``/already-built
citation list -- driven exclusively by ``app.claims.templates``'s fixed
templates, never free-form narrative.

``compose_human_review_packet`` accepts already-loaded ``Assessment``,
``ExplanationPacket``, ``EvidenceBundle``, ``list[AnalysisClaim]``, and
``HumanReview | None`` as plain arguments and returns a ``HumanReviewPacket``
carrying only ids/summary fields -- never the full nested objects (plan
section J's 2026-08-03 correction). No repository Protocol or
``app.services`` import (verified by
``backend/tests/unit/claims/test_architecture_boundary.py``). Packet
generation **never** calls ``submit_review()`` or constructs a
``HumanReview`` -- ``human_review`` is read-only input here, never written.

``checksum`` is left at a fixed placeholder (``"0" * 64``) by
``compose_human_review_packet`` -- computing and substituting the real
checksum is the persistence layer's responsibility
(``app.adapters.postgres.retrieval_mappers
.recompute_human_review_packet_checksum``), exactly mirroring
``app.explanation.packet``'s identical placeholder-then-recompute pattern.
"""

from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from app.claims.templates import (
    CLAIM_GENERATOR_ID,
    CLAIM_TEMPLATE_SET_VERSION,
    evidence_support_text,
    insufficient_evidence_text,
    risk_summary_logistic_text,
    risk_summary_rules_text,
    uncertainty_note_text,
)
from app.schemas.assessment import Assessment
from app.schemas.claims import (
    HUMAN_REVIEW_PACKET_DISCLOSURE_TEXT,
    AnalysisClaim,
    EvidenceCitation,
    HumanReviewPacket,
)
from app.schemas.enums import ClaimType, EvidenceReliability, EvidentiaryStance, ExplanationKind
from app.schemas.explanation import ExplanationPacket
from app.schemas.provenance import Provenance
from app.schemas.retrieval import EvidenceBundle
from app.schemas.review import HumanReview

_PLACEHOLDER_CHECKSUM = "0" * 64


def construct_claims(
    *,
    explanation: ExplanationPacket,
    evidence_bundle: EvidenceBundle,
    citations: list[EvidenceCitation],
    dataset_snapshot_id: UUID,
    scenario_id: UUID,
    assessment_id: UUID | None,
    created_at: datetime,
    provenance_factory: Callable[[UUID], Provenance],
    claim_id_factory: Callable[[], UUID],
) -> list[AnalysisClaim]:
    """Builds the deterministic claim set for one packet build.

    ``citations`` must be in the same order as, and one-to-one with,
    ``evidence_bundle.items`` (the shape ``app.claims.citation
    .build_citations_for_bundle`` produces) -- this function zips them
    together to classify each citation as supporting/contradicting/neutral
    per its owning ``RankedEvidenceItem.classification``.
    """
    if len(citations) != len(evidence_bundle.items):
        raise ValueError(
            "citations must have exactly one entry per evidence_bundle.items entry, in order"
        )

    supporting_citation_ids: list[UUID] = []
    contradicting_citation_ids: list[UUID] = []
    for item, citation in zip(evidence_bundle.items, citations, strict=True):
        if citation.chunk_id != item.evidence_chunk_id:
            raise ValueError(
                f"citation {citation.citation_id} chunk_id {citation.chunk_id} does not match "
                f"the corresponding bundle item's evidence_chunk_id {item.evidence_chunk_id} -- "
                "citations must be constructed from bundle members only, in bundle order."
            )
        if item.classification == EvidentiaryStance.SUPPORTING:
            supporting_citation_ids.append(citation.citation_id)
        elif item.classification == EvidentiaryStance.CONTRADICTING:
            contradicting_citation_ids.append(citation.citation_id)

    claims: list[AnalysisClaim] = []

    def _new_claim(
        *,
        claim_type: ClaimType,
        claim_text: str,
        support_level: EvidenceReliability,
        supporting_ids: list[UUID],
        contradicting_ids: list[UUID],
        has_sufficient_support: bool,
        insufficient_support_reason: str | None,
    ) -> AnalysisClaim:
        claim_id = claim_id_factory()
        return AnalysisClaim(
            claim_id=claim_id,
            claim_type=claim_type,
            claim_text=claim_text,
            support_level=support_level,
            supporting_citation_ids=supporting_ids,
            contradicting_citation_ids=contradicting_ids,
            has_sufficient_support=has_sufficient_support,
            insufficient_support_reason=insufficient_support_reason,
            generator_id=CLAIM_GENERATOR_ID,
            generator_version=CLAIM_TEMPLATE_SET_VERSION,
            provenance=provenance_factory(claim_id),
            dataset_snapshot_id=dataset_snapshot_id,
            scenario_id=scenario_id,
            assessment_id=assessment_id,
        )

    # 1. RISK_SUMMARY -- always constructed, derived directly from
    # explanation output, not itself evidence-grounded.
    if explanation.explanation_kind == ExplanationKind.LOGISTIC_REGRESSION:
        assert explanation.calibrated_probability is not None
        assert explanation.threshold is not None
        risk_text = risk_summary_logistic_text(
            calibrated_probability=explanation.calibrated_probability,
            threshold=explanation.threshold,
            should_abstain=explanation.should_abstain,
        )
    else:
        # DETERMINISTIC_RULES: risk_score/risk_tier live on the Assessment,
        # not on ExplanationPacket -- resolved by the caller (services.claims)
        # via a small helper; ExplanationPacket alone carries no
        # risk_score/risk_tier field. See app.services.claims for the
        # Assessment-aware wrapper that supplies these two values.
        raise ValueError(
            "construct_claims requires the LOGISTIC_REGRESSION explanation_kind path here; "
            "the DETERMINISTIC_RULES path is handled by construct_claims_for_rules_assessment"
        )
    claims.append(
        _new_claim(
            claim_type=ClaimType.RISK_SUMMARY,
            claim_text=risk_text,
            support_level=EvidenceReliability.UNKNOWN,
            supporting_ids=[],
            contradicting_ids=[],
            has_sufficient_support=False,
            insufficient_support_reason=(
                "Risk summary is derived directly from explanation output; it is not itself "
                "an evidence-grounded claim."
            ),
        )
    )

    _append_shared_claims(
        claims,
        supporting_citation_ids=supporting_citation_ids,
        contradicting_citation_ids=contradicting_citation_ids,
        uncertainty_lower=explanation.uncertainty_lower,
        uncertainty_upper=explanation.uncertainty_upper,
        new_claim=_new_claim,
    )
    return claims


def construct_claims_for_rules_assessment(
    *,
    assessment: Assessment,
    evidence_bundle: EvidenceBundle,
    citations: list[EvidenceCitation],
    dataset_snapshot_id: UUID,
    scenario_id: UUID,
    created_at: datetime,
    provenance_factory: Callable[[UUID], Provenance],
    claim_id_factory: Callable[[], UUID],
) -> list[AnalysisClaim]:
    """The DETERMINISTIC_RULES-path equivalent of ``construct_claims``:
    ``risk_score``/``risk_tier`` live on the Phase 2 ``Assessment``, not on
    ``ExplanationPacket`` (which carries no such field for this family), so
    this dedicated function takes ``assessment`` directly rather than
    threading an extra optional parameter through ``construct_claims``."""
    if len(citations) != len(evidence_bundle.items):
        raise ValueError(
            "citations must have exactly one entry per evidence_bundle.items entry, in order"
        )

    supporting_citation_ids: list[UUID] = []
    contradicting_citation_ids: list[UUID] = []
    for item, citation in zip(evidence_bundle.items, citations, strict=True):
        if citation.chunk_id != item.evidence_chunk_id:
            raise ValueError(
                f"citation {citation.citation_id} chunk_id {citation.chunk_id} does not match "
                f"the corresponding bundle item's evidence_chunk_id {item.evidence_chunk_id}."
            )
        if item.classification == EvidentiaryStance.SUPPORTING:
            supporting_citation_ids.append(citation.citation_id)
        elif item.classification == EvidentiaryStance.CONTRADICTING:
            contradicting_citation_ids.append(citation.citation_id)

    claims: list[AnalysisClaim] = []

    def _new_claim(
        *,
        claim_type: ClaimType,
        claim_text: str,
        support_level: EvidenceReliability,
        supporting_ids: list[UUID],
        contradicting_ids: list[UUID],
        has_sufficient_support: bool,
        insufficient_support_reason: str | None,
    ) -> AnalysisClaim:
        claim_id = claim_id_factory()
        return AnalysisClaim(
            claim_id=claim_id,
            claim_type=claim_type,
            claim_text=claim_text,
            support_level=support_level,
            supporting_citation_ids=supporting_ids,
            contradicting_citation_ids=contradicting_ids,
            has_sufficient_support=has_sufficient_support,
            insufficient_support_reason=insufficient_support_reason,
            generator_id=CLAIM_GENERATOR_ID,
            generator_version=CLAIM_TEMPLATE_SET_VERSION,
            provenance=provenance_factory(claim_id),
            dataset_snapshot_id=dataset_snapshot_id,
            scenario_id=scenario_id,
            assessment_id=assessment.assessment_id,
        )

    claims.append(
        _new_claim(
            claim_type=ClaimType.RISK_SUMMARY,
            claim_text=risk_summary_rules_text(
                risk_score=assessment.risk_score, risk_tier=assessment.risk_tier.value
            ),
            support_level=EvidenceReliability.UNKNOWN,
            supporting_ids=[],
            contradicting_ids=[],
            has_sufficient_support=False,
            insufficient_support_reason=(
                "Risk summary is derived directly from explanation output; it is not itself "
                "an evidence-grounded claim."
            ),
        )
    )

    _append_shared_claims(
        claims,
        supporting_citation_ids=supporting_citation_ids,
        contradicting_citation_ids=contradicting_citation_ids,
        uncertainty_lower=None,
        uncertainty_upper=None,
        new_claim=_new_claim,
    )
    return claims


def _append_shared_claims(
    claims: list[AnalysisClaim],
    *,
    supporting_citation_ids: list[UUID],
    contradicting_citation_ids: list[UUID],
    uncertainty_lower: float | None,
    uncertainty_upper: float | None,
    new_claim: Callable[..., AnalysisClaim],
) -> None:
    """Shared EVIDENCE_SUPPORT/UNCERTAINTY_NOTE/INSUFFICIENT_EVIDENCE
    construction, identical for both explanation families."""
    has_sufficient_support = bool(supporting_citation_ids)
    claims.append(
        new_claim(
            claim_type=ClaimType.EVIDENCE_SUPPORT,
            claim_text=evidence_support_text(
                supporting_count=len(supporting_citation_ids),
                contradicting_count=len(contradicting_citation_ids),
            ),
            support_level=(
                EvidenceReliability.HIGH if has_sufficient_support else EvidenceReliability.UNKNOWN
            ),
            supporting_ids=supporting_citation_ids,
            contradicting_ids=contradicting_citation_ids,
            has_sufficient_support=has_sufficient_support,
            insufficient_support_reason=(
                None
                if has_sufficient_support
                else "No supporting evidentiary record was retrieved for this assessment."
            ),
        )
    )

    if uncertainty_lower is not None and uncertainty_upper is not None:
        claims.append(
            new_claim(
                claim_type=ClaimType.UNCERTAINTY_NOTE,
                claim_text=uncertainty_note_text(lower=uncertainty_lower, upper=uncertainty_upper),
                support_level=EvidenceReliability.UNKNOWN,
                supporting_ids=[],
                contradicting_ids=[],
                has_sufficient_support=False,
                insufficient_support_reason=(
                    "Uncertainty note is derived directly from explanation output; it is not "
                    "itself an evidence-grounded claim."
                ),
            )
        )

    if not has_sufficient_support:
        claims.append(
            new_claim(
                claim_type=ClaimType.INSUFFICIENT_EVIDENCE,
                claim_text=insufficient_evidence_text(),
                support_level=EvidenceReliability.UNKNOWN,
                supporting_ids=[],
                contradicting_ids=[],
                has_sufficient_support=False,
                insufficient_support_reason=(
                    "No supporting evidentiary record was retrieved for this assessment."
                ),
            )
        )


def compose_human_review_packet(
    *,
    packet_id: UUID,
    schema_version: str,
    explanation: ExplanationPacket,
    evidence_bundle: EvidenceBundle,
    assessment: Assessment | None,
    human_review: HumanReview | None,
    created_at: datetime,
    provenance: Provenance,
) -> HumanReviewPacket:
    """Composes the ``HumanReviewPacket`` view over already-loaded
    ``ExplanationPacket``/``EvidenceBundle``/``Assessment``/``HumanReview``
    -- never writes any of them, never calls ``submit_review()``, never
    constructs a ``HumanReview``. ``human_review``, if supplied, populates
    only the ``human_decision`` fields; it is read-only input.
    """
    supporting_evidence_count = sum(
        1 for item in evidence_bundle.items if item.classification == EvidentiaryStance.SUPPORTING
    )
    contradicting_evidence_count = sum(
        1
        for item in evidence_bundle.items
        if item.classification == EvidentiaryStance.CONTRADICTING
    )

    if explanation.explanation_kind == ExplanationKind.LOGISTIC_REGRESSION:
        raw_probability = explanation.raw_probability
        calibrated_probability = explanation.calibrated_probability
        risk_score = None
        risk_tier = None
        model_version = explanation.model_version
        ruleset_version = None
    else:
        raw_probability = None
        calibrated_probability = None
        assert assessment is not None
        risk_score = assessment.risk_score
        risk_tier = assessment.risk_tier
        model_version = None
        ruleset_version = explanation.ruleset_version

    decision = None
    reviewer_id = None
    rationale = None
    decided_at = None
    if human_review is not None:
        decision = human_review.decision
        reviewer_id = human_review.reviewer_id
        rationale = human_review.rationale
        decided_at = human_review.reviewed_at

    # Ownership/provenance correction (production defect found during the
    # 2026-08-05 final pre-commit re-audit, security-governance-reviewer,
    # independently confirmed by test-auditor): the packet's own denormalized
    # dataset_snapshot_id/scenario_id must come from EvidenceBundle -- the
    # always-populated, non-nullable authoritative evidence-grounding
    # context every citation is actually drawn from (mirrors
    # app.services.claims's own AnalysisClaim.dataset_snapshot_id/scenario_id
    # sourcing) -- never from ExplanationPacket, whose equivalent fields are
    # nullable and are correctly None for the DETERMINISTIC_RULES family
    # (backend/app/schemas/explanation.py). Sourcing from ExplanationPacket
    # silently defeated HumanReviewPacketRepository's citation cross-scenario/
    # cross-snapshot ownership check (which no-ops whenever
    # packet.dataset_snapshot_id/scenario_id is None) for every
    # DETERMINISTIC_RULES packet -- the only family this codebase currently
    # wires end-to-end. ExplanationPacket's own dataset_snapshot_id/
    # scenario_id, when populated (LOGISTIC_REGRESSION only), are still
    # checked for consistency against EvidenceBundle below -- never silently
    # reconciled or overwritten on disagreement.
    if (
        explanation.dataset_snapshot_id is not None
        and explanation.dataset_snapshot_id != evidence_bundle.dataset_snapshot_id
    ) or (
        explanation.scenario_id is not None
        and explanation.scenario_id != evidence_bundle.scenario_id
    ):
        raise ValueError(
            f"ExplanationPacket {explanation.explanation_id}'s dataset_snapshot_id/"
            f"scenario_id ({explanation.dataset_snapshot_id}/{explanation.scenario_id}) "
            f"disagrees with EvidenceBundle {evidence_bundle.bundle_id}'s own "
            f"dataset_snapshot_id/scenario_id ({evidence_bundle.dataset_snapshot_id}/"
            f"{evidence_bundle.scenario_id}) -- EvidenceBundle is the authoritative "
            "evidence-grounding ownership source and is never overridden by "
            "ExplanationPacket."
        )

    return HumanReviewPacket(
        packet_id=packet_id,
        schema_version=schema_version,
        dataset_snapshot_id=evidence_bundle.dataset_snapshot_id,
        scenario_id=evidence_bundle.scenario_id,
        assessment_id=explanation.assessment_id,
        explanation_id=explanation.explanation_id,
        evidence_bundle_id=evidence_bundle.bundle_id,
        explanation_kind=explanation.explanation_kind,
        raw_probability=raw_probability,
        calibrated_probability=calibrated_probability,
        risk_score=risk_score,
        risk_tier=risk_tier,
        threshold=explanation.threshold,
        should_abstain=explanation.should_abstain,
        abstention_reason_codes=explanation.abstention_reason_codes,
        uncertainty_lower=explanation.uncertainty_lower,
        uncertainty_upper=explanation.uncertainty_upper,
        supporting_evidence_count=supporting_evidence_count,
        contradicting_evidence_count=contradicting_evidence_count,
        missing_evidence_indicators=evidence_bundle.missing_evidence_indicators,
        baseline_vs_trained_comparison=None,
        model_version=model_version,
        ruleset_version=ruleset_version,
        provenance=provenance,
        decision=decision,
        reviewer_id=reviewer_id,
        rationale=rationale,
        decided_at=decided_at,
        created_at=created_at,
        disclosure=HUMAN_REVIEW_PACKET_DISCLOSURE_TEXT,
        checksum=_PLACEHOLDER_CHECKSUM,
    )
