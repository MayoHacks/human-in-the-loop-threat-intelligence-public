"""Regression tests for the Task 6E defect fix (ADR-0014 D7 point 4):
``GetHumanReviewPacket.execute`` must gate the default human-review-packet
composition on ``VerificationResult.overall_status`` -- only ``PASSED``/
``PASSED_WITH_UNVERIFIED_PROPERTIES`` are composed by default; ``FAILED``
(regardless of which check(s) drove it) is withheld from the default view
while the underlying ``AnalystOutput``/``VerificationResult`` rows remain
fully persisted and retrievable through their own dedicated by-id read
paths (``GetAnalystOutput``/``GetVerificationResult``/
``ListGenerationAttempts``).

Exercises the real ``GetHumanReviewPacket`` service against real in-memory
repository I/O (never a mock), mirroring
``tests/integration/test_review_packet_service.py``'s and
``tests/api/test_analyst_routes.py``'s established conventions. Every
``AnalystOutput``/``VerificationResult`` fixture below is hand-constructed
with a genuinely recomputed checksum (via ``recompute_analyst_output_checksum``/
``compute_verification_checksum``, never a placeholder), so every in-memory
adapter's own write-time/read-time checksum re-verification passes exactly
as it would for a genuinely persisted row.
"""

import inspect
from uuid import UUID, uuid4

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_analyst import build_in_memory_analyst_repository_bundle
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
    build_in_memory_retrieval_repository_bundle,
)
from app.analyst.verifier import compute_verification_checksum
from app.schemas.analyst import (
    ANALYST_DISCLOSURE_TEXT,
    AnalystCompositionAvailability,
    AnalystOutput,
    VerificationCheckId,
    VerificationCheckResult,
    VerificationResult,
    VerificationStatus,
)
from app.services.analyst import GetAnalystOutput, GetVerificationResult, ListGenerationAttempts
from app.services.review_packet import GetHumanReviewPacket
from tests.fixtures.analyst.memory_seed import seed_human_review_packet_in_memory
from tests.fixtures.analyst.packet_fixtures import FIXTURE_TIME, make_provenance
from tests.fixtures.analyst.persistence_fixtures import (
    make_generation_attempt,
    make_valid_analyst_output,
)
from tests.fixtures.analyst.verifier_fixtures import make_narrative_segment

_CANARY_MARKER = "ZZQ-CANARY-NARRATIVE-MARKER-9f3a"


def _make_verification_result(
    *,
    output_id: UUID,
    overall_status: VerificationStatus,
    check_id: VerificationCheckId,
    verification_id: UUID | None = None,
) -> VerificationResult:
    """A hand-constructed, checksum-consistent ``VerificationResult`` whose
    single check (``check_id``) alone determines ``overall_status`` --
    mirrors ``app.analyst.verifier._compute_overall_status``'s own rule
    (any failing, deterministically-checkable check drives
    ``overall_status=FAILED``)."""
    checks = (
        VerificationCheckResult(
            check_id=check_id,
            passed=overall_status != VerificationStatus.FAILED,
            is_deterministically_checkable=True,
            detail=f"Synthetic Task 6E regression-test fixture for {check_id.value}.",
        ),
    )
    verification_id = verification_id if verification_id is not None else uuid4()
    checksum = compute_verification_checksum(
        verification_id=verification_id,
        analyst_output_id=output_id,
        verifier_version="grounding-verifier-v1",
        checks=checks,
        overall_status=overall_status,
    )
    return VerificationResult(
        verification_id=verification_id,
        analyst_output_id=output_id,
        verifier_version="grounding-verifier-v1",
        checks=checks,
        overall_status=overall_status,
        provenance=make_provenance(),
        created_at=FIXTURE_TIME,
        disclosure=ANALYST_DISCLOSURE_TEXT,
        checksum=checksum,
    )


def _make_output(*, packet_id: UUID, canary: bool = False) -> AnalystOutput:
    text = "The retrieved evidence set includes citations supporting this assessment."
    if canary:
        text = f"{text} {_CANARY_MARKER}"
    segment = make_narrative_segment(text=text)
    return make_valid_analyst_output(
        output_id=uuid4(),
        human_review_packet_id=packet_id,
        segments=(segment,),
    )


async def _seed_packet() -> tuple[InMemoryRetrievalRepositoryBundle, UUID]:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)
    return retrieval_bundle, packet_id


# --- state 1: no analyst attempt at all -------------------------------------


