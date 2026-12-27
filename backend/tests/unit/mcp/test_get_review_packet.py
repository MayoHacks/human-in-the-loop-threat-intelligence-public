"""Focused tests for the ``get_review_packet`` MCP tool (ADR-0020 D5).

Exercises ``app.mcp.tools.get_review_packet`` directly (memory two-call
coverage, populated/unpopulated recursive schema parity against the
existing HTTP ``HumanReviewPacketResponse``) and
``app.mcp.server._dispatch_tool_call`` (the real three-bundle memory-mode
composition path, ``record_not_found`` mapping, and input-validation
boundary). The REQUIRED Postgres regression for the three-composition-
context lifetime behavior lives separately, under
``backend/tests/db/test_mcp_get_review_packet.py``.
"""

from datetime import timedelta
from uuid import UUID, uuid4

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_analyst import build_in_memory_analyst_repository_bundle
from app.adapters.memory_retrieval import build_in_memory_retrieval_repository_bundle
from app.adapters.postgres.retrieval_mappers import recompute_human_review_packet_checksum
from app.analyst.verifier import compute_verification_checksum
from app.api.v1.mappers.review_packets import human_review_packet_to_response
from app.mcp import tools
from app.mcp.schemas import GetReviewPacketInput, ReviewPacketOutput
from app.mcp.server import McpRuntime, _dispatch_tool_call
from app.schemas.analyst import (
    AnalystCompositionAvailability,
    VerificationResult,
    VerificationStatus,
)
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.services.review_packet import GetHumanReviewPacket
from tests.fixtures.analyst.persistence_fixtures import make_valid_analyst_output
from tests.unit.mcp.test_get_assessment import _recursive_key_set
from tests.unit.schemas.factories import (
    SAMPLE_TIME,
    make_analysis_claim,
    make_claim_evidence_link,
    make_evidence_citation,
    make_human_review,
    make_human_review_packet,
)


class _StubHumanReviewPackets:
    """Minimal hand-rolled ``HumanReviewPacketRepository`` test double
    (same precedent as ``tests/unit/services/test_review_packet_service
    .py``'s ``_StubHumanReviewPackets``) -- these tests only need
    ``get_for_assessment`` to succeed."""

    def __init__(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
    ) -> None:
        self._packet = packet
        self._claims = claims
        self._citations = citations
        self._links = links

    async def add(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
    ) -> None:
        raise NotImplementedError

    async def get(
        self, packet_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        raise NotImplementedError

    async def get_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        assert assessment_id == self._packet.assessment_id
        return self._packet, self._claims, self._citations, self._links


def _populated_packet_aggregate(
    assessment_id: UUID,
) -> tuple[HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]]:
    """A genuinely populated packet/claim/citation/link aggregate -- never
    empty nested lists (an empty-list fixture would let the
    recursive parity checker skip those nested schemas entirely)."""
    citation = make_evidence_citation()
    claim = make_analysis_claim(
        assessment_id=assessment_id, supporting_citation_ids=[citation.citation_id]
    )
    link = make_claim_evidence_link(claim_id=claim.claim_id, citation_id=citation.citation_id)
    packet = make_human_review_packet(assessment_id=assessment_id)
    checksum = recompute_human_review_packet_checksum(packet, [claim], [citation], [link])
    packet = packet.model_copy(update={"checksum": checksum})
    return packet, [claim], [citation], [link]


def _passed_verification_result(analyst_output_id: UUID) -> VerificationResult:
    verification_id = uuid4()
    checksum = compute_verification_checksum(
        verification_id=verification_id,
        analyst_output_id=analyst_output_id,
        verifier_version="grounding-verifier-v1",
        checks=(),
        overall_status=VerificationStatus.PASSED,
    )
    return VerificationResult(
        verification_id=verification_id,
        analyst_output_id=analyst_output_id,
        verifier_version="grounding-verifier-v1",
        checks=(),
        overall_status=VerificationStatus.PASSED,
        provenance=make_human_review_packet().provenance,
        created_at=SAMPLE_TIME,
        disclosure="Fixture verification disclosure.",
        checksum=checksum,
    )


def _memory_runtime() -> McpRuntime:
    return McpRuntime(
        backend="memory",
        memory_bundle=build_in_memory_repository_bundle(),
        engine=None,
        session_factory=None,
        memory_retrieval_bundle=build_in_memory_retrieval_repository_bundle(),
        memory_analyst_bundle=build_in_memory_analyst_repository_bundle(),
    )


