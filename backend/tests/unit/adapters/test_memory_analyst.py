"""Unit tests for the in-memory Phase 6 Task 6D repository adapters
(``app.adapters.memory_analyst``, ADR-0014 D11).

Mirrors ``tests/db``/``tests/contract`` conventions applied directly against
the in-memory adapter -- round-trip, ordering, ``DuplicateIdentifierError``,
``RecordNotFoundError``, and tampered-checksum-rejection coverage, per this
task's own test-matrix instructions.
"""

from uuid import uuid4

import pytest

from app.adapters.memory_analyst import (
    InMemoryAnalystRepositoryBundle,
    build_in_memory_analyst_repository_bundle,
)
from app.repositories.errors import (
    ChecksumIntegrityError,
    DuplicateIdentifierError,
    RecordNotFoundError,
)
from app.schemas.analyst import AnalystSegmentKind, AttemptStatus, FailureCategory
from tests.fixtures.analyst.persistence_fixtures import (
    make_generation_attempt,
    make_valid_analyst_output,
    make_valid_verification_result,
)
from tests.fixtures.analyst.verifier_fixtures import make_narrative_segment


def make_bundle() -> InMemoryAnalystRepositoryBundle:
    return build_in_memory_analyst_repository_bundle()


# --- GenerationAttemptRepository ---


async def test_generation_attempt_succeeded_round_trip() -> None:
    bundle = make_bundle()
    attempt = make_generation_attempt()
    await bundle.generation_attempts.add(attempt)
    loaded = await bundle.generation_attempts.get(attempt.attempt_id)
    assert loaded == attempt


async def test_generation_attempt_failed_round_trip_every_optional_field_null() -> None:
    bundle = make_bundle()
    attempt = make_generation_attempt(
        status=AttemptStatus.FAILED,
        failure_category=FailureCategory.PROVIDER_TIMEOUT,
        provider_model_id=None,
        prompt_id=None,
        prompt_version=None,
        provider_request_id=None,
        token_usage_prompt=None,
        token_usage_completion=None,
        latency_ms=None,
        analyst_output_id=None,
        verification_id=None,
    )
    await bundle.generation_attempts.add(attempt)
    loaded = await bundle.generation_attempts.get(attempt.attempt_id)
    assert loaded == attempt
    assert loaded.status == AttemptStatus.FAILED
    assert loaded.analyst_output_id is None
    assert loaded.verification_id is None


async def test_generation_attempt_duplicate_id_rejected() -> None:
    bundle = make_bundle()
    attempt = make_generation_attempt()
    await bundle.generation_attempts.add(attempt)
    with pytest.raises(DuplicateIdentifierError):
        await bundle.generation_attempts.add(attempt)


async def test_generation_attempt_get_missing_raises_not_found() -> None:
    bundle = make_bundle()
    with pytest.raises(RecordNotFoundError):
        await bundle.generation_attempts.get(uuid4())


