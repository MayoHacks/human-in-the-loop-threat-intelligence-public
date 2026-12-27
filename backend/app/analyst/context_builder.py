"""Deterministic context builder (Phase 6 Task 6B, ADR-0014 D10).

Pure function over an already-fetched ``(HumanReviewPacket, list[AnalysisClaim],
list[EvidenceCitation], list[ClaimEvidenceLink])`` tuple -- the exact shape
``HumanReviewPacketRepository.get`` returns (``app.repositories
.retrieval_interfaces``). No repository/service import anywhere in this
module; the caller (Task 6E's ``AnalystAgent``) fetches the tuple and passes
it in directly.

Assembles ``AnalystGenerationRequest`` (the "context DTO" ADR-0014 D10/D2
describe -- there is no separate persisted context schema to invent) in the
fixed priority order D10 mandates:

1. core assessment/inference context (risk score/tier or probability,
   ``explanation_kind``) -- ``HumanReviewPacket``.
2. abstention/uncertainty fields -- ``HumanReviewPacket``.
3. packet identity/provenance.
4. bounded claims, selected by ``support_level`` descending (an explicit
   ``EvidenceReliability`` rank this module defines, never enum declaration
   order), then citation count descending (``len(supporting_citation_ids) +
   len(contradicting_citation_ids)``), then ``claim_id`` ascending as the
   final deterministic tie-break -- truncated to ``max_claims``.
5. the truncated claims' linked citations, resolved against the passed-in
   ``citations`` list, deduplicated in first-seen order (supporting ids then
   contradicting ids, per truncated claim, in the already-deterministic
   claim order above) -- truncated to ``max_segments`` (this module's
   documented interpretation of ``max_segments`` for context-assembly
   purposes: it bounds the size of the closed ``available_citation_ids`` set
   the provider may draw from; Task 6B's deterministic provider re-applies
   the identical ceiling defensively when constructing its own segments).
6. if truncation occurred (claims beyond ``max_claims`` and/or citations
   beyond ``max_segments``), a fixed-template disclosed limitation note
   stating exactly how many of each were omitted -- numeric substitution
   only, mirroring ``app.claims.templates``.
7. the human-authority disclosure (``app.schemas.analyst
   .ANALYST_DISCLOSURE_TEXT``).

**Budget enforcement (ADR-0014 D10).** The *minimum required* context
(points 1-3 and 7 above -- small, fixed, always assembled first, before any
claim is added) is measured with a deterministic token estimate
(``ceil(len(text) / 4)``, a fixed, documented heuristic -- never an actual
tokenizer, since none is a dependency of this project). If that estimate
exceeds ``context_budget.max_output_tokens``, this module raises
``ContextBudgetExceededError`` immediately -- no provider call is ever made,
and no partial ``AnalystGenerationRequest`` is ever returned. Truncating
claims/citations beyond their own bounds is never itself a budget-exceeded
failure -- only the minimum-required-context overflow condition above is.

``input_context_hash`` is a SHA-256 hex digest over a canonical (sorted-key,
compact-separator) JSON serialization of exactly the bounded, truncated
context actually assembled, mirroring ``app.adapters.postgres
.retrieval_mappers.recompute_human_review_packet_checksum``'s canonicalization
approach. ``compute_minimum_required_context_hash`` exposes the identical
hash basis for exactly the minimum-required-context (points 1-3 and 7),
computed and computable independently of whether the full budget check
passes -- this is what a later orchestration layer (Task 6E) uses to
populate a failed ``GenerationAttempt.input_context_hash`` for the
``CONTEXT_BUDGET_EXCEEDED`` failure path (ADR-0014 D10's explicit note).

Never reads ``RetrievalGroundTruthLabel``; never imports
``app.schemas.retrieval_evaluation``, ``app.repositories``, or
``app.services``.
"""

import hashlib
import json
from typing import Any
from uuid import UUID

from app.analyst.errors import ContextBudgetExceededError
from app.analyst.prompts import resolve_prompt_template
from app.schemas.analyst import (
    ANALYST_DISCLOSURE_TEXT,
    AnalystContextBudget,
    AnalystGenerationRequest,
)
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.schemas.enums import EvidenceReliability, ExplanationKind

CONTEXT_BUILDER_VERSION = "context-builder-v1"

# Explicit "support_level descending" rank -- StrEnum members are not
# literally ordered by severity via `<`, so this module defines its own
# mapping rather than relying on declaration order or alphabetic default.
_SUPPORT_LEVEL_RANK: dict[EvidenceReliability, int] = {
    EvidenceReliability.HIGH: 3,
    EvidenceReliability.MEDIUM: 2,
    EvidenceReliability.LOW: 1,
    EvidenceReliability.UNKNOWN: 0,
}

