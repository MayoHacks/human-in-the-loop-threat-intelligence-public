"""Unit tests for ``app.analyst.verifier.verify`` (``GroundingVerifier``,
ADR-0014 D8, Phase 6 Task 6C).

One positive + one negative fixture per check (except ``PROVENANCE_PRESENCE``
and ``SYNTHETIC_DISCLOSURE_PRESENCE``, which have no genuine negative per
ADR-0014 D8/plan section F's own documented exception, and
``UNSUPPORTED_CLAIM_DETECTION``, whose "negative" is a mechanical-subset
failure that never drives ``overall_status=FAILED`` on its own), plus
aggregate-status transition tests, ordering/count tests, reproducibility,
and no-input-mutation tests.

Every negative fixture isolates the one check it targets wherever
practical, built on top of ``tests.fixtures.analyst.packet_fixtures
.build_fixture_bundle()``'s three-claim/three-citation/four-link scenario
and ``tests.fixtures.analyst.verifier_fixtures.make_verify_kwargs()``'s
fully-grounded baseline.
"""

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

import app.analyst.prompts as prompts_module
from app.analyst.verifier import _compute_overall_status, verify
from app.schemas.analyst import (
    AnalystNarrativeSegment,
    AnalystSegmentKind,
    VerificationCheckId,
    VerificationCheckResult,
    VerificationResult,
    VerificationStatus,
)
from app.schemas.claims import AnalysisClaim
from tests.fixtures.analyst.packet_fixtures import (
    CITATION_1_ID,
    CITATION_3_ID,
    CLAIM_HIGH_A_ID,
    CLAIM_MEDIUM_ID,
    DOCUMENT_1_ID,
    build_fixture_bundle,
    make_citation,
    make_packet,
)
from tests.fixtures.analyst.verifier_fixtures import (
    CHUNK_NOT_IN_BUNDLE_ID,
    CITATION_NOT_IN_BUNDLE_ID,
    FIXTURE_SEGMENT_1_ID,
    FIXTURE_SEGMENT_2_ID,
    make_analyst_output,
    make_context_budget,
    make_evidence_bundle,
    make_narrative_segment,
    make_verify_kwargs,
)

NONEXISTENT_CITATION_ID = UUID("e0000000-0000-4000-8000-0000000000ff")
DIFFERENT_BUNDLE_ID = UUID("e0000000-0000-4000-8000-000000000001")
DIFFERENT_EXPLANATION_ID = UUID("e0000000-0000-4000-8000-000000000002")
DIFFERENT_SNAPSHOT_ID = UUID("e0000000-0000-4000-8000-000000000003")


def run_verify(**overrides: Any) -> VerificationResult:
    return verify(**make_verify_kwargs(**overrides))


def get_check(result: VerificationResult, check_id: VerificationCheckId) -> VerificationCheckResult:
    return next(check for check in result.checks if check.check_id == check_id)


def _replace_claim(
    claims: tuple[AnalysisClaim, ...], claim_id: UUID, **overrides: Any
) -> tuple[AnalysisClaim, ...]:
    return tuple(
        claim.model_copy(update=overrides) if claim.claim_id == claim_id else claim
        for claim in claims
    )


# --- 1. SCHEMA_VERSION_SUPPORTED ---


def test_schema_version_supported_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.SCHEMA_VERSION_SUPPORTED)
    assert check.passed
    assert check.is_deterministically_checkable


def test_schema_version_supported_negative() -> None:
    result = run_verify(analyst_output=make_analyst_output(schema_version="0.9"))
    check = get_check(result, VerificationCheckId.SCHEMA_VERSION_SUPPORTED)
    assert not check.passed
    assert result.overall_status == VerificationStatus.FAILED


# --- 2. CITATION_EXISTENCE ---


def test_citation_existence_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.CITATION_EXISTENCE)
    assert check.passed


def test_citation_existence_negative() -> None:
    segment = make_narrative_segment(cited_citation_ids=(CITATION_1_ID, NONEXISTENT_CITATION_ID))
    result = run_verify(analyst_output=make_analyst_output(segments=(segment,)))
    check = get_check(result, VerificationCheckId.CITATION_EXISTENCE)
    assert not check.passed
    assert str(NONEXISTENT_CITATION_ID) in check.detail
    # Isolated: REQUIRED_CITATION_PRESENCE and CLAIM_CITATION_LINKAGE still
    # pass, since CITATION_1_ID (the top claim's own citation) is also cited.
    assert get_check(result, VerificationCheckId.REQUIRED_CITATION_PRESENCE).passed
    assert get_check(result, VerificationCheckId.CLAIM_CITATION_LINKAGE).passed
    assert result.overall_status == VerificationStatus.FAILED


