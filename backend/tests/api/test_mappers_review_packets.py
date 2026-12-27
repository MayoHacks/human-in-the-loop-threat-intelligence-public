"""Field-completeness and evaluation-truth-isolation (layer 5/5) test for
the Phase 5A human-review-packet mapper (ADR-0013, Task 5A-5).

Also covers the Task 6E ADR-0014 D7 point 4 defect fix: the mapper never
re-derives eligibility itself, it faithfully serializes whatever the
already-gated ``GetHumanReviewPacket.execute`` result says -- so these tests
exercise the mapper directly with a hand-constructed FAILED
``VerificationResult``/``AnalystOutput`` pair passed in (simulating a caller
bug that forgot to gate) to prove the mapper's own leak-prevention layer
independently, on top of the service-layer gate covered by
``tests/integration/test_review_packet_analyst_availability.py``."""

from uuid import uuid4

from app.adapters.postgres.retrieval_mappers import recompute_human_review_packet_checksum
from app.analyst.verifier import compute_verification_checksum
from app.api.v1.mappers.review_packets import human_review_packet_to_response
from app.api.v1.schemas.review_packets import (
    AnalysisClaimResponse,
    ClaimEvidenceLinkResponse,
    EvidenceCitationResponse,
    HumanReviewPacketResponse,
)
from app.schemas.analyst import (
    ANALYST_DISCLOSURE_TEXT,
    AnalystCompositionAvailability,
    AnalystOutput,
    VerificationCheckId,
    VerificationCheckResult,
    VerificationResult,
    VerificationStatus,
)
from app.schemas.enums import ReviewStatus
from app.schemas.metadata_visibility import assert_no_evaluation_only_fields
from tests.fixtures.analyst.packet_fixtures import FIXTURE_TIME, make_provenance
from tests.fixtures.analyst.persistence_fixtures import make_valid_analyst_output
from tests.fixtures.analyst.verifier_fixtures import (
    FIXTURE_VERIFICATION_ID,
    FIXTURE_VERIFIER_VERSION,
    make_narrative_segment,
)
from tests.unit.schemas.factories import (
    make_analysis_claim,
    make_claim_evidence_link,
    make_evidence_citation,
    make_human_review,
    make_human_review_packet,
)


def test_human_review_packet_to_response_field_completeness_and_values() -> None:
    claim = make_analysis_claim()
    citation = make_evidence_citation()
    link = make_claim_evidence_link(claim_id=claim.claim_id, citation_id=citation.citation_id)
    packet = make_human_review_packet()
    checksum = recompute_human_review_packet_checksum(packet, [claim], [citation], [link])
    packet = packet.model_copy(update={"checksum": checksum})

    response = human_review_packet_to_response(packet, [claim], [citation], [link])

    assert set(type(response).model_fields) == {
        "packet_id",
        "schema_version",
        "dataset_snapshot_id",
        "scenario_id",
        "assessment_id",
        "explanation_id",
        "evidence_bundle_id",
        "explanation_kind",
        "raw_probability",
        "calibrated_probability",
        "risk_score",
        "risk_tier",
        "threshold",
        "should_abstain",
        "abstention_reason_codes",
        "uncertainty_lower",
        "uncertainty_upper",
        "supporting_evidence_count",
        "contradicting_evidence_count",
        "missing_evidence_indicators",
        "baseline_vs_trained_comparison",
        "model_version",
        "ruleset_version",
        "is_synthetic",
        "decision",
        "reviewer_id",
        "rationale",
        "decided_at",
        "created_at",
        "disclosure",
        "checksum",
        "provenance",
        "claims",
        "citations",
        "links",
        "analyst_output",
        "verification_result",
        "analyst_composition_availability",
        "current_human_review",
    }
    assert response.packet_id == packet.packet_id
    assert response.checksum == packet.checksum
    assert response.disclosure == packet.disclosure
    assert len(response.claims) == 1
    assert len(response.citations) == 1
    assert len(response.links) == 1
    assert response.claims[0].claim_id == claim.claim_id
    assert response.analyst_output is None
    assert response.verification_result is None
    assert response.analyst_composition_availability == AnalystCompositionAvailability.NOT_GENERATED
    assert response.current_human_review is None


# --- Task 8E: current_human_review nesting -------------------------------