# --- memory two-call coverage --------------------------------------------


async def test_memory_two_call_coverage_packet_and_current_review() -> None:
    """Both sequential service calls (``execute_for_assessment`` then
    ``get_current_review``) succeed and their results are both reflected in
    the one returned ``ReviewPacketOutput`` -- proving the composition
    genuinely supports both operations, not merely the first."""
    assessment_id = uuid4()
    packet, claims, citations, links = _populated_packet_aggregate(assessment_id)
    reviews_bundle = build_in_memory_repository_bundle()
    review = make_human_review(assessment_id=assessment_id, reviewed_at=SAMPLE_TIME)
    await reviews_bundle.reviews.add(review)

    service = GetHumanReviewPacket(
        _StubHumanReviewPackets(packet, claims, citations, links),
        reviews=reviews_bundle.reviews,
    )

    output = await tools.get_review_packet(
        service, GetReviewPacketInput(assessment_id=assessment_id)
    )

    assert isinstance(output, ReviewPacketOutput)
    assert output.packet_id == packet.packet_id
    assert len(output.claims) == 1
    assert output.claims[0].claim_id == claims[0].claim_id
    assert output.current_human_review is not None
    assert output.current_human_review.review_id == review.review_id


async def test_current_human_review_is_none_when_no_review_exists() -> None:
    assessment_id = uuid4()
    packet, claims, citations, links = _populated_packet_aggregate(assessment_id)
    reviews_bundle = build_in_memory_repository_bundle()

    service = GetHumanReviewPacket(
        _StubHumanReviewPackets(packet, claims, citations, links),
        reviews=reviews_bundle.reviews,
    )

    output = await tools.get_review_packet(
        service, GetReviewPacketInput(assessment_id=assessment_id)
    )

    assert output.current_human_review is None


async def test_current_human_review_reflects_the_latest_of_several_reviews() -> None:
    assessment_id = uuid4()
    packet, claims, citations, links = _populated_packet_aggregate(assessment_id)
    reviews_bundle = build_in_memory_repository_bundle()
    earlier = make_human_review(assessment_id=assessment_id, reviewed_at=SAMPLE_TIME)
    later = make_human_review(
        assessment_id=assessment_id, reviewed_at=SAMPLE_TIME + timedelta(minutes=5)
    )
    await reviews_bundle.reviews.add(earlier)
    await reviews_bundle.reviews.add(later)

    service = GetHumanReviewPacket(
        _StubHumanReviewPackets(packet, claims, citations, links),
        reviews=reviews_bundle.reviews,
    )

    output = await tools.get_review_packet(
        service, GetReviewPacketInput(assessment_id=assessment_id)
    )

    assert output.current_human_review is not None
    assert output.current_human_review.review_id == later.review_id


# --- packet-snapshot vs current_human_review authority ---------------------


async def test_packet_snapshot_fields_are_never_overwritten_by_current_human_review() -> None:
    assessment_id = uuid4()
    packet, claims, citations, links = _populated_packet_aggregate(assessment_id)
    assert packet.decision is None  # frozen snapshot: no decision was baked into this packet
    reviews_bundle = build_in_memory_repository_bundle()
    review = make_human_review(assessment_id=assessment_id, reviewed_at=SAMPLE_TIME)
    await reviews_bundle.reviews.add(review)

    service = GetHumanReviewPacket(
        _StubHumanReviewPackets(packet, claims, citations, links),
        reviews=reviews_bundle.reviews,
    )

    output = await tools.get_review_packet(
        service, GetReviewPacketInput(assessment_id=assessment_id)
    )

    # The frozen packet-build-time snapshot fields stay None/unchanged even
    # though a current_human_review now exists for this assessment.
    assert output.decision is None
    assert output.reviewer_id is None
    assert output.rationale is None
    assert output.decided_at is None
    assert output.current_human_review is not None
    assert output.current_human_review.decision == review.decision


# --- recursive schema/output parity vs the existing HTTP surface -----------