# --- 3. CITATION_MEMBERSHIP ---


def test_citation_membership_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.CITATION_MEMBERSHIP)
    assert check.passed


def test_citation_membership_negative() -> None:
    _packet, claims, citations, _links = build_fixture_bundle()
    extra_citation = make_citation(
        citation_id=CITATION_NOT_IN_BUNDLE_ID,
        chunk_id=CHUNK_NOT_IN_BUNDLE_ID,
        document_id=DOCUMENT_1_ID,
        quoted_excerpt="An independent record not part of this evidence bundle.",
        source_chunk_checksum="fixture-chunk-checksum-not-in-bundle",
    )
    segment = make_narrative_segment(cited_citation_ids=(CITATION_1_ID, CITATION_NOT_IN_BUNDLE_ID))
    result = run_verify(
        claims=tuple(claims),
        citations=(*citations, extra_citation),
        analyst_output=make_analyst_output(segments=(segment,)),
    )
    check = get_check(result, VerificationCheckId.CITATION_MEMBERSHIP)
    assert not check.passed
    assert str(CITATION_NOT_IN_BUNDLE_ID) in check.detail
    # Isolated: existence still holds (the extra citation is a real,
    # resolvable citation -- just not a member of this bundle).
    assert get_check(result, VerificationCheckId.CITATION_EXISTENCE).passed
    assert result.overall_status == VerificationStatus.FAILED


# --- 4. EVIDENCE_BUNDLE_OWNERSHIP ---


def test_evidence_bundle_ownership_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.EVIDENCE_BUNDLE_OWNERSHIP)
    assert check.passed


def test_evidence_bundle_ownership_negative_bundle_id_mismatch() -> None:
    result = run_verify(evidence_bundle=make_evidence_bundle(bundle_id=DIFFERENT_BUNDLE_ID))
    check = get_check(result, VerificationCheckId.EVIDENCE_BUNDLE_OWNERSHIP)
    assert not check.passed
    # Isolated: membership/snapshot checks use the bundle's items/
    # dataset_snapshot_id/scenario_id, unaffected by a bundle_id-only change.
    assert get_check(result, VerificationCheckId.CITATION_MEMBERSHIP).passed
    assert get_check(result, VerificationCheckId.SNAPSHOT_SCENARIO_CONSISTENCY).passed
    assert result.overall_status == VerificationStatus.FAILED


def test_evidence_bundle_ownership_negative_explanation_id_mismatch() -> None:
    result = run_verify(resolved_explanation_id=DIFFERENT_EXPLANATION_ID)
    check = get_check(result, VerificationCheckId.EVIDENCE_BUNDLE_OWNERSHIP)
    assert not check.passed
    assert result.overall_status == VerificationStatus.FAILED


# --- 5. SNAPSHOT_SCENARIO_CONSISTENCY ---


def test_snapshot_scenario_consistency_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.SNAPSHOT_SCENARIO_CONSISTENCY)
    assert check.passed


def test_snapshot_scenario_consistency_negative_claim_mismatch() -> None:
    _packet, claims, _citations, _links = build_fixture_bundle()
    mismatched_claims = _replace_claim(
        tuple(claims), CLAIM_MEDIUM_ID, dataset_snapshot_id=DIFFERENT_SNAPSHOT_ID
    )
    result = run_verify(claims=mismatched_claims)
    check = get_check(result, VerificationCheckId.SNAPSHOT_SCENARIO_CONSISTENCY)
    assert not check.passed
    assert str(CLAIM_MEDIUM_ID) in check.detail
    # Isolated: linkage/required-citation checks are unaffected by a
    # snapshot-id-only claim change.
    assert get_check(result, VerificationCheckId.CLAIM_CITATION_LINKAGE).passed
    assert get_check(result, VerificationCheckId.REQUIRED_CITATION_PRESENCE).passed
    assert result.overall_status == VerificationStatus.FAILED