# Fixed, documented token-estimate heuristic -- approximately 4 characters
# per token, a common rough estimate. Never an actual tokenizer (no such
# dependency exists in this project); used only to give the budget-exceeded
# rule a precise, deterministic, testable trigger condition.
_CHARS_PER_TOKEN_ESTIMATE = 4


def _estimate_tokens(text: str) -> int:
    return max(1, (len(text) + _CHARS_PER_TOKEN_ESTIMATE - 1) // _CHARS_PER_TOKEN_ESTIMATE)


def _citation_count(claim: AnalysisClaim) -> int:
    return len(claim.supporting_citation_ids) + len(claim.contradicting_citation_ids)


def _claim_sort_key(claim: AnalysisClaim) -> tuple[int, int, UUID]:
    """Descending support_level, then descending citation count, then
    ascending claim_id -- never database row order, never random."""
    return (-_SUPPORT_LEVEL_RANK[claim.support_level], -_citation_count(claim), claim.claim_id)


def _format_probability(value: float | None) -> str:
    return f"{value:.4f}" if value is not None else "none"


def _format_core_assessment(packet: HumanReviewPacket) -> str:
    if packet.explanation_kind == ExplanationKind.LOGISTIC_REGRESSION:
        return (
            f"explanation_kind={packet.explanation_kind.value}; "
            f"raw_probability={_format_probability(packet.raw_probability)}; "
            f"calibrated_probability={_format_probability(packet.calibrated_probability)}; "
            f"threshold={_format_probability(packet.threshold)}."
        )
    risk_tier_text = packet.risk_tier.value if packet.risk_tier is not None else "none"
    return (
        f"explanation_kind={packet.explanation_kind.value}; "
        f"risk_score={_format_probability(packet.risk_score)}; "
        f"risk_tier={risk_tier_text}."
    )


def _format_abstention_uncertainty(packet: HumanReviewPacket) -> str:
    reason_codes_text = (
        ", ".join(packet.abstention_reason_codes) if packet.abstention_reason_codes else "none"
    )
    return (
        f"should_abstain={packet.should_abstain}; "
        f"abstention_reason_codes=[{reason_codes_text}]; "
        f"uncertainty_lower={_format_probability(packet.uncertainty_lower)}; "
        f"uncertainty_upper={_format_probability(packet.uncertainty_upper)}."
    )


def _format_packet_identity(packet: HumanReviewPacket) -> str:
    dataset_snapshot_text = (
        str(packet.dataset_snapshot_id) if packet.dataset_snapshot_id is not None else "none"
    )
    scenario_text = str(packet.scenario_id) if packet.scenario_id is not None else "none"
    return (
        f"human_review_packet_id={packet.packet_id}; "
        f"dataset_snapshot_id={dataset_snapshot_text}; "
        f"scenario_id={scenario_text}; "
        f"explanation_id={packet.explanation_id}; "
        f"evidence_bundle_id={packet.evidence_bundle_id}."
    )


def _format_claim(claim: AnalysisClaim) -> str:
    return (
        f'- claim_id={claim.claim_id}; claim_type={claim.claim_type.value}; '
        f'support_level={claim.support_level.value}; text="{claim.claim_text}"'
    )


def _format_citation(citation: EvidenceCitation) -> str:
    return (
        f'- citation_id={citation.citation_id}; classification={citation.classification.value}; '
        f'excerpt="{citation.quoted_excerpt}"'
    )


def _format_limitation_note(
    *,
    omitted_claims_count: int,
    omitted_citations_count: int,
    max_claims: int,
    max_segments: int,
) -> str:
    if omitted_claims_count == 0 and omitted_citations_count == 0:
        return "No claims or citations were omitted from this context."
    return (
        f"{omitted_claims_count} claim(s) and {omitted_citations_count} citation(s) were "
        f"omitted from this context due to configured budget limits "
        f"(max_claims={max_claims}, max_segments={max_segments})."
    )


def _assemble_minimum_required_context(packet: HumanReviewPacket) -> dict[str, str]:
    """Points 1-3 and 7 of ADR-0014 D10's priority order -- small, fixed,
    always assembled first, independent of ``max_claims``/``max_segments``."""
    return {
        "core_assessment": _format_core_assessment(packet),
        "abstention_uncertainty": _format_abstention_uncertainty(packet),
        "packet_identity": _format_packet_identity(packet),
        "disclosure": ANALYST_DISCLOSURE_TEXT,
    }


def _canonical_hash(payload: dict[str, Any]) -> str:
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def compute_minimum_required_context_hash(
    packet: HumanReviewPacket, context_budget: AnalystContextBudget
) -> str:
    """The exact hash basis ADR-0014 D10 requires for a
    ``CONTEXT_BUDGET_EXCEEDED`` failed ``GenerationAttempt.input_context_hash``
    -- computed over exactly the minimum required context (points 1-3 and 7),
    always computable regardless of whether the full budget check ultimately
    passes or fails."""
    minimum = _assemble_minimum_required_context(packet)
    payload: dict[str, Any] = {
        **minimum,
        "context_builder_version": CONTEXT_BUILDER_VERSION,
        "budget_version": context_budget.budget_version,
    }
    return _canonical_hash(payload)


def build_analyst_generation_request(
    packet: HumanReviewPacket,
    claims: list[AnalysisClaim],
    citations: list[EvidenceCitation],
    links: list[ClaimEvidenceLink],
    *,
    prompt_id: str,
    prompt_version: str,
    context_budget: AnalystContextBudget,
) -> AnalystGenerationRequest:
    """Deterministically assembles an ``AnalystGenerationRequest`` from an
    already-fetched ``HumanReviewPacketRepository.get``-shaped tuple, per
    ADR-0014 D10's fixed priority order. See module docstring for the full
    contract, including the budget-exceeded rule and ``max_segments``
    interpretation.

    ``links`` (``ClaimEvidenceLink``) is accepted for parity with
    ``HumanReviewPacketRepository.get``'s return shape but is not consulted:
    citation linkage for context-assembly purposes is resolved directly from
    each truncated claim's own ``supporting_citation_ids``/
    ``contradicting_citation_ids`` against the passed-in ``citations`` list,
    which already carries the same information ``ClaimEvidenceLink`` would
    otherwise redundantly encode.

    Raises ``ContextBudgetExceededError`` if the minimum required context
    cannot fit within ``context_budget.max_output_tokens``. Never partially
    returns.
    """
    minimum_required = _assemble_minimum_required_context(packet)
    minimum_required_text = "\n".join(minimum_required.values())
    if _estimate_tokens(minimum_required_text) > context_budget.max_output_tokens:
        raise ContextBudgetExceededError(
            "minimum required analyst context "
            f"({_estimate_tokens(minimum_required_text)} estimated tokens) exceeds "
            f"the configured max_output_tokens={context_budget.max_output_tokens}."
        )

    sorted_claims = sorted(claims, key=_claim_sort_key)
    truncated_claims = sorted_claims[: context_budget.max_claims]
    omitted_claims_count = len(sorted_claims) - len(truncated_claims)

    citations_by_id = {citation.citation_id: citation for citation in citations}
    ordered_citation_ids: list[UUID] = []
    seen_citation_ids: set[UUID] = set()
    for claim in truncated_claims:
        for citation_id in (*claim.supporting_citation_ids, *claim.contradicting_citation_ids):
            if citation_id not in seen_citation_ids and citation_id in citations_by_id:
                seen_citation_ids.add(citation_id)
                ordered_citation_ids.append(citation_id)

    truncated_citation_ids = tuple(ordered_citation_ids[: context_budget.max_segments])
    omitted_citations_count = len(ordered_citation_ids) - len(truncated_citation_ids)

    claims_section_text = (
        "\n".join(_format_claim(claim) for claim in truncated_claims)
        if truncated_claims
        else "No claims were included in this context."
    )
    citations_section_text = (
        "\n".join(_format_citation(citations_by_id[cid]) for cid in truncated_citation_ids)
        if truncated_citation_ids
        else "No citations were included in this context."
    )
    limitation_note_text = _format_limitation_note(
        omitted_claims_count=omitted_claims_count,
        omitted_citations_count=omitted_citations_count,
        max_claims=context_budget.max_claims,
        max_segments=context_budget.max_segments,
    )

    substitutions: dict[str, str] = {
        **minimum_required,
        "claims_section": claims_section_text,
        "citations_section": citations_section_text,
        "limitation_note": limitation_note_text,
    }

    template = resolve_prompt_template(prompt_id, prompt_version)
    rendered_prompt = template.template_text.format(**substitutions)

    context_hash_payload: dict[str, Any] = {
        **substitutions,
        "context_builder_version": CONTEXT_BUILDER_VERSION,
        "budget_version": context_budget.budget_version,
        "truncated_claim_ids": sorted(str(claim.claim_id) for claim in truncated_claims),
        "truncated_citation_ids": sorted(str(cid) for cid in truncated_citation_ids),
    }
    input_context_hash = _canonical_hash(context_hash_payload)

    return AnalystGenerationRequest(
        human_review_packet_id=packet.packet_id,
        rendered_prompt=rendered_prompt,
        available_citation_ids=truncated_citation_ids,
        prompt_id=prompt_id,
        prompt_version=prompt_version,
        context_builder_version=CONTEXT_BUILDER_VERSION,
        input_context_hash=input_context_hash,
        context_budget=context_budget,
    )