async def test_generation_attempt_list_for_packet_ordered_and_empty() -> None:
    bundle = make_bundle()
    packet_id = uuid4()
    assert await bundle.generation_attempts.list_for_packet(packet_id) == []

    from datetime import UTC, datetime

    earlier = make_generation_attempt(
        attempt_id=uuid4(),
        human_review_packet_id=packet_id,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    later = make_generation_attempt(
        attempt_id=uuid4(),
        human_review_packet_id=packet_id,
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    await bundle.generation_attempts.add(later)
    await bundle.generation_attempts.add(earlier)

    ordered = await bundle.generation_attempts.list_for_packet(packet_id)
    assert [a.attempt_id for a in ordered] == [earlier.attempt_id, later.attempt_id]


async def test_generation_attempt_tampered_checksum_rejected_on_load() -> None:
    bundle = make_bundle()
    attempt = make_generation_attempt()
    await bundle.generation_attempts.add(attempt)
    bundle.generation_attempts._attempts[attempt.attempt_id] = attempt.model_copy(
        update={"provider_model_id": "tampered-model-id"}
    )
    with pytest.raises(ChecksumIntegrityError):
        await bundle.generation_attempts.get(attempt.attempt_id)


# --- AnalystOutputRepository ---


async def test_analyst_output_zero_segments_round_trip() -> None:
    bundle = make_bundle()
    output = make_valid_analyst_output(output_id=uuid4(), segments=())
    await bundle.analyst_outputs.add(output)
    loaded = await bundle.analyst_outputs.get(output.output_id)
    assert loaded == output
    assert loaded.segments == ()


async def test_analyst_output_multi_segment_round_trip_preserves_order() -> None:
    bundle = make_bundle()
    segment_0 = make_narrative_segment(
        segment_id=uuid4(),
        sequence_index=0,
        segment_kind=AnalystSegmentKind.SUPPORTING_SYNTHESIS,
    )
    segment_1 = make_narrative_segment(
        segment_id=uuid4(),
        sequence_index=1,
        segment_kind=AnalystSegmentKind.UNCERTAINTY_STATEMENT,
        cited_citation_ids=(),
    )
    output = make_valid_analyst_output(output_id=uuid4(), segments=(segment_0, segment_1))
    await bundle.analyst_outputs.add(output)
    loaded = await bundle.analyst_outputs.get(output.output_id)
    assert [s.segment_id for s in loaded.segments] == [segment_0.segment_id, segment_1.segment_id]
    assert loaded == output


async def test_analyst_output_duplicate_id_rejected() -> None:
    bundle = make_bundle()
    output = make_valid_analyst_output(output_id=uuid4())
    await bundle.analyst_outputs.add(output)
    with pytest.raises(DuplicateIdentifierError):
        await bundle.analyst_outputs.add(output)


async def test_analyst_output_get_missing_raises_not_found() -> None:
    bundle = make_bundle()
    with pytest.raises(RecordNotFoundError):
        await bundle.analyst_outputs.get(uuid4())


async def test_analyst_output_get_latest_for_packet_none_when_absent() -> None:
    bundle = make_bundle()
    assert await bundle.analyst_outputs.get_latest_for_packet(uuid4()) is None


async def test_analyst_output_get_latest_for_packet_returns_most_recent() -> None:
    bundle = make_bundle()
    packet_id = uuid4()
    from datetime import UTC, datetime

    earlier = make_valid_analyst_output(
        output_id=uuid4(),
        human_review_packet_id=packet_id,
        attempt_id=uuid4(),
        segments=(make_narrative_segment(segment_id=uuid4()),),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    later = make_valid_analyst_output(
        output_id=uuid4(),
        human_review_packet_id=packet_id,
        attempt_id=uuid4(),
        segments=(make_narrative_segment(segment_id=uuid4()),),
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    await bundle.analyst_outputs.add(earlier)
    await bundle.analyst_outputs.add(later)
    latest = await bundle.analyst_outputs.get_latest_for_packet(packet_id)
    assert latest is not None
    assert latest.output_id == later.output_id


async def test_analyst_output_tampered_checksum_rejected_on_load() -> None:
    bundle = make_bundle()
    output = make_valid_analyst_output(output_id=uuid4())
    await bundle.analyst_outputs.add(output)
    bundle.analyst_outputs._outputs[output.output_id] = output.model_copy(
        update={"should_abstain": not output.should_abstain}
    )
    with pytest.raises(ChecksumIntegrityError):
        await bundle.analyst_outputs.get(output.output_id)


# --- VerificationResultRepository ---


async def test_verification_result_round_trip_preserves_all_checks_in_order() -> None:
    bundle = make_bundle()
    result = make_valid_verification_result()
    await bundle.verification_results.add(result)
    loaded = await bundle.verification_results.get(result.verification_id)
    assert loaded == result
    assert len(loaded.checks) == 19
    assert [c.check_id for c in loaded.checks] == [c.check_id for c in result.checks]
    assert len({c.check_id for c in loaded.checks}) == 19


async def test_verification_result_duplicate_id_rejected() -> None:
    bundle = make_bundle()
    result = make_valid_verification_result()
    await bundle.verification_results.add(result)
    with pytest.raises(DuplicateIdentifierError):
        await bundle.verification_results.add(result)


async def test_verification_result_get_missing_raises_not_found() -> None:
    bundle = make_bundle()
    with pytest.raises(RecordNotFoundError):
        await bundle.verification_results.get(uuid4())


async def test_verification_result_get_for_output_raises_not_found_when_absent() -> None:
    bundle = make_bundle()
    with pytest.raises(RecordNotFoundError):
        await bundle.verification_results.get_for_output(uuid4())


async def test_verification_result_get_for_output_returns_result() -> None:
    bundle = make_bundle()
    result = make_valid_verification_result()
    await bundle.verification_results.add(result)
    loaded = await bundle.verification_results.get_for_output(result.analyst_output_id)
    assert loaded.verification_id == result.verification_id


async def test_verification_result_tampered_checksum_rejected_on_load() -> None:
    bundle = make_bundle()
    result = make_valid_verification_result()
    await bundle.verification_results.add(result)
    bundle.verification_results._results[result.verification_id] = result.model_copy(
        update={"overall_status": result.overall_status}
    ).model_copy(update={"verifier_version": "tampered-version"})
    with pytest.raises(ChecksumIntegrityError):
        await bundle.verification_results.get(result.verification_id)


async def test_verification_result_provenance_and_metadata_preserved() -> None:
    bundle = make_bundle()
    result = make_valid_verification_result()
    await bundle.verification_results.add(result)
    loaded = await bundle.verification_results.get(result.verification_id)
    assert loaded.provenance == result.provenance
    assert loaded.disclosure == result.disclosure
    assert loaded.checksum == result.checksum