def test_snapshot_scenario_consistency_negative_bundle_mismatch() -> None:
    result = run_verify(
        evidence_bundle=make_evidence_bundle(dataset_snapshot_id=DIFFERENT_SNAPSHOT_ID)
    )
    check = get_check(result, VerificationCheckId.SNAPSHOT_SCENARIO_CONSISTENCY)
    assert not check.passed
    assert result.overall_status == VerificationStatus.FAILED


def test_snapshot_scenario_consistency_passes_trivially_when_packet_has_none() -> None:
    """A Phase 2 DETERMINISTIC_RULES-path packet legitimately carries no
    snapshot/scenario concept -- the check must not fail against a None
    packet value, even though the claims still carry their own
    dataset_snapshot_id/scenario_id (required, non-nullable fields)."""
    packet = make_packet(dataset_snapshot_id=None, scenario_id=None)
    result = run_verify(human_review_packet=packet)
    check = get_check(result, VerificationCheckId.SNAPSHOT_SCENARIO_CONSISTENCY)
    assert check.passed


# --- 6. CLAIM_CITATION_LINKAGE ---


def test_claim_citation_linkage_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.CLAIM_CITATION_LINKAGE)
    assert check.passed


def test_claim_citation_linkage_negative() -> None:
    _packet, claims, _citations, links = build_fixture_bundle()
    filtered_links = tuple(link for link in links if link.claim_id != CLAIM_HIGH_A_ID)
    result = run_verify(claims=tuple(claims), claim_evidence_links=filtered_links)
    check = get_check(result, VerificationCheckId.CLAIM_CITATION_LINKAGE)
    assert not check.passed
    assert str(CLAIM_HIGH_A_ID) in check.detail
    # Isolated: REQUIRED_CITATION_PRESENCE does not consult links at all.
    assert get_check(result, VerificationCheckId.REQUIRED_CITATION_PRESENCE).passed
    assert result.overall_status == VerificationStatus.FAILED


# --- 7. UNSUPPORTED_CLAIM_DETECTION (is_deterministically_checkable=False) ---


def test_unsupported_claim_detection_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.UNSUPPORTED_CLAIM_DETECTION)
    assert check.passed
    assert not check.is_deterministically_checkable
    assert "paraphrase" in check.detail


def test_unsupported_claim_detection_negative_does_not_drive_overall_failed() -> None:
    seg_cited = make_narrative_segment(
        segment_id=FIXTURE_SEGMENT_1_ID,
        sequence_index=0,
        segment_kind=AnalystSegmentKind.SUPPORTING_SYNTHESIS,
        cited_citation_ids=(CITATION_1_ID,),
    )
    seg_uncited = make_narrative_segment(
        segment_id=FIXTURE_SEGMENT_2_ID,
        sequence_index=1,
        segment_kind=AnalystSegmentKind.CONTRADICTING_SYNTHESIS,
        text="This narrative offers a contrasting perspective for review.",
        cited_citation_ids=(),
    )
    result = run_verify(analyst_output=make_analyst_output(segments=(seg_cited, seg_uncited)))
    check = get_check(result, VerificationCheckId.UNSUPPORTED_CLAIM_DETECTION)
    assert not check.passed
    assert not check.is_deterministically_checkable
    assert "paraphrase" in check.detail
    # Fail on a non-deterministically-checkable check never drives
    # overall_status=FAILED on its own.
    assert result.overall_status == VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES


# --- 8. REQUIRED_CITATION_PRESENCE ---


def test_required_citation_presence_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.REQUIRED_CITATION_PRESENCE)
    assert check.passed
    assert str(CLAIM_HIGH_A_ID) in check.detail


def test_required_citation_presence_negative() -> None:
    segment = make_narrative_segment(cited_citation_ids=(CITATION_3_ID,))
    result = run_verify(analyst_output=make_analyst_output(segments=(segment,)))
    check = get_check(result, VerificationCheckId.REQUIRED_CITATION_PRESENCE)
    assert not check.passed
    # Isolated: the cited citation (CITATION_3_ID) still exists, is still a
    # bundle member, and its owning claim is still linked.
    assert get_check(result, VerificationCheckId.CITATION_EXISTENCE).passed
    assert get_check(result, VerificationCheckId.CITATION_MEMBERSHIP).passed
    assert get_check(result, VerificationCheckId.CLAIM_CITATION_LINKAGE).passed
    assert result.overall_status == VerificationStatus.FAILED