async def test_no_analyst_output_at_all_is_distinguishable_from_ineligible() -> None:
    retrieval_bundle, packet_id = await _seed_packet()
    analyst_bundle = build_in_memory_analyst_repository_bundle()

    service = GetHumanReviewPacket(
        retrieval_bundle.human_review_packets,
        analyst_bundle.analyst_outputs,
        analyst_bundle.verification_results,
    )
    _packet, _claims, _citations, _links, composition, availability = await service.execute(
        packet_id
    )

    assert composition is None
    assert availability == AnalystCompositionAvailability.NOT_GENERATED


# --- state 3: eligible statuses compose normally ----------------------------


async def test_passed_composes_narrative_and_is_available() -> None:
    retrieval_bundle, packet_id = await _seed_packet()
    analyst_bundle = build_in_memory_analyst_repository_bundle()

    output = _make_output(packet_id=packet_id)
    await analyst_bundle.analyst_outputs.add(output)
    verification_result = _make_verification_result(
        output_id=output.output_id,
        overall_status=VerificationStatus.PASSED,
        check_id=VerificationCheckId.PROHIBITED_LANGUAGE_CHECK,
    )
    await analyst_bundle.verification_results.add(verification_result)

    service = GetHumanReviewPacket(
        retrieval_bundle.human_review_packets,
        analyst_bundle.analyst_outputs,
        analyst_bundle.verification_results,
    )
    _packet, _claims, _citations, _links, composition, availability = await service.execute(
        packet_id
    )

    assert composition is not None
    fetched_output, fetched_verification = composition
    assert fetched_output.output_id == output.output_id
    assert fetched_verification.overall_status == VerificationStatus.PASSED
    assert availability == AnalystCompositionAvailability.AVAILABLE


async def test_passed_with_unverified_properties_composes_and_synthesizes_no_approval() -> None:
    retrieval_bundle, packet_id = await _seed_packet()
    analyst_bundle = build_in_memory_analyst_repository_bundle()

    output = _make_output(packet_id=packet_id)
    await analyst_bundle.analyst_outputs.add(output)
    verification_result = _make_verification_result(
        output_id=output.output_id,
        overall_status=VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES,
        check_id=VerificationCheckId.UNSUPPORTED_CLAIM_DETECTION,
    )
    await analyst_bundle.verification_results.add(verification_result)

    service = GetHumanReviewPacket(
        retrieval_bundle.human_review_packets,
        analyst_bundle.analyst_outputs,
        analyst_bundle.verification_results,
    )
    _packet, _claims, _citations, _links, composition, availability = await service.execute(
        packet_id
    )

    assert composition is not None
    assert composition[1].overall_status == VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES
    assert availability == AnalystCompositionAvailability.AVAILABLE
    # No human-review decision/approval field of any kind exists on either
    # persisted type or on GetHumanReviewPacket's own return shape -- this
    # availability signal never doubles as, or synthesizes, a review
    # decision.
    assert not hasattr(composition[0], "decision")
    assert not hasattr(composition[1], "decision")


# --- state 2: FAILED is withheld, never exposed, but stays retrievable -----


async def test_failed_verification_is_withheld_from_default_composition() -> None:
    retrieval_bundle, packet_id = await _seed_packet()
    analyst_bundle = build_in_memory_analyst_repository_bundle()

    output = _make_output(packet_id=packet_id)
    await analyst_bundle.analyst_outputs.add(output)
    verification_result = _make_verification_result(
        output_id=output.output_id,
        overall_status=VerificationStatus.FAILED,
        check_id=VerificationCheckId.PROHIBITED_FIELD_CHECK,
    )
    await analyst_bundle.verification_results.add(verification_result)

    service = GetHumanReviewPacket(
        retrieval_bundle.human_review_packets,
        analyst_bundle.analyst_outputs,
        analyst_bundle.verification_results,
    )
    _packet, _claims, _citations, _links, composition, availability = await service.execute(
        packet_id
    )

    assert composition is None
    assert availability == AnalystCompositionAvailability.AGENT_NARRATIVE_UNAVAILABLE

    # The persisted artifact remains fully retrievable, unchanged, through
    # its own dedicated by-id read path.
    fetched_output = await GetAnalystOutput(analyst_bundle.analyst_outputs).execute(
        output.output_id
    )
    assert fetched_output == output
    fetched_verification = await GetVerificationResult(analyst_bundle.verification_results).execute(
        verification_result.verification_id
    )
    assert fetched_verification == verification_result
    assert fetched_verification.overall_status == VerificationStatus.FAILED


