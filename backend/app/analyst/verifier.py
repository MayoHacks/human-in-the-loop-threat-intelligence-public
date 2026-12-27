"""``GroundingVerifier`` -- the deterministic verification layer (Phase 6
Task 6C, ADR-0014 D8; resolves test-auditor finding F-2 and
security-governance-reviewer finding SEC-2).

``verify()`` is a **pure function**: no I/O, no model call, no randomness,
no wall-clock read, no mutation of any input it receives. It implements all
nineteen ``VerificationCheckId`` members (``app.schemas.analyst``) and
assembles their results into a ``VerificationResult``.

**Dependency-boundary amendment (recorded 2026-08-10, approved, applied to the companion plan's Task 6C section before this
module was written):** in addition to ``app.schemas.analyst``,
``app.schemas.claims``, ``app.schemas.metadata_visibility``, and
``app.schemas.content_safety``, this module also reads (never writes,
fetches, or mutates) ``app.schemas.retrieval`` for exactly ``EvidenceBundle``
-- needed as an authoritative input for ``CITATION_MEMBERSHIP``,
``EVIDENCE_BUNDLE_OWNERSHIP``, and ``SNAPSHOT_SCENARIO_CONSISTENCY``'s
evidence-bundle-side comparison, since ``EvidenceCitation`` itself carries no
``evidence_bundle_id``/``dataset_snapshot_id``/``scenario_id`` field of its
own. ``verify()`` takes the packet's own already-resolved ``EvidenceBundle``
directly as a parameter -- it is never fetched, constructed, or mutated by
this module.

**Judgment calls made in this module, beyond what ADR-0014/the plan state
verbatim (flagged here for review):**

1. ``resolved_explanation_id`` (``EVIDENCE_BUNDLE_OWNERSHIP``): the plan
   text authorizing the ``EvidenceBundle`` amendment resolves the
   ``evidence_bundle_id`` half of this check but is explicit that it does
   *not* extend to ``app.schemas.explanation``. This module accepts a single
   bare ``resolved_explanation_id: UUID`` scalar parameter (never a full
   schema object, never a per-citation resolution map) representing
   whatever id the caller already resolved for this packet's sibling
   explanation record, and compares it to
   ``human_review_packet.explanation_id``.
2. ``SNAPSHOT_SCENARIO_CONSISTENCY``'s "referenced claim" scope: this
   module checks **every** claim in the ``claims`` tuple the caller passes
   in, not only claims resolved through a segment's citations. Rationale:
   ``claims`` is already the packet-scoped tuple returned by
   ``HumanReviewPacketRepository.get``-shaped fetches (exactly mirroring
   ``app.analyst.context_builder``'s identical assumption about its own
   ``claims`` parameter) -- every claim in it already belongs to this
   packet, so checking all of them is both simpler and strictly at least as
   strong as checking only the subset resolvable through citations.
3. ``CLAIM_CITATION_LINKAGE``'s "referenced claim" resolution: a claim is
   "referenced" by resolving each cited citation id against ``claims``'
   own ``supporting_citation_ids``/``contradicting_citation_ids`` fields
   (data already present on ``AnalysisClaim`` itself) -- **not** by first
   filtering ``claim_evidence_links`` by cited citation id, which would make
   "has >=1 entry in claim_evidence_links" trivially true by construction
   (a claim could only ever be "discovered" via a link that already proves
   the very fact being checked). This resolution makes the check
   genuinely non-tautological and its negative fixture genuinely
   constructible: a claim whose own citation-id fields name a cited
   citation, but for which no corresponding ``ClaimEvidenceLink`` row
   exists, is a real orphaned-linkage defect this check can catch.
4. ``VerificationResult.checksum``: Task 6A's schema docstring states
   checksum computation for every other Phase 6 aggregate root lives in "a
   later persistence-layer mapper module" -- but no such module exists for
   ``VerificationResult`` in this task's scope, and ``verify()`` is the
   *sole* producer of every field ``VerificationResult`` carries (unlike
   ``AnalystOutput``, whose checksum depends on provider-result data only
   Task 6E's hydration step has). Deferring checksum computation to a
   caller-supplied parameter would be circular (the checksum would need to
   cover fields ``verify()`` itself computes, e.g. ``checks``/
   ``overall_status``, that do not exist before ``verify()`` runs). This
   module therefore computes ``checksum`` itself, as a deterministic SHA-256
   canonical-JSON hash over its own already-known output fields --
   mirroring ``app.analyst.context_builder``'s identical
   ``_canonical_hash`` approach -- keeping ``verify()`` fully self-contained
   and reproducible without adding a parameter to the recommended
   signature.

Every ``VerificationCheckResult.detail`` string is built from a fixed
template with only bounded/enum/numeric/id substitution -- never a raw
exception message -- mirroring ``app.claims.templates``'s discipline.

Each of the nineteen checks is computed independently; no check's outcome
gates whether a later check runs (no short-circuiting).
"""