def test_required_citation_presence_passes_trivially_with_no_claims() -> None:
    result = run_verify(claims=())
    check = get_check(result, VerificationCheckId.REQUIRED_CITATION_PRESENCE)
    assert check.passed


# --- 9. UNCERTAINTY_PRESERVATION ---


def test_uncertainty_preservation_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.UNCERTAINTY_PRESERVATION)
    assert check.passed


def test_uncertainty_preservation_negative() -> None:
    result = run_verify(analyst_output=make_analyst_output(uncertainty_upper=0.41))
    check = get_check(result, VerificationCheckId.UNCERTAINTY_PRESERVATION)
    assert not check.passed
    assert result.overall_status == VerificationStatus.FAILED


# --- 10. ABSTENTION_PRESERVATION ---


def test_abstention_preservation_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.ABSTENTION_PRESERVATION)
    assert check.passed


def test_abstention_preservation_negative() -> None:
    result = run_verify(analyst_output=make_analyst_output(should_abstain=True))
    check = get_check(result, VerificationCheckId.ABSTENTION_PRESERVATION)
    assert not check.passed
    assert result.overall_status == VerificationStatus.FAILED


# --- 11. PROHIBITED_FIELD_CHECK ---


def test_prohibited_field_check_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.PROHIBITED_FIELD_CHECK)
    assert check.passed


def test_prohibited_field_check_negative() -> None:
    segment = make_narrative_segment(
        text="The qualitative rationale behind this assessment is documented for review.",
        cited_citation_ids=(CITATION_1_ID,),
    )
    result = run_verify(analyst_output=make_analyst_output(segments=(segment,)))
    check = get_check(result, VerificationCheckId.PROHIBITED_FIELD_CHECK)
    assert not check.passed
    assert "rationale" in check.detail
    # Isolated: this text contains no operational-language phrase.
    assert get_check(result, VerificationCheckId.PROHIBITED_LANGUAGE_CHECK).passed
    assert result.overall_status == VerificationStatus.FAILED


# --- 12. PROHIBITED_LANGUAGE_CHECK ---


def test_prohibited_language_check_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.PROHIBITED_LANGUAGE_CHECK)
    assert check.passed


def test_prohibited_language_check_negative() -> None:
    # AnalystNarrativeSegment.text (AnalystNarrativeText) already rejects
    # operational language at Pydantic construction time, so a normal
    # constructor call cannot produce this fixture -- model_construct
    # bypasses that validator to prove GroundingVerifier's own
    # defense-in-depth check independently catches it, mirroring this
    # codebase's existing precedent
    # (RuleBasedExplanation.model_construct in
    # tests/unit/explanation/test_packet_assembly.py).
    bad_segment = AnalystNarrativeSegment.model_construct(
        segment_id=FIXTURE_SEGMENT_1_ID,
        sequence_index=0,
        segment_kind=AnalystSegmentKind.SUPPORTING_SYNTHESIS,
        text="This narrative describes an attack plan against the facility.",
        cited_citation_ids=(CITATION_1_ID,),
    )
    result = run_verify(analyst_output=make_analyst_output(segments=(bad_segment,)))
    check = get_check(result, VerificationCheckId.PROHIBITED_LANGUAGE_CHECK)
    assert not check.passed
    assert result.overall_status == VerificationStatus.FAILED


# --- 13. ENTITY_VOCABULARY_CONSISTENCY ---


def test_entity_vocabulary_consistency_positive_no_candidates() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.ENTITY_VOCABULARY_CONSISTENCY)
    assert check.passed
    assert check.is_deterministically_checkable
    assert "does not prove" in check.detail.lower()


def test_entity_vocabulary_consistency_positive_approved_reference() -> None:
    _packet, claims, _citations, _links = build_fixture_bundle()
    approved_claims = _replace_claim(
        tuple(claims),
        CLAIM_HIGH_A_ID,
        claim_text="Two supporting records referenced the Kestrel program for this assessment.",
    )
    segment = make_narrative_segment(
        text="The retrieved evidence references the Kestrel program supporting this assessment.",
        cited_citation_ids=(CITATION_1_ID,),
    )
    result = run_verify(
        claims=approved_claims, analyst_output=make_analyst_output(segments=(segment,))
    )
    check = get_check(result, VerificationCheckId.ENTITY_VOCABULARY_CONSISTENCY)
    assert check.passed