async def test_populated_output_is_recursively_parity_with_http_response() -> None:
    assessment_id = uuid4()
    packet, claims, citations, links = _populated_packet_aggregate(assessment_id)
    analyst_output = make_valid_analyst_output(
        human_review_packet_id=packet.packet_id, output_id=uuid4(), attempt_id=uuid4()
    )
    verification_result = _passed_verification_result(analyst_output.output_id)
    reviews_bundle = build_in_memory_repository_bundle()
    review = make_human_review(assessment_id=assessment_id, reviewed_at=SAMPLE_TIME)
    await reviews_bundle.reviews.add(review)
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    await analyst_bundle.analyst_outputs.add(analyst_output)
    await analyst_bundle.verification_results.add(verification_result)

    service = GetHumanReviewPacket(
        _StubHumanReviewPackets(packet, claims, citations, links),
        analyst_outputs=analyst_bundle.analyst_outputs,
        verification_results=analyst_bundle.verification_results,
        reviews=reviews_bundle.reviews,
    )

    mcp_output = await tools.get_review_packet(
        service, GetReviewPacketInput(assessment_id=assessment_id)
    )

    assert mcp_output.analyst_output is not None
    assert mcp_output.verification_result is not None
    assert mcp_output.analyst_composition_availability == AnalystCompositionAvailability.AVAILABLE
    assert mcp_output.current_human_review is not None

    http_response = human_review_packet_to_response(
        packet,
        claims,
        citations,
        links,
        analyst_composition=(analyst_output, verification_result),
        analyst_composition_availability=AnalystCompositionAvailability.AVAILABLE,
        current_human_review=review,
    )

    http_keys = _recursive_key_set(http_response.model_dump(mode="json"))
    mcp_keys = _recursive_key_set(mcp_output.model_dump(mode="json"))
    assert mcp_keys == http_keys


async def test_unpopulated_optional_branches_still_hold_recursive_parity() -> None:
    """No analyst composition, no current review -- the recursive key-set
    parity must still hold on the all-``None`` optional-branch shape."""
    assessment_id = uuid4()
    packet, claims, citations, links = _populated_packet_aggregate(assessment_id)
    reviews_bundle = build_in_memory_repository_bundle()

    service = GetHumanReviewPacket(
        _StubHumanReviewPackets(packet, claims, citations, links),
        reviews=reviews_bundle.reviews,
    )

    mcp_output = await tools.get_review_packet(
        service, GetReviewPacketInput(assessment_id=assessment_id)
    )
    assert mcp_output.analyst_output is None
    assert mcp_output.verification_result is None
    assert mcp_output.current_human_review is None

    http_response = human_review_packet_to_response(packet, claims, citations, links)

    http_keys = _recursive_key_set(http_response.model_dump(mode="json"))
    mcp_keys = _recursive_key_set(mcp_output.model_dump(mode="json"))
    assert mcp_keys == http_keys


# --- provenance dict[str, object] truth -------------------------------------


async def test_nested_provenance_fields_remain_plain_dicts_not_a_nested_model() -> None:
    assessment_id = uuid4()
    packet, claims, citations, links = _populated_packet_aggregate(assessment_id)
    reviews_bundle = build_in_memory_repository_bundle()

    service = GetHumanReviewPacket(
        _StubHumanReviewPackets(packet, claims, citations, links),
        reviews=reviews_bundle.reviews,
    )

    output = await tools.get_review_packet(
        service, GetReviewPacketInput(assessment_id=assessment_id)
    )

    assert isinstance(output.provenance, dict)
    assert isinstance(output.claims[0].provenance, dict)
    assert isinstance(output.citations[0].provenance, dict)
    assert isinstance(output.links[0].provenance, dict)


# --- record_not_found mapping + input validation (via _dispatch_tool_call) --


async def test_dispatch_tool_call_maps_missing_packet_to_record_not_found() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(
        runtime, "get_review_packet", {"assessment_id": str(uuid4())}
    )
    assert result.is_error is True
    assert "record_not_found" in result.content[0].text  # type: ignore[union-attr]


async def test_malformed_uuid_is_rejected() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(runtime, "get_review_packet", {"assessment_id": "nope"})
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]


async def test_extra_field_is_rejected_via_extra_forbid() -> None:
    runtime = _memory_runtime()
    result = await _dispatch_tool_call(
        runtime, "get_review_packet", {"assessment_id": str(uuid4()), "unexpected": "value"}
    )
    assert result.is_error is True
    assert "validation_error" in result.content[0].text  # type: ignore[union-attr]