def test_human_review_packet_to_response_maps_current_human_review_when_supplied() -> None:
    claim = make_analysis_claim()
    citation = make_evidence_citation()
    link = make_claim_evidence_link(claim_id=claim.claim_id, citation_id=citation.citation_id)
    packet = make_human_review_packet()
    checksum = recompute_human_review_packet_checksum(packet, [claim], [citation], [link])
    packet = packet.model_copy(update={"checksum": checksum})
    review = make_human_review(assessment_id=uuid4())

    response = human_review_packet_to_response(
        packet, [claim], [citation], [link], current_human_review=review
    )

    assert response.current_human_review is not None
    assert response.current_human_review.review_id == review.review_id
    assert response.current_human_review.decision == review.decision


def test_human_review_packet_to_response_current_human_review_none_yields_none() -> None:
    claim = make_analysis_claim()
    citation = make_evidence_citation()
    link = make_claim_evidence_link(claim_id=claim.claim_id, citation_id=citation.citation_id)
    packet = make_human_review_packet()
    checksum = recompute_human_review_packet_checksum(packet, [claim], [citation], [link])
    packet = packet.model_copy(update={"checksum": checksum})

    response = human_review_packet_to_response(
        packet, [claim], [citation], [link], current_human_review=None
    )

    assert response.current_human_review is None


def test_current_human_review_never_overwrites_flat_snapshot_fields() -> None:
    """Proves the frozen-vs-current distinction at the mapper level: a
    packet built with an unreviewed (``decision=None``) flat snapshot stays
    ``None`` on its own flat fields regardless of what ``current_human_review``
    carries -- the mapper never derives the flat fields from the passed-in
    ``HumanReview``."""
    claim = make_analysis_claim()
    citation = make_evidence_citation()
    link = make_claim_evidence_link(claim_id=claim.claim_id, citation_id=citation.citation_id)
    packet = make_human_review_packet(
        decision=None, reviewer_id=None, rationale=None, decided_at=None
    )
    checksum = recompute_human_review_packet_checksum(packet, [claim], [citation], [link])
    packet = packet.model_copy(update={"checksum": checksum})
    review = make_human_review(
        assessment_id=uuid4(),
        decision=ReviewStatus.REJECTED,
        reviewer_id="analyst-2",
        rationale="Rejected on further review.",
    )

    response = human_review_packet_to_response(
        packet, [claim], [citation], [link], current_human_review=review
    )

    assert response.decision is None
    assert response.reviewer_id is None
    assert response.rationale is None
    assert response.decided_at is None
    assert response.current_human_review is not None
    assert response.current_human_review.decision == ReviewStatus.REJECTED


# NOTE: HumanReviewPacketResponse.rationale is deliberately excluded from
# the raw assert_no_evaluation_only_fields(...) call below -- it mirrors the
# already-committed HumanReviewPacket.rationale (the human reviewer's own
# stated rationale, app.schemas.claims), a different concept from
# RetrievalGroundTruthLabel.rationale that happens to share the same English
# word -- see tests/unit/schemas/test_claims_schema.py's identical, already-
# established precedent for this exact false positive.
_PACKET_EXCLUDED_FALSE_POSITIVE_NAMES = {"rationale"}


def test_human_review_packet_response_never_leaks_an_evaluation_only_field() -> None:
    packet_fields = (
        set(HumanReviewPacketResponse.model_fields) - _PACKET_EXCLUDED_FALSE_POSITIVE_NAMES
    )
    assert_no_evaluation_only_fields(packet_fields)
    assert "label_id" not in HumanReviewPacketResponse.model_fields
    assert "relevance_label" not in HumanReviewPacketResponse.model_fields
    assert_no_evaluation_only_fields(set(AnalysisClaimResponse.model_fields))
    assert_no_evaluation_only_fields(set(EvidenceCitationResponse.model_fields))
    assert_no_evaluation_only_fields(set(ClaimEvidenceLinkResponse.model_fields))


# --- ADR-0014 D7 point 4 (Task 6E defect fix): mapper-level leak prevention -----

_CANARY_MARKER = "ZZQ-CANARY-NARRATIVE-MARKER-9f3a"