def test_entity_vocabulary_consistency_negative_novel_candidate() -> None:
    segment = make_narrative_segment(
        text="This assessment references the Ravenholt initiative directly.",
        cited_citation_ids=(CITATION_1_ID,),
    )
    result = run_verify(analyst_output=make_analyst_output(segments=(segment,)))
    check = get_check(result, VerificationCheckId.ENTITY_VOCABULARY_CONSISTENCY)
    assert not check.passed
    assert "Ravenholt" in check.detail
    assert "does not prove" in check.detail.lower()


def test_entity_vocabulary_consistency_fail_closed_drives_overall_status_failed() -> None:
    segment = make_narrative_segment(
        text="This assessment references the Ravenholt initiative directly.",
        cited_citation_ids=(CITATION_1_ID,),
    )
    result = run_verify(analyst_output=make_analyst_output(segments=(segment,)))
    assert result.overall_status == VerificationStatus.FAILED


def test_entity_vocabulary_consistency_multiword_term_matches() -> None:
    _packet, claims, _citations, _links = build_fixture_bundle()
    approved_claims = _replace_claim(
        tuple(claims),
        CLAIM_HIGH_A_ID,
        claim_text="Two records referenced Kestrel Strait Command for this assessment.",
    )
    segment = make_narrative_segment(
        text="The assessment cites Kestrel Strait Command directly.",
        cited_citation_ids=(CITATION_1_ID,),
    )
    result = run_verify(
        claims=approved_claims, analyst_output=make_analyst_output(segments=(segment,))
    )
    check = get_check(result, VerificationCheckId.ENTITY_VOCABULARY_CONSISTENCY)
    assert check.passed


def test_entity_vocabulary_consistency_hyphenated_term_matches() -> None:
    _packet, claims, _citations, _links = build_fixture_bundle()
    approved_claims = _replace_claim(
        tuple(claims),
        CLAIM_HIGH_A_ID,
        claim_text="Two records referenced Kestrel-Vantage for this assessment.",
    )
    segment = make_narrative_segment(
        text="The assessment cites Kestrel-Vantage directly.",
        cited_citation_ids=(CITATION_1_ID,),
    )
    result = run_verify(
        claims=approved_claims, analyst_output=make_analyst_output(segments=(segment,))
    )
    check = get_check(result, VerificationCheckId.ENTITY_VOCABULARY_CONSISTENCY)
    assert check.passed


def test_entity_vocabulary_consistency_casing_variation_matches() -> None:
    _packet, claims, _citations, _links = build_fixture_bundle()
    approved_claims = _replace_claim(
        tuple(claims),
        CLAIM_HIGH_A_ID,
        claim_text="Two records referenced kestrel for this assessment.",
    )
    segment = make_narrative_segment(
        text="The assessment cites Kestrel directly.",
        cited_citation_ids=(CITATION_1_ID,),
    )
    result = run_verify(
        claims=approved_claims, analyst_output=make_analyst_output(segments=(segment,))
    )
    check = get_check(result, VerificationCheckId.ENTITY_VOCABULARY_CONSISTENCY)
    assert check.passed


def test_entity_vocabulary_consistency_duplicate_candidate_reported_once() -> None:
    seg1 = make_narrative_segment(
        segment_id=FIXTURE_SEGMENT_1_ID,
        sequence_index=0,
        text="This assessment references the Ravenholt initiative directly.",
        cited_citation_ids=(CITATION_1_ID,),
    )
    seg2 = make_narrative_segment(
        segment_id=FIXTURE_SEGMENT_2_ID,
        sequence_index=1,
        text="Later text again references the Ravenholt initiative for context.",
        cited_citation_ids=(CITATION_1_ID,),
    )
    result = run_verify(analyst_output=make_analyst_output(segments=(seg1, seg2)))
    check = get_check(result, VerificationCheckId.ENTITY_VOCABULARY_CONSISTENCY)
    assert not check.passed
    assert check.detail.count("Ravenholt") == 1