async def test_failed_prohibited_language_check_excluded_from_default_composition() -> None:
    retrieval_bundle, packet_id = await _seed_packet()
    analyst_bundle = build_in_memory_analyst_repository_bundle()

    output = _make_output(packet_id=packet_id)
    await analyst_bundle.analyst_outputs.add(output)
    verification_result = _make_verification_result(
        output_id=output.output_id,
        overall_status=VerificationStatus.FAILED,
        check_id=VerificationCheckId.PROHIBITED_LANGUAGE_CHECK,
    )
    await analyst_bundle.verification_results.add(verification_result)

    service = GetHumanReviewPacket(
        retrieval_bundle.human_review_packets,
        analyst_bundle.analyst_outputs,
        analyst_bundle.verification_results,
    )
    _packet, _claims, _citations, _links, composition, availability = await service.execute(
        packet_id
    )

    assert composition is None
    assert availability == AnalystCompositionAvailability.AGENT_NARRATIVE_UNAVAILABLE


async def test_failed_entity_vocabulary_consistency_excluded_from_default_composition() -> None:
    retrieval_bundle, packet_id = await _seed_packet()
    analyst_bundle = build_in_memory_analyst_repository_bundle()

    output = _make_output(packet_id=packet_id)
    await analyst_bundle.analyst_outputs.add(output)
    verification_result = _make_verification_result(
        output_id=output.output_id,
        overall_status=VerificationStatus.FAILED,
        check_id=VerificationCheckId.ENTITY_VOCABULARY_CONSISTENCY,
    )
    await analyst_bundle.verification_results.add(verification_result)

    service = GetHumanReviewPacket(
        retrieval_bundle.human_review_packets,
        analyst_bundle.analyst_outputs,
        analyst_bundle.verification_results,
    )
    _packet, _claims, _citations, _links, composition, availability = await service.execute(
        packet_id
    )

    assert composition is None
    assert availability == AnalystCompositionAvailability.AGENT_NARRATIVE_UNAVAILABLE


# --- persisted-artifact-retrieval-still-works (dedicated by-id paths) ------


async def test_generation_attempts_for_a_failed_output_remain_listable_unchanged() -> None:
    retrieval_bundle, packet_id = await _seed_packet()
    analyst_bundle = build_in_memory_analyst_repository_bundle()

    output = _make_output(packet_id=packet_id)
    await analyst_bundle.analyst_outputs.add(output)
    verification_result = _make_verification_result(
        output_id=output.output_id,
        overall_status=VerificationStatus.FAILED,
        check_id=VerificationCheckId.OUTPUT_BOUNDS,
    )
    await analyst_bundle.verification_results.add(verification_result)
    attempt = make_generation_attempt(
        attempt_id=uuid4(),
        human_review_packet_id=packet_id,
        analyst_output_id=output.output_id,
        verification_id=verification_result.verification_id,
    )
    await analyst_bundle.generation_attempts.add(attempt)

    attempts = await ListGenerationAttempts(analyst_bundle.generation_attempts).execute(packet_id)

    assert len(attempts) == 1
    assert attempts[0].attempt_id == attempt.attempt_id
    assert attempts[0].analyst_output_id == output.output_id


# --- service-level gate: proven directly, not merely inferred from the API -


async def test_service_execute_itself_returns_the_gated_state_for_a_failed_fixture() -> None:
    """``GetHumanReviewPacket.execute`` itself -- not merely the API mapper
    -- must already reflect the gate, since a CLI/internal caller
    (``scripts/get_review_packet.py``) uses the same service and must get
    the same protection."""
    retrieval_bundle, packet_id = await _seed_packet()
    analyst_bundle = build_in_memory_analyst_repository_bundle()

    output = _make_output(packet_id=packet_id, canary=True)
    await analyst_bundle.analyst_outputs.add(output)
    verification_result = _make_verification_result(
        output_id=output.output_id,
        overall_status=VerificationStatus.FAILED,
        check_id=VerificationCheckId.SCHEMA_VERSION_SUPPORTED,
    )
    await analyst_bundle.verification_results.add(verification_result)

    result = await GetHumanReviewPacket(
        retrieval_bundle.human_review_packets,
        analyst_bundle.analyst_outputs,
        analyst_bundle.verification_results,
    ).execute(packet_id)

    assert len(result) == 6
    _packet, _claims, _citations, _links, composition, availability = result
    assert composition is None
    assert availability == AnalystCompositionAvailability.AGENT_NARRATIVE_UNAVAILABLE