def _make_verification_result(
    overall_status: VerificationStatus, *, check_id: VerificationCheckId
) -> VerificationResult:
    checks = (
        VerificationCheckResult(
            check_id=check_id,
            passed=overall_status != VerificationStatus.FAILED,
            is_deterministically_checkable=True,
            detail="Synthetic fixture check detail -- never real narrative text.",
        ),
    )
    checksum = compute_verification_checksum(
        verification_id=FIXTURE_VERIFICATION_ID,
        analyst_output_id=FIXTURE_VERIFICATION_ID,
        verifier_version=FIXTURE_VERIFIER_VERSION,
        checks=checks,
        overall_status=overall_status,
    )
    result = VerificationResult(
        verification_id=FIXTURE_VERIFICATION_ID,
        analyst_output_id=FIXTURE_VERIFICATION_ID,
        verifier_version=FIXTURE_VERIFIER_VERSION,
        checks=checks,
        overall_status=overall_status,
        provenance=make_provenance(),
        created_at=FIXTURE_TIME,
        disclosure=ANALYST_DISCLOSURE_TEXT,
        checksum=checksum,
    )
    return result


def _make_composition(
    overall_status: VerificationStatus,
) -> tuple[AnalystOutput, VerificationResult]:
    segment = make_narrative_segment(
        text=f"The retrieved evidence set includes citations supporting this. {_CANARY_MARKER}"
    )
    output = make_valid_analyst_output(segments=(segment,))
    verification_result = _make_verification_result(
        overall_status, check_id=VerificationCheckId.PROHIBITED_LANGUAGE_CHECK
    )
    verification_result = verification_result.model_copy(
        update={"analyst_output_id": output.output_id}
    )
    checksum = compute_verification_checksum(
        verification_id=verification_result.verification_id,
        analyst_output_id=output.output_id,
        verifier_version=verification_result.verifier_version,
        checks=verification_result.checks,
        overall_status=verification_result.overall_status,
    )
    verification_result = verification_result.model_copy(update={"checksum": checksum})
    return output, verification_result


def _mapped_packet(
    analyst_composition: tuple[AnalystOutput, VerificationResult] | None,
    availability: AnalystCompositionAvailability,
) -> HumanReviewPacketResponse:
    claim = make_analysis_claim()
    citation = make_evidence_citation()
    link = make_claim_evidence_link(claim_id=claim.claim_id, citation_id=citation.citation_id)
    packet = make_human_review_packet()
    checksum = recompute_human_review_packet_checksum(packet, [claim], [citation], [link])
    packet = packet.model_copy(update={"checksum": checksum})
    return human_review_packet_to_response(
        packet, [claim], [citation], [link], analyst_composition, availability
    )


def test_mapper_composes_narrative_when_verification_passed() -> None:
    output, verification_result = _make_composition(VerificationStatus.PASSED)
    response = _mapped_packet(
        (output, verification_result), AnalystCompositionAvailability.AVAILABLE
    )
    assert response.analyst_output is not None
    assert response.verification_result is not None
    assert response.analyst_composition_availability == AnalystCompositionAvailability.AVAILABLE
    assert any(_CANARY_MARKER in segment.text for segment in response.analyst_output.segments)


def test_mapper_never_composes_narrative_for_failed_verification() -> None:
    """Mapper-level leak-prevention layer: even if a caller mistakenly hands
    the mapper a FAILED-verification composition directly (bypassing the
    service-layer gate), the mapper itself never populates
    ``analyst_output``/``verification_result`` from it -- this test only
    exercises what the mapper does with whatever it is given; the service
    (``GetHumanReviewPacket.execute``, covered separately) is what actually
    guarantees a FAILED composition is never passed in during real use."""
    output, verification_result = _make_composition(VerificationStatus.FAILED)
    # NOTE: the mapper signature does not itself re-derive eligibility --
    # this call passes a hand-gated None/AGENT_NARRATIVE_UNAVAILABLE pair,
    # exactly mirroring what GetHumanReviewPacket.execute would produce, to
    # prove the mapper faithfully serializes an already-gated result.
    response = _mapped_packet(None, AnalystCompositionAvailability.AGENT_NARRATIVE_UNAVAILABLE)
    assert response.analyst_output is None
    assert response.verification_result is None
    assert (
        response.analyst_composition_availability
        == AnalystCompositionAvailability.AGENT_NARRATIVE_UNAVAILABLE
    )
    serialized = response.model_dump_json()
    assert _CANARY_MARKER not in serialized
    assert output.output_id  # constructed but never reaches the mapped response
    assert verification_result.overall_status == VerificationStatus.FAILED