def test_entity_vocabulary_consistency_vocabulary_scoped_to_packet_own_claims_citations() -> None:
    """A claim's text that would satisfy a candidate is only trusted when it
    is actually part of the ``claims`` tuple passed into ``verify()`` for
    *this* packet -- proven here by showing the same "novel" candidate still
    fails when the approving claim text is absent."""
    segment = make_narrative_segment(
        text="This assessment references the Ravenholt initiative directly.",
        cited_citation_ids=(CITATION_1_ID,),
    )
    result_without_approval = run_verify(analyst_output=make_analyst_output(segments=(segment,)))
    check_without = get_check(
        result_without_approval, VerificationCheckId.ENTITY_VOCABULARY_CONSISTENCY
    )
    assert not check_without.passed

    _packet, claims, _citations, _links = build_fixture_bundle()
    approved_claims = _replace_claim(
        tuple(claims),
        CLAIM_HIGH_A_ID,
        claim_text=(
            "Two supporting records referenced the Ravenholt initiative for this assessment."
        ),
    )
    result_with_approval = run_verify(
        claims=approved_claims, analyst_output=make_analyst_output(segments=(segment,))
    )
    check_with = get_check(result_with_approval, VerificationCheckId.ENTITY_VOCABULARY_CONSISTENCY)
    assert check_with.passed


# --- 14. OUTPUT_BOUNDS ---


def test_output_bounds_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.OUTPUT_BOUNDS)
    assert check.passed


def test_output_bounds_negative_segment_count_exceeds_max_segments() -> None:
    seg1 = make_narrative_segment(segment_id=FIXTURE_SEGMENT_1_ID, sequence_index=0)
    seg2 = make_narrative_segment(segment_id=FIXTURE_SEGMENT_2_ID, sequence_index=1)
    result = run_verify(
        context_budget=make_context_budget(max_segments=1),
        analyst_output=make_analyst_output(segments=(seg1, seg2)),
    )
    check = get_check(result, VerificationCheckId.OUTPUT_BOUNDS)
    assert not check.passed
    assert result.overall_status == VerificationStatus.FAILED


def test_output_bounds_negative_segment_text_exceeds_max_output_tokens() -> None:
    long_text = "This assessment cites supporting evidence repeatedly. " * 50
    segment = make_narrative_segment(text=long_text, cited_citation_ids=(CITATION_1_ID,))
    result = run_verify(
        context_budget=make_context_budget(max_output_tokens=256),
        analyst_output=make_analyst_output(segments=(segment,)),
    )
    check = get_check(result, VerificationCheckId.OUTPUT_BOUNDS)
    assert not check.passed


# --- 15. PROVENANCE_PRESENCE (no genuine negative fixture) ---


def test_provenance_presence_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.PROVENANCE_PRESENCE)
    assert check.passed
    assert check.is_deterministically_checkable


# --- 16. MODEL_PROVIDER_VERSION_LINKAGE ---


def test_model_provider_version_linkage_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.MODEL_PROVIDER_VERSION_LINKAGE)
    assert check.passed


def test_model_provider_version_linkage_negative() -> None:
    result = run_verify(analyst_output=make_analyst_output(provider_id="made_up_provider"))
    check = get_check(result, VerificationCheckId.MODEL_PROVIDER_VERSION_LINKAGE)
    assert not check.passed
    assert result.overall_status == VerificationStatus.FAILED


# --- 17. PROMPT_VERSION_LINKAGE ---


def test_prompt_version_linkage_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.PROMPT_VERSION_LINKAGE)
    assert check.passed


def test_prompt_version_linkage_negative() -> None:
    result = run_verify(analyst_output=make_analyst_output(prompt_version="99.9"))
    check = get_check(result, VerificationCheckId.PROMPT_VERSION_LINKAGE)
    assert not check.passed
    assert result.overall_status == VerificationStatus.FAILED


def test_prompt_version_linkage_negative_unregistered_prompt_id() -> None:
    """Non-tautology proof: an unregistered ``prompt_id`` paired with an
    otherwise plausible ``prompt_version`` string must still fail -- this
    check verifies real ``(prompt_id, prompt_version)`` registry membership,
    not merely that ``prompt_version`` is a non-empty/well-formed string."""
    result = run_verify(analyst_output=make_analyst_output(prompt_id="analyst_v2"))
    check = get_check(result, VerificationCheckId.PROMPT_VERSION_LINKAGE)
    assert not check.passed
    assert result.overall_status == VerificationStatus.FAILED