import hashlib
import json
from datetime import datetime
from uuid import UUID

from app.analyst.entity_vocabulary import (
    ENTITY_VOCABULARY_LIMITATION_TEXT,
    build_trusted_entity_vocabulary,
    candidate_matches_vocabulary,
    extract_candidate_entities,
    normalize_candidate,
)
from app.analyst.prompts import is_registered_prompt_version
from app.analyst.schema_registry import is_analyst_output_schema_version_supported
from app.schemas.analyst import (
    ANALYST_DISCLOSURE_TEXT,
    AnalystContextBudget,
    AnalystOutput,
    AnalystSegmentKind,
    VerificationCheckId,
    VerificationCheckResult,
    VerificationResult,
    VerificationStatus,
)
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.schemas.content_safety import reject_operational_language
from app.schemas.metadata_visibility import EVALUATION_ONLY_FIELD_NAMES
from app.schemas.provenance import Provenance
from app.schemas.retrieval import EvidenceBundle

GROUNDING_VERIFIER_VERSION = "grounding-verifier-v1"

# Duplicates ADR-0014 D10/app.analyst.context_builder's exact token-estimate
# heuristic (approximately 4 characters per token). Deliberately duplicated,
# not imported, per this task's own instructions -- verifier.py must not
# import context_builder.py.
_CHARS_PER_TOKEN_ESTIMATE = 4

# Duplicates ADR-0014 D10/app.analyst.context_builder's exact
# "support_level descending" rank mapping, keyed by the enum's plain string
# value rather than importing app.schemas.enums.EvidenceReliability, so this
# module's import surface stays confined to its approved dependency list.
_SUPPORT_LEVEL_RANK: dict[str, int] = {"high": 3, "medium": 2, "low": 1, "unknown": 0}

# Duplicates app.config._VALID_ANALYST_PROVIDERS's value. verifier.py may not
# import app.config (outside its approved dependency list), so this small,
# stable allowlist is intentionally re-declared here rather than imported.
_ALLOWED_PROVIDER_IDS: frozenset[str] = frozenset({"deterministic", "anthropic"})

# The fixed human-authority clause every AnalystOutput.disclosure is
# required to carry verbatim as a substring, taken from
# app.schemas.analyst.ANALYST_DISCLOSURE_TEXT.
_HUMAN_AUTHORITY_CLAUSE = (
    "The human reviewer retains final authority over every assessment, escalation, "
    "and response decision."
)

_SYNTHESIS_SEGMENT_KINDS = (
    AnalystSegmentKind.SUPPORTING_SYNTHESIS,
    AnalystSegmentKind.CONTRADICTING_SYNTHESIS,
)

_UNSUPPORTED_CLAIM_LIMITATION_TEXT = (
    "This check can only detect a SUPPORTING_SYNTHESIS/CONTRADICTING_SYNTHESIS segment "
    "with zero cited_citation_ids; it cannot prove that a cited segment's paraphrase is "
    "faithful to the meaning of its cited excerpt(s)."
)