# --- negative leak test: canary marker never reaches the composed result ---


async def test_canary_marker_never_appears_in_gated_service_result() -> None:
    retrieval_bundle, packet_id = await _seed_packet()
    analyst_bundle = build_in_memory_analyst_repository_bundle()

    output = _make_output(packet_id=packet_id, canary=True)
    await analyst_bundle.analyst_outputs.add(output)
    verification_result = _make_verification_result(
        output_id=output.output_id,
        overall_status=VerificationStatus.FAILED,
        check_id=VerificationCheckId.PROHIBITED_LANGUAGE_CHECK,
    )
    await analyst_bundle.verification_results.add(verification_result)

    # Sanity check: the canary marker really is present on the persisted,
    # still-retrievable artifact (proving this test would have failed
    # loudly against the pre-fix implementation).
    assert any(_CANARY_MARKER in segment.text for segment in output.segments)

    service = GetHumanReviewPacket(
        retrieval_bundle.human_review_packets,
        analyst_bundle.analyst_outputs,
        analyst_bundle.verification_results,
    )
    packet, claims, citations, links, composition, availability = await service.execute(packet_id)

    assert composition is None
    assert availability == AnalystCompositionAvailability.AGENT_NARRATIVE_UNAVAILABLE
    serialized = packet.model_dump_json()
    for claim in claims:
        serialized += claim.model_dump_json()
    for citation in citations:
        serialized += citation.model_dump_json()
    for link in links:
        serialized += link.model_dump_json()
    assert _CANARY_MARKER not in serialized


# --- exhaustive allowlist classification, proven structurally --------------


async def test_every_verification_status_is_classified_by_an_explicit_allowlist() -> None:
    """Iterates every member of the closed, 3-member ``VerificationStatus``
    enum and proves each is classified correctly -- and additionally proves,
    by reading ``GetHumanReviewPacket._compose``'s own source (Task 10D.1
    extracted this eligibility check out of ``execute`` into this shared
    helper, so both ``execute`` and the new ``execute_for_assessment`` reuse
    the identical check rather than each needing its own), that the
    eligibility check is structured as an explicit allowlist-membership test
    (``status in <frozenset>``), never a blocklist (``!= FAILED``), so a
    hypothetical future ``VerificationStatus`` member would default to
    ineligible rather than accidentally eligible."""
    expected_eligible = {
        VerificationStatus.PASSED,
        VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES,
    }
    expected_ineligible = {VerificationStatus.FAILED}
    assert set(VerificationStatus) == expected_eligible | expected_ineligible

    for status in VerificationStatus:
        retrieval_bundle, packet_id = await _seed_packet()
        analyst_bundle = build_in_memory_analyst_repository_bundle()
        output = _make_output(packet_id=packet_id)
        await analyst_bundle.analyst_outputs.add(output)
        verification_result = _make_verification_result(
            output_id=output.output_id,
            overall_status=status,
            check_id=VerificationCheckId.PROVENANCE_PRESENCE,
        )
        await analyst_bundle.verification_results.add(verification_result)

        service = GetHumanReviewPacket(
            retrieval_bundle.human_review_packets,
            analyst_bundle.analyst_outputs,
            analyst_bundle.verification_results,
        )
        _packet, _claims, _citations, _links, composition, availability = await service.execute(
            packet_id
        )

        if status in expected_eligible:
            assert composition is not None, status
            assert availability == AnalystCompositionAvailability.AVAILABLE, status
        else:
            assert composition is None, status
            assert availability == AnalystCompositionAvailability.AGENT_NARRATIVE_UNAVAILABLE, (
                status
            )

    # Structural self-check: an explicit allowlist-membership test, never a
    # `!= VerificationStatus.FAILED` blocklist.
    from app.services import review_packet as review_packet_module

    source = inspect.getsource(review_packet_module.GetHumanReviewPacket._compose)
    assert "in _ELIGIBLE_VERIFICATION_STATUSES" in source
    assert "!= VerificationStatus.FAILED" not in source
    assert "!= _" not in source  # no blocklist-shaped inequality check at all
    assert isinstance(review_packet_module._ELIGIBLE_VERIFICATION_STATUSES, frozenset)
    assert expected_eligible == review_packet_module._ELIGIBLE_VERIFICATION_STATUSES