# --- PROMPT_VERSION_LINKAGE no-I/O regression (remediation of the
# pre-commit-audit blocker: verify() must remain pure/I/O-free per
# ADR-0014 D8; PROMPT_VERSION_LINKAGE now resolves against
# app.analyst.prompts.is_registered_prompt_version, a pure registry-
# membership lookup, never resolve_prompt_template's I/O-performing,
# checksum-verifying template loader) ---


def test_prompt_version_linkage_performs_no_filesystem_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Monkeypatches ``pathlib.Path.read_text`` to raise immediately if
    called, then confirms ``verify()`` still runs to completion and
    ``PROMPT_VERSION_LINKAGE`` still passes for the registered fixture
    prompt -- proving no code path reads the prompt template file from disk
    during verification."""

    def _raise_if_called(self: Path, *args: Any, **kwargs: Any) -> str:
        raise AssertionError(
            "Path.read_text was called during GroundingVerifier.verify() -- verification "
            "must never read the prompt template file from disk (ADR-0014 D8's pure-"
            "function contract)."
        )

    monkeypatch.setattr(Path, "read_text", _raise_if_called)
    result = run_verify()
    check = get_check(result, VerificationCheckId.PROMPT_VERSION_LINKAGE)
    assert check.passed


def test_verify_never_calls_resolve_prompt_template(monkeypatch: pytest.MonkeyPatch) -> None:
    """Monkeypatches ``app.analyst.prompts.resolve_prompt_template`` (the
    I/O-performing, checksum-verifying template loader Task 6B owns) to
    raise immediately if called, then confirms ``verify()`` still completes
    and ``PROMPT_VERSION_LINKAGE`` still passes -- proving verification uses
    only the pure ``is_registered_prompt_version`` registry lookup."""

    def _raise_if_called(*args: Any, **kwargs: Any) -> None:
        raise AssertionError(
            "resolve_prompt_template was called during GroundingVerifier.verify() -- "
            "verification must use only the pure registry-membership lookup "
            "(is_registered_prompt_version), never the I/O-performing template loader."
        )

    monkeypatch.setattr(prompts_module, "resolve_prompt_template", _raise_if_called)
    result = run_verify()
    check = get_check(result, VerificationCheckId.PROMPT_VERSION_LINKAGE)
    assert check.passed


def test_prompt_version_linkage_result_unaffected_by_missing_prompt_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Filesystem state must never influence ``verify()``'s result
    (ADR-0014 D8): an identical ``verify()`` call produces a byte-for-byte
    identical ``VerificationResult``, checksum included, whether or not the
    on-disk prompt template file is readable -- since
    ``PROMPT_VERSION_LINKAGE`` never reads it."""
    baseline = run_verify()

    def _raise_file_not_found(self: Path, *args: Any, **kwargs: Any) -> str:
        raise FileNotFoundError("simulated missing prompt template file")

    monkeypatch.setattr(Path, "read_text", _raise_file_not_found)
    with_missing_prompt_file = run_verify()

    assert with_missing_prompt_file.model_dump() == baseline.model_dump()
    assert with_missing_prompt_file.checksum == baseline.checksum


# --- 18. SYNTHETIC_DISCLOSURE_PRESENCE (no genuine negative fixture) ---


def test_synthetic_disclosure_presence_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.SYNTHETIC_DISCLOSURE_PRESENCE)
    assert check.passed
    assert check.is_deterministically_checkable


# --- 19. HUMAN_AUTHORITY_DISCLOSURE_PRESENCE ---


def test_human_authority_disclosure_presence_positive() -> None:
    result = run_verify()
    check = get_check(result, VerificationCheckId.HUMAN_AUTHORITY_DISCLOSURE_PRESENCE)
    assert check.passed


def test_human_authority_disclosure_presence_negative() -> None:
    result = run_verify(analyst_output=make_analyst_output(disclosure="x"))
    check = get_check(result, VerificationCheckId.HUMAN_AUTHORITY_DISCLOSURE_PRESENCE)
    assert not check.passed
    # Isolated: "x" is still a non-empty disclosure string.
    assert get_check(result, VerificationCheckId.SYNTHETIC_DISCLOSURE_PRESENCE).passed
    assert result.overall_status == VerificationStatus.FAILED


# --- fixed check count / ordering / no duplicates ---


