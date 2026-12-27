"""Repository-contract tests for the Phase 6 Task 6D
``AnalystRepositoryBundle`` (ADR-0014 D11), run against both the in-memory
and Postgres adapters via the pooled ``analyst_bundle`` fixture
(``tests/contract/conftest.py``), mirroring
``tests/contract/test_claims_repositories.py``'s/``test_retrieval_run_repositories.py``'s
established shared-test-across-adapters convention.

Every ``AnalystOutput``/``VerificationResult`` fixture built below first
writes its real parent row(s) (``analyst_outputs.attempt_id`` ->
``generation_attempts.attempt_id``, ``verification_results.analyst_output_id``
-> ``analyst_outputs.output_id``) through the bundle under test itself --
the Postgres adapter enforces both as real foreign keys, so a fixture that
merely referenced a plausible-looking id without a real parent row would
fail against Postgres while silently succeeding against the deliberately
FK-unaware in-memory adapter (see ``app.adapters.memory_analyst``'s module
docstring).

Foreign-key-violation ("wrong linkage") coverage lives in
``tests/db/test_analyst_migrations.py`` instead (a raw-insert-level test,
per this task's own instructions, since the in-memory adapter has no
foreign-key-equivalent enforcement to exercise symmetrically) -- this file
covers round-trip, ordering, duplicate-id, not-found, optionality, and
tampered-checksum-rejection coverage shared by both adapters.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.repositories.analyst_bundle import AnalystRepositoryBundle
from app.repositories.errors import (
    ChecksumIntegrityError,
    DuplicateIdentifierError,
    RecordNotFoundError,
)
from app.schemas.analyst import (
    AnalystOutput,
    AnalystSegmentKind,
    AttemptStatus,
    FailureCategory,
    GenerationAttempt,
)
from tests.contract.conftest import ANALYST_TEST_PACKET_ID
from tests.fixtures.analyst.persistence_fixtures import (
    make_generation_attempt,
    make_valid_analyst_output,
    make_valid_verification_result,
)
from tests.fixtures.analyst.verifier_fixtures import make_narrative_segment


async def _seed_attempt(
    analyst_bundle: AnalystRepositoryBundle, **overrides: object
) -> GenerationAttempt:
    defaults: dict[str, object] = {
        "attempt_id": uuid4(),
        "human_review_packet_id": ANALYST_TEST_PACKET_ID,
    }
    defaults.update(overrides)
    attempt = make_generation_attempt(**defaults)
    await analyst_bundle.generation_attempts.add(attempt)
    return attempt


async def _seed_output(
    analyst_bundle: AnalystRepositoryBundle, **overrides: object
) -> AnalystOutput:
    attempt_id = overrides.pop("attempt_id", None)
    if attempt_id is None:
        attempt = await _seed_attempt(analyst_bundle)
        attempt_id = attempt.attempt_id
    defaults: dict[str, object] = {
        "output_id": uuid4(),
        "human_review_packet_id": ANALYST_TEST_PACKET_ID,
        "attempt_id": attempt_id,
    }
    defaults.update(overrides)
    output = make_valid_analyst_output(**defaults)
    await analyst_bundle.analyst_outputs.add(output)
    return output


# --- GenerationAttemptRepository ---


async def test_generation_attempt_succeeded_round_trip(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    attempt = make_generation_attempt(
        attempt_id=uuid4(), human_review_packet_id=ANALYST_TEST_PACKET_ID
    )
    await analyst_bundle.generation_attempts.add(attempt)
    loaded = await analyst_bundle.generation_attempts.get(attempt.attempt_id)
    assert loaded == attempt


async def test_generation_attempt_failed_round_trip_every_optional_field_null(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    attempt = make_generation_attempt(
        attempt_id=uuid4(),
        human_review_packet_id=ANALYST_TEST_PACKET_ID,
        status=AttemptStatus.FAILED,
        failure_category=FailureCategory.CREDENTIAL_MISSING,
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
    await analyst_bundle.generation_attempts.add(attempt)
    loaded = await analyst_bundle.generation_attempts.get(attempt.attempt_id)
    assert loaded == attempt
    assert loaded.provider_model_id is None
    assert loaded.analyst_output_id is None
    assert loaded.verification_id is None


async def test_generation_attempt_duplicate_id_rejected(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    attempt = make_generation_attempt(
        attempt_id=uuid4(), human_review_packet_id=ANALYST_TEST_PACKET_ID
    )
    await analyst_bundle.generation_attempts.add(attempt)
    with pytest.raises(DuplicateIdentifierError):
        await analyst_bundle.generation_attempts.add(attempt)


async def test_generation_attempt_get_missing_raises_not_found(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await analyst_bundle.generation_attempts.get(uuid4())


async def test_generation_attempt_list_for_packet_ordered_and_empty(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    empty_packet_id = uuid4()
    assert await analyst_bundle.generation_attempts.list_for_packet(empty_packet_id) == []

    earlier = make_generation_attempt(
        attempt_id=uuid4(),
        human_review_packet_id=ANALYST_TEST_PACKET_ID,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    later = make_generation_attempt(
        attempt_id=uuid4(),
        human_review_packet_id=ANALYST_TEST_PACKET_ID,
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    await analyst_bundle.generation_attempts.add(later)
    await analyst_bundle.generation_attempts.add(earlier)

    ordered = await analyst_bundle.generation_attempts.list_for_packet(ANALYST_TEST_PACKET_ID)
    ordered_ids = [a.attempt_id for a in ordered]
    assert ordered_ids.index(earlier.attempt_id) < ordered_ids.index(later.attempt_id)


async def test_generation_attempt_provenance_and_disclosure_preserved(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    attempt = make_generation_attempt(
        attempt_id=uuid4(), human_review_packet_id=ANALYST_TEST_PACKET_ID
    )
    await analyst_bundle.generation_attempts.add(attempt)
    loaded = await analyst_bundle.generation_attempts.get(attempt.attempt_id)
    assert loaded.provenance == attempt.provenance
    assert loaded.disclosure == attempt.disclosure
    assert loaded.checksum == attempt.checksum


# --- AnalystOutputRepository ---


async def test_analyst_output_zero_segments_round_trip(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    output = await _seed_output(analyst_bundle, segments=())
    loaded = await analyst_bundle.analyst_outputs.get(output.output_id)
    assert loaded == output
    assert loaded.segments == ()


async def test_analyst_output_multi_segment_round_trip_preserves_order(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    segment_0 = make_narrative_segment(
        segment_id=uuid4(), sequence_index=0, segment_kind=AnalystSegmentKind.SUPPORTING_SYNTHESIS
    )
    segment_1 = make_narrative_segment(
        segment_id=uuid4(),
        sequence_index=1,
        segment_kind=AnalystSegmentKind.UNCERTAINTY_STATEMENT,
        cited_citation_ids=(),
    )
    output = await _seed_output(analyst_bundle, segments=(segment_0, segment_1))
    loaded = await analyst_bundle.analyst_outputs.get(output.output_id)
    assert [s.segment_id for s in loaded.segments] == [segment_0.segment_id, segment_1.segment_id]
    assert loaded == output


async def test_analyst_output_duplicate_id_rejected(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    output = await _seed_output(analyst_bundle)
    with pytest.raises(DuplicateIdentifierError):
        await analyst_bundle.analyst_outputs.add(output)


async def test_analyst_output_get_missing_raises_not_found(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await analyst_bundle.analyst_outputs.get(uuid4())


async def test_analyst_output_get_latest_for_packet_none_when_absent(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    assert await analyst_bundle.analyst_outputs.get_latest_for_packet(uuid4()) is None


async def test_analyst_output_get_latest_for_packet_returns_latest(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    earlier = await _seed_output(
        analyst_bundle,
        segments=(make_narrative_segment(segment_id=uuid4()),),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    later = await _seed_output(
        analyst_bundle,
        segments=(make_narrative_segment(segment_id=uuid4()),),
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    latest = await analyst_bundle.analyst_outputs.get_latest_for_packet(ANALYST_TEST_PACKET_ID)
    assert latest is not None
    assert latest.output_id == later.output_id
    assert earlier.output_id != later.output_id


async def test_analyst_output_checksum_mismatch_rejected_before_write(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    attempt = await _seed_attempt(analyst_bundle)
    output = make_valid_analyst_output(
        output_id=uuid4(),
        human_review_packet_id=ANALYST_TEST_PACKET_ID,
        attempt_id=attempt.attempt_id,
        checksum="f" * 64,
    )
    with pytest.raises(ChecksumIntegrityError):
        await analyst_bundle.analyst_outputs.add(output)
    with pytest.raises(RecordNotFoundError):
        await analyst_bundle.analyst_outputs.get(output.output_id)


# --- VerificationResultRepository ---


async def test_verification_result_round_trip_all_nineteen_checks_preserved_no_duplicates(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    output = await _seed_output(analyst_bundle)
    result = make_valid_verification_result(
        analyst_output=output, verification_id=uuid4()
    )
    await analyst_bundle.verification_results.add(result)
    loaded = await analyst_bundle.verification_results.get(result.verification_id)
    assert loaded == result
    assert len(loaded.checks) == 19
    assert [c.check_id for c in loaded.checks] == [c.check_id for c in result.checks]
    assert len({c.check_id for c in loaded.checks}) == 19


async def test_verification_result_duplicate_id_rejected(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    output = await _seed_output(analyst_bundle)
    result = make_valid_verification_result(
        analyst_output=output, verification_id=uuid4()
    )
    await analyst_bundle.verification_results.add(result)
    with pytest.raises(DuplicateIdentifierError):
        await analyst_bundle.verification_results.add(result)


async def test_verification_result_get_missing_raises_not_found(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await analyst_bundle.verification_results.get(uuid4())


async def test_verification_result_get_for_output_raises_not_found_when_absent(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await analyst_bundle.verification_results.get_for_output(uuid4())


async def test_verification_result_get_for_output_returns_result(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    output = await _seed_output(analyst_bundle)
    result = make_valid_verification_result(
        analyst_output=output, verification_id=uuid4()
    )
    await analyst_bundle.verification_results.add(result)
    loaded = await analyst_bundle.verification_results.get_for_output(result.analyst_output_id)
    assert loaded.verification_id == result.verification_id


async def test_verification_result_checksum_mismatch_rejected_before_write(
    analyst_bundle: AnalystRepositoryBundle,
) -> None:
    output = await _seed_output(analyst_bundle)
    result = make_valid_verification_result(
        analyst_output=output, verification_id=uuid4()
    )
    bad_result = result.model_copy(update={"checksum": "f" * 64})
    with pytest.raises(ChecksumIntegrityError):
        await analyst_bundle.verification_results.add(bad_result)
    with pytest.raises(RecordNotFoundError):
        await analyst_bundle.verification_results.get(bad_result.verification_id)