def _estimate_tokens(text: str) -> int:
    return max(1, (len(text) + _CHARS_PER_TOKEN_ESTIMATE - 1) // _CHARS_PER_TOKEN_ESTIMATE)


def _citation_count(claim: AnalysisClaim) -> int:
    return len(claim.supporting_citation_ids) + len(claim.contradicting_citation_ids)


def _claim_sort_key(claim: AnalysisClaim) -> tuple[int, int, UUID]:
    """Descending support_level, then descending citation count, then
    ascending claim_id -- duplicated from
    ``app.analyst.context_builder._claim_sort_key`` by design (this task's
    instructions bar importing that module)."""
    return (
        -_SUPPORT_LEVEL_RANK[claim.support_level.value],
        -_citation_count(claim),
        claim.claim_id,
    )


def _all_cited_citation_ids(analyst_output: AnalystOutput) -> tuple[UUID, ...]:
    """Every cited citation id across every segment, in first-occurrence
    order, deduplicated."""
    seen: set[UUID] = set()
    ordered: list[UUID] = []
    for segment in analyst_output.segments:
        for citation_id in segment.cited_citation_ids:
            if citation_id not in seen:
                seen.add(citation_id)
                ordered.append(citation_id)
    return tuple(ordered)


# --- individual checks (fixed VerificationCheckId declaration order) ---


def _check_schema_version_supported(analyst_output: AnalystOutput) -> VerificationCheckResult:
    passed = is_analyst_output_schema_version_supported(analyst_output.schema_version)
    detail = (
        f"analyst_output.schema_version={analyst_output.schema_version!r} is a member of the "
        "registered supported AnalystOutput schema-version set."
        if passed
        else (
            f"analyst_output.schema_version={analyst_output.schema_version!r} is NOT a member "
            "of the registered supported AnalystOutput schema-version set."
        )
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.SCHEMA_VERSION_SUPPORTED,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_citation_existence(
    analyst_output: AnalystOutput, citations: tuple[EvidenceCitation, ...]
) -> VerificationCheckResult:
    known_citation_ids = {citation.citation_id for citation in citations}
    missing = tuple(
        cid for cid in _all_cited_citation_ids(analyst_output) if cid not in known_citation_ids
    )
    passed = not missing
    detail = (
        "Every cited_citation_ids entry resolves to a citation in the packet's citation set."
        if passed
        else (
            f"{len(missing)} cited_citation_ids entry(ies) do not resolve to any citation in "
            f"the packet's citation set: {', '.join(str(cid) for cid in missing)}."
        )
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.CITATION_EXISTENCE,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_citation_membership(
    analyst_output: AnalystOutput,
    citations: tuple[EvidenceCitation, ...],
    evidence_bundle: EvidenceBundle,
) -> VerificationCheckResult:
    citations_by_id = {citation.citation_id: citation for citation in citations}
    bundle_chunk_ids = {item.evidence_chunk_id for item in evidence_bundle.items}
    non_member_ids: list[UUID] = []
    for citation_id in _all_cited_citation_ids(analyst_output):
        citation = citations_by_id.get(citation_id)
        # A citation absent from the packet's own citation set entirely is
        # CITATION_EXISTENCE's concern, not this check's -- skip it here so
        # each check remains independently meaningful.
        if citation is None:
            continue
        if citation.chunk_id not in bundle_chunk_ids:
            non_member_ids.append(citation_id)
    passed = not non_member_ids
    detail = (
        "Every cited citation's chunk_id is a member of the packet's evidence_bundle.items."
        if passed
        else (
            f"{len(non_member_ids)} cited citation(s) resolve to a chunk_id absent from the "
            f"packet's evidence_bundle.items: {', '.join(str(cid) for cid in non_member_ids)}."
        )
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.CITATION_MEMBERSHIP,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_evidence_bundle_ownership(
    human_review_packet: HumanReviewPacket,
    evidence_bundle: EvidenceBundle,
    resolved_explanation_id: UUID,
) -> VerificationCheckResult:
    bundle_id_matches = evidence_bundle.bundle_id == human_review_packet.evidence_bundle_id
    explanation_id_matches = resolved_explanation_id == human_review_packet.explanation_id
    passed = bundle_id_matches and explanation_id_matches
    problems: list[str] = []
    if not bundle_id_matches:
        problems.append(
            "evidence_bundle.bundle_id does not match human_review_packet.evidence_bundle_id"
        )
    if not explanation_id_matches:
        problems.append("resolved_explanation_id does not match human_review_packet.explanation_id")
    detail = (
        "evidence_bundle.bundle_id and resolved_explanation_id both match the packet's own "
        "evidence_bundle_id/explanation_id."
        if passed
        else "; ".join(problems) + "."
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.EVIDENCE_BUNDLE_OWNERSHIP,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_snapshot_scenario_consistency(
    human_review_packet: HumanReviewPacket,
    claims: tuple[AnalysisClaim, ...],
    evidence_bundle: EvidenceBundle,
) -> VerificationCheckResult:
    packet_snapshot = human_review_packet.dataset_snapshot_id
    packet_scenario = human_review_packet.scenario_id

    mismatched_claim_ids: list[UUID] = []
    for claim in claims:
        snapshot_mismatch = (
            packet_snapshot is not None and claim.dataset_snapshot_id != packet_snapshot
        )
        scenario_mismatch = packet_scenario is not None and claim.scenario_id != packet_scenario
        claim_mismatch = snapshot_mismatch or scenario_mismatch
        if claim_mismatch:
            mismatched_claim_ids.append(claim.claim_id)

    bundle_mismatch = (
        packet_snapshot is not None and evidence_bundle.dataset_snapshot_id != packet_snapshot
    ) or (packet_scenario is not None and evidence_bundle.scenario_id != packet_scenario)

    passed = not mismatched_claim_ids and not bundle_mismatch
    if passed:
        detail = (
            "Every claim's dataset_snapshot_id/scenario_id and evidence_bundle's own "
            "dataset_snapshot_id/scenario_id agree with the packet's own (or the packet "
            "carries no snapshot/scenario concept)."
        )
    else:
        parts: list[str] = []
        if mismatched_claim_ids:
            parts.append(
                f"{len(mismatched_claim_ids)} claim(s) disagree with the packet's "
                f"dataset_snapshot_id/scenario_id: "
                f"{', '.join(str(cid) for cid in mismatched_claim_ids)}"
            )
        if bundle_mismatch:
            parts.append(
                "evidence_bundle's dataset_snapshot_id/scenario_id disagree with the packet's"
            )
        detail = "; ".join(parts) + "."
    return VerificationCheckResult(
        check_id=VerificationCheckId.SNAPSHOT_SCENARIO_CONSISTENCY,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_claim_citation_linkage(
    analyst_output: AnalystOutput,
    claims: tuple[AnalysisClaim, ...],
    claim_evidence_links: tuple[ClaimEvidenceLink, ...],
) -> VerificationCheckResult:
    cited_citation_ids = set(_all_cited_citation_ids(analyst_output))
    referenced_claim_ids: set[UUID] = set()
    for claim in claims:
        claim_citation_ids = set(claim.supporting_citation_ids) | set(
            claim.contradicting_citation_ids
        )
        if claim_citation_ids & cited_citation_ids:
            referenced_claim_ids.add(claim.claim_id)

    linked_claim_ids = {link.claim_id for link in claim_evidence_links}
    unlinked = sorted((referenced_claim_ids - linked_claim_ids), key=str)
    passed = not unlinked
    detail = (
        "Every claim referenced by a cited citation has >=1 corresponding ClaimEvidenceLink entry."
        if passed
        else (
            f"{len(unlinked)} referenced claim(s) have zero ClaimEvidenceLink entries: "
            f"{', '.join(str(cid) for cid in unlinked)}."
        )
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.CLAIM_CITATION_LINKAGE,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_unsupported_claim_detection(analyst_output: AnalystOutput) -> VerificationCheckResult:
    uncited_segment_ids = tuple(
        segment.segment_id
        for segment in analyst_output.segments
        if segment.segment_kind in _SYNTHESIS_SEGMENT_KINDS and not segment.cited_citation_ids
    )
    passed = not uncited_segment_ids
    outcome_text = (
        "Every SUPPORTING_SYNTHESIS/CONTRADICTING_SYNTHESIS segment cites at least one citation."
        if passed
        else (
            f"{len(uncited_segment_ids)} SUPPORTING_SYNTHESIS/CONTRADICTING_SYNTHESIS segment(s) "
            "cite zero citations."
        )
    )
    detail = f"{outcome_text} {_UNSUPPORTED_CLAIM_LIMITATION_TEXT}"
    return VerificationCheckResult(
        check_id=VerificationCheckId.UNSUPPORTED_CLAIM_DETECTION,
        passed=passed,
        is_deterministically_checkable=False,
        detail=detail,
    )


def _check_required_citation_presence(
    analyst_output: AnalystOutput, claims: tuple[AnalysisClaim, ...]
) -> VerificationCheckResult:
    if not claims:
        return VerificationCheckResult(
            check_id=VerificationCheckId.REQUIRED_CITATION_PRESENCE,
            passed=True,
            is_deterministically_checkable=True,
            detail="No claims are present on the packet under verification; there is no "
            "highest-support claim to require a citation for.",
        )
    top_claim = sorted(claims, key=_claim_sort_key)[0]
    top_claim_citation_ids = set(top_claim.supporting_citation_ids) | set(
        top_claim.contradicting_citation_ids
    )
    cited_ids = set(_all_cited_citation_ids(analyst_output))
    passed = bool(top_claim_citation_ids & cited_ids)
    detail = (
        f"The packet's highest-support claim ({top_claim.claim_id}) is cited by at least one "
        "segment."
        if passed
        else (
            f"The packet's highest-support claim ({top_claim.claim_id}) is never cited by any "
            "segment."
        )
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.REQUIRED_CITATION_PRESENCE,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_uncertainty_preservation(
    analyst_output: AnalystOutput, human_review_packet: HumanReviewPacket
) -> VerificationCheckResult:
    passed = (
        analyst_output.uncertainty_lower == human_review_packet.uncertainty_lower
        and analyst_output.uncertainty_upper == human_review_packet.uncertainty_upper
    )
    detail = (
        "analyst_output.uncertainty_lower/upper exactly equal the packet's own."
        if passed
        else "analyst_output.uncertainty_lower/upper do not exactly equal the packet's own."
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.UNCERTAINTY_PRESERVATION,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_abstention_preservation(
    analyst_output: AnalystOutput, human_review_packet: HumanReviewPacket
) -> VerificationCheckResult:
    passed = (
        analyst_output.should_abstain == human_review_packet.should_abstain
        and analyst_output.abstention_reason_codes == human_review_packet.abstention_reason_codes
    )
    detail = (
        "analyst_output.should_abstain/abstention_reason_codes exactly equal the packet's own."
        if passed
        else (
            "analyst_output.should_abstain/abstention_reason_codes do not exactly equal the "
            "packet's own."
        )
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.ABSTENTION_PRESERVATION,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_prohibited_field_check(analyst_output: AnalystOutput) -> VerificationCheckResult:
    serialized = analyst_output.model_dump_json()
    leaked = sorted(name for name in EVALUATION_ONLY_FIELD_NAMES if name in serialized)
    passed = not leaked
    detail = (
        "No EVALUATION_ONLY_FIELD_NAMES entry appears as a text-level substring anywhere in "
        "the serialized analyst_output."
        if passed
        else (
            f"{len(leaked)} EVALUATION_ONLY_FIELD_NAMES entry(ies) appear as a text-level "
            f"substring in the serialized analyst_output: {', '.join(leaked)}."
        )
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.PROHIBITED_FIELD_CHECK,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_prohibited_language_check(analyst_output: AnalystOutput) -> VerificationCheckResult:
    failing_segment_ids: list[UUID] = []
    for segment in analyst_output.segments:
        try:
            reject_operational_language(segment.text)
        except ValueError:
            failing_segment_ids.append(segment.segment_id)
    passed = not failing_segment_ids
    detail = (
        "Every segment's text passes content_safety.reject_operational_language."
        if passed
        else (
            f"{len(failing_segment_ids)} segment(s) fail content_safety"
            f".reject_operational_language: {', '.join(str(sid) for sid in failing_segment_ids)}."
        )
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.PROHIBITED_LANGUAGE_CHECK,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_entity_vocabulary_consistency(
    analyst_output: AnalystOutput,
    claims: tuple[AnalysisClaim, ...],
    citations: tuple[EvidenceCitation, ...],
) -> VerificationCheckResult:
    vocabulary_blob = build_trusted_entity_vocabulary(claims, citations)
    seen_normalized: set[str] = set()
    unique_candidates: list[str] = []
    for segment in analyst_output.segments:
        for candidate in extract_candidate_entities(segment.text):
            key = normalize_candidate(candidate)
            if key not in seen_normalized:
                seen_normalized.add(key)
                unique_candidates.append(candidate)

    unmatched = tuple(
        candidate
        for candidate in unique_candidates
        if not candidate_matches_vocabulary(candidate, vocabulary_blob)
    )
    passed = not unmatched
    outcome_text = (
        "Every extracted candidate lexical entity reference matched the trusted vocabulary."
        if passed
        else (
            f"{len(unmatched)} candidate lexical entity reference(s) did not match the trusted "
            f"vocabulary: {', '.join(unmatched)}."
        )
    )
    detail = f"{outcome_text} {ENTITY_VOCABULARY_LIMITATION_TEXT}"
    return VerificationCheckResult(
        check_id=VerificationCheckId.ENTITY_VOCABULARY_CONSISTENCY,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_output_bounds(
    analyst_output: AnalystOutput, context_budget: AnalystContextBudget
) -> VerificationCheckResult:
    segment_count_ok = len(analyst_output.segments) <= context_budget.max_segments
    over_length_segment_ids = tuple(
        segment.segment_id
        for segment in analyst_output.segments
        if _estimate_tokens(segment.text) > context_budget.max_output_tokens
    )
    passed = segment_count_ok and not over_length_segment_ids
    problems: list[str] = []
    if not segment_count_ok:
        problems.append(
            f"segment count {len(analyst_output.segments)} exceeds "
            f"context_budget.max_segments={context_budget.max_segments}"
        )
    if over_length_segment_ids:
        problems.append(
            f"{len(over_length_segment_ids)} segment(s) exceed "
            f"context_budget.max_output_tokens={context_budget.max_output_tokens}: "
            f"{', '.join(str(sid) for sid in over_length_segment_ids)}"
        )
    detail = (
        "Segment count and every segment's estimated token length are within the configured "
        "AnalystContextBudget."
        if passed
        else "; ".join(problems) + "."
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.OUTPUT_BOUNDS,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_provenance_presence(analyst_output: AnalystOutput) -> VerificationCheckResult:
    # provenance/is_synthetic/created_at are all required, non-Optional
    # fields on AnalystOutput -- no genuine negative fixture is
    # constructible for this check (a successfully-constructed AnalystOutput
    # guarantees this by Pydantic required-field typing alone). This is a
    # documented, plan-authorized exception to the positive+negative test
    # rule, matching PROVENANCE_PRESENCE's own plan-section-F entry.
    passed = (
        analyst_output.provenance is not None
        and analyst_output.is_synthetic is True
        and analyst_output.created_at is not None
    )
    detail = (
        "provenance/is_synthetic/created_at are all populated on analyst_output (guaranteed by "
        "required-field typing for any successfully-constructed AnalystOutput)."
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.PROVENANCE_PRESENCE,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_model_provider_version_linkage(analyst_output: AnalystOutput) -> VerificationCheckResult:
    populated = bool(analyst_output.provider_id) and bool(analyst_output.provider_model_id)
    allowlisted = analyst_output.provider_id in _ALLOWED_PROVIDER_IDS
    passed = populated and allowlisted
    detail = (
        "provider_id/provider_model_id are populated and provider_id is a member of the "
        "registered provider allowlist."
        if passed
        else (
            f"provider_id={analyst_output.provider_id!r}/"
            f"provider_model_id={analyst_output.provider_model_id!r} failed either the "
            "populated-value check or the registered provider allowlist check."
        )
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.MODEL_PROVIDER_VERSION_LINKAGE,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_prompt_version_linkage(analyst_output: AnalystOutput) -> VerificationCheckResult:
    """Pure registry-membership check (no I/O) -- see
    ``app.analyst.prompts.is_registered_prompt_version``'s docstring for why
    this deliberately does not call ``resolve_prompt_template`` (which
    performs filesystem I/O to re-verify the on-disk artifact's checksum,
    a Task 6B load-time concern this verifier does not re-prove)."""
    passed = is_registered_prompt_version(analyst_output.prompt_id, analyst_output.prompt_version)
    prompt_id_repr = analyst_output.prompt_id
    prompt_version_repr = analyst_output.prompt_version
    detail = (
        f"prompt_id={prompt_id_repr!r}/prompt_version={prompt_version_repr!r} is a member of "
        "the registered prompt-template registry."
        if passed
        else (
            f"prompt_id={prompt_id_repr!r}/prompt_version={prompt_version_repr!r} is NOT a "
            "member of the registered prompt-template registry."
        )
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.PROMPT_VERSION_LINKAGE,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_synthetic_disclosure_presence(analyst_output: AnalystOutput) -> VerificationCheckResult:
    # disclosure carries Field(min_length=1) -- no genuine negative fixture
    # is constructible for this check (documented, plan-authorized
    # exception, matching PROVENANCE_PRESENCE's identical caveat).
    passed = bool(analyst_output.disclosure)
    detail = (
        "analyst_output.disclosure is populated and non-empty (guaranteed by "
        "Field(min_length=1))."
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.SYNTHETIC_DISCLOSURE_PRESENCE,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _check_human_authority_disclosure_presence(
    analyst_output: AnalystOutput,
) -> VerificationCheckResult:
    passed = _HUMAN_AUTHORITY_CLAUSE in analyst_output.disclosure
    detail = (
        "analyst_output.disclosure contains the fixed human-authority clause."
        if passed
        else "analyst_output.disclosure does not contain the fixed human-authority clause."
    )
    return VerificationCheckResult(
        check_id=VerificationCheckId.HUMAN_AUTHORITY_DISCLOSURE_PRESENCE,
        passed=passed,
        is_deterministically_checkable=True,
        detail=detail,
    )


def _compute_overall_status(checks: tuple[VerificationCheckResult, ...]) -> VerificationStatus:
    if any(check.is_deterministically_checkable and not check.passed for check in checks):
        return VerificationStatus.FAILED
    if any(not check.is_deterministically_checkable for check in checks):
        return VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES
    return VerificationStatus.PASSED


def compute_verification_checksum(
    *,
    verification_id: UUID,
    analyst_output_id: UUID,
    verifier_version: str,
    checks: tuple[VerificationCheckResult, ...],
    overall_status: VerificationStatus,
) -> str:
    """Canonical (sorted-key, compact-separator) JSON SHA-256 hash over this
    verification's own already-known output fields -- mirrors
    ``app.analyst.context_builder``'s identical ``_canonical_hash``
    approach. See module docstring's judgment-call note #4."""
    payload = {
        "verification_id": str(verification_id),
        "analyst_output_id": str(analyst_output_id),
        "verifier_id": "grounding_verifier",
        "verifier_version": verifier_version,
        "overall_status": overall_status.value,
        "checks": [
            {
                "check_id": check.check_id.value,
                "passed": check.passed,
                "is_deterministically_checkable": check.is_deterministically_checkable,
                "detail": check.detail,
            }
            for check in checks
        ],
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def verify(
    *,
    analyst_output: AnalystOutput,
    human_review_packet: HumanReviewPacket,
    claims: tuple[AnalysisClaim, ...],
    citations: tuple[EvidenceCitation, ...],
    claim_evidence_links: tuple[ClaimEvidenceLink, ...],
    evidence_bundle: EvidenceBundle,
    context_budget: AnalystContextBudget,
    resolved_explanation_id: UUID,
    verifier_version: str,
    verification_id: UUID,
    created_at: datetime,
    provenance: Provenance,
    disclosure: str = ANALYST_DISCLOSURE_TEXT,
) -> VerificationResult:
    """Deterministically verifies ``analyst_output`` against every input
    listed above and returns a fully-assembled ``VerificationResult``.

    Pure: performs no I/O, no model call, no randomness, no wall-clock read,
    and mutates none of its inputs (all are already-frozen Pydantic models).
    Every one of the nineteen ``VerificationCheckId`` members is computed
    independently, in the fixed declaration order of
    ``app.schemas.analyst.VerificationCheckId``, and none is skipped
    regardless of any other check's outcome.

    ``verification_id``/``created_at``/``provenance`` are already-minted
    values the caller (Task 6E's ``AnalystAgent``, not built by this task)
    supplies -- this function mints no identity and reads no clock itself,
    mirroring ``app.claims.citation.build_citation``'s identical pattern.
    """
    checks = (
        _check_schema_version_supported(analyst_output),
        _check_citation_existence(analyst_output, citations),
        _check_citation_membership(analyst_output, citations, evidence_bundle),
        _check_evidence_bundle_ownership(
            human_review_packet, evidence_bundle, resolved_explanation_id
        ),
        _check_snapshot_scenario_consistency(human_review_packet, claims, evidence_bundle),
        _check_claim_citation_linkage(analyst_output, claims, claim_evidence_links),
        _check_unsupported_claim_detection(analyst_output),
        _check_required_citation_presence(analyst_output, claims),
        _check_uncertainty_preservation(analyst_output, human_review_packet),
        _check_abstention_preservation(analyst_output, human_review_packet),
        _check_prohibited_field_check(analyst_output),
        _check_prohibited_language_check(analyst_output),
        _check_entity_vocabulary_consistency(analyst_output, claims, citations),
        _check_output_bounds(analyst_output, context_budget),
        _check_provenance_presence(analyst_output),
        _check_model_provider_version_linkage(analyst_output),
        _check_prompt_version_linkage(analyst_output),
        _check_synthetic_disclosure_presence(analyst_output),
        _check_human_authority_disclosure_presence(analyst_output),
    )
    overall_status = _compute_overall_status(checks)
    checksum = compute_verification_checksum(
        verification_id=verification_id,
        analyst_output_id=analyst_output.output_id,
        verifier_version=verifier_version,
        checks=checks,
        overall_status=overall_status,
    )
    return VerificationResult(
        verification_id=verification_id,
        analyst_output_id=analyst_output.output_id,
        verifier_version=verifier_version,
        checks=checks,
        overall_status=overall_status,
        is_synthetic=True,
        provenance=provenance,
        created_at=created_at,
        disclosure=disclosure,
        checksum=checksum,
    )