def test_result_contains_exactly_19_unique_checks_matching_enum() -> None:
    result = run_verify()
    check_ids = [check.check_id for check in result.checks]
    assert len(check_ids) == 19
    assert len(set(check_ids)) == 19
    assert set(check_ids) == set(VerificationCheckId)


def test_check_ordering_is_stable_and_matches_enum_declaration_order() -> None:
    result_1 = run_verify()
    result_2 = run_verify()
    order_1 = [check.check_id for check in result_1.checks]
    order_2 = [check.check_id for check in result_2.checks]
    assert order_1 == order_2
    assert order_1 == list(VerificationCheckId)


# --- overall_status aggregation (direct unit tests on _compute_overall_status,
# since VerificationCheckId.UNSUPPORTED_CLAIM_DETECTION -- always present in
# every real verify() call, is_deterministically_checkable=False -- makes
# VerificationStatus.PASSED structurally unreachable through the public
# verify() entry point; see verifier.py's module docstring) ---


def _make_check(
    check_id: VerificationCheckId, *, passed: bool, is_deterministically_checkable: bool
) -> VerificationCheckResult:
    return VerificationCheckResult(
        check_id=check_id,
        passed=passed,
        is_deterministically_checkable=is_deterministically_checkable,
        detail="fixture detail",
    )


def test_compute_overall_status_all_deterministic_pass_yields_passed() -> None:
    checks = (
        _make_check(
            VerificationCheckId.SCHEMA_VERSION_SUPPORTED,
            passed=True,
            is_deterministically_checkable=True,
        ),
        _make_check(
            VerificationCheckId.CITATION_EXISTENCE,
            passed=True,
            is_deterministically_checkable=True,
        ),
    )
    assert _compute_overall_status(checks) == VerificationStatus.PASSED


def test_compute_overall_status_non_deterministic_present_yields_passed_with_unverified() -> None:
    checks = (
        _make_check(
            VerificationCheckId.SCHEMA_VERSION_SUPPORTED,
            passed=True,
            is_deterministically_checkable=True,
        ),
        _make_check(
            VerificationCheckId.UNSUPPORTED_CLAIM_DETECTION,
            passed=False,
            is_deterministically_checkable=False,
        ),
    )
    assert _compute_overall_status(checks) == VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES


def test_compute_overall_status_deterministic_failure_yields_failed() -> None:
    checks = (
        _make_check(
            VerificationCheckId.SCHEMA_VERSION_SUPPORTED,
            passed=False,
            is_deterministically_checkable=True,
        ),
        _make_check(
            VerificationCheckId.UNSUPPORTED_CLAIM_DETECTION,
            passed=True,
            is_deterministically_checkable=False,
        ),
    )
    assert _compute_overall_status(checks) == VerificationStatus.FAILED


def test_full_verify_call_yields_passed_with_unverified_properties_for_baseline() -> None:
    result = run_verify()
    assert result.overall_status == VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES


# --- deterministic reproducibility ---


def test_repeated_calls_with_identical_inputs_produce_identical_results() -> None:
    result_1 = run_verify()
    result_2 = run_verify()
    assert result_1.model_dump() == result_2.model_dump()
    assert result_1 == result_2
    assert result_1.checksum == result_2.checksum


# --- no-input-mutation ---


def test_verify_does_not_mutate_any_input() -> None:
    kwargs = make_verify_kwargs()
    original_output = kwargs["analyst_output"]
    original_packet = kwargs["human_review_packet"]
    original_claims = kwargs["claims"]
    original_citations = kwargs["citations"]
    original_links = kwargs["claim_evidence_links"]
    original_bundle = kwargs["evidence_bundle"]
    original_budget = kwargs["context_budget"]

    verify(**kwargs)

    assert kwargs["analyst_output"] is original_output
    assert kwargs["human_review_packet"] is original_packet
    assert kwargs["claims"] is original_claims
    assert kwargs["citations"] is original_citations
    assert kwargs["claim_evidence_links"] is original_links
    assert kwargs["evidence_bundle"] is original_bundle
    assert kwargs["context_budget"] is original_budget
    # Equality against an independently-built, identically-defaulted
    # instance confirms no field was silently altered in place, not just
    # that the caller's own reference survived unchanged.
    assert original_output == make_analyst_output()
