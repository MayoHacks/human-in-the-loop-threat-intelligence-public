"""Transaction-boundary atomicity for ``AnalystPostgresUnitOfWork`` (Phase 6
Task 6D, ADR-0014 D7/D11).

Mirrors ``tests/db/test_claims_atomicity.py``'s/``test_transaction_atomicity.py``'s
exact pattern, applied to ``AnalystPostgresUnitOfWork``'s five-table write
sequence (``generation_attempts`` -> ``analyst_outputs`` ->
``analyst_narrative_segments`` -> ``verification_results`` ->
``verification_checks``, per ADR-0014 D7's pipeline-ordering/transaction-
boundary text). The in-memory adapter has no transaction concept to test
this against; this is Postgres-only.
"""

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.adapters.postgres.analyst_mappers import recompute_generation_attempt_checksum
from app.adapters.postgres.analyst_unit_of_work import AnalystPostgresUnitOfWork
from app.db.analyst_models import (
    analyst_narrative_segments,
    analyst_outputs,
    generation_attempts,
    verification_checks,
    verification_results,
)
from app.repositories.errors import DuplicateIdentifierError, RecordNotFoundError
from app.schemas.analyst import AttemptStatus, FailureCategory
from tests.db.conftest import MigratedDatabase
from tests.fixtures.analyst.db_seed import seed_human_review_packet
from tests.fixtures.analyst.persistence_fixtures import (
    make_generation_attempt,
    make_valid_analyst_output,
    make_valid_verification_result,
)
from tests.fixtures.analyst.verifier_fixtures import make_narrative_segment


async def _seed_packet_id(migrated_database: MigratedDatabase) -> object:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)
        await session.commit()
        return packet_id
    finally:
        await session.close()


async def test_full_five_row_write_commits_atomically(
    migrated_database: MigratedDatabase,
) -> None:
    packet_id = await _seed_packet_id(migrated_database)

    attempt = make_generation_attempt(attempt_id=uuid4(), human_review_packet_id=packet_id)
    output = make_valid_analyst_output(
        output_id=uuid4(),
        human_review_packet_id=packet_id,
        attempt_id=attempt.attempt_id,
        segments=(
            make_narrative_segment(segment_id=uuid4()),
            make_narrative_segment(
                segment_id=uuid4(), sequence_index=1, cited_citation_ids=()
            ),
        ),
    )
    verification_result = make_valid_verification_result(
        analyst_output=output, verification_id=uuid4()
    )
    attempt = attempt.model_copy(
        update={
            "analyst_output_id": output.output_id,
            "verification_id": verification_result.verification_id,
        }
    )
    attempt = attempt.model_copy(
        update={"checksum": recompute_generation_attempt_checksum(attempt)}
    )

    async with AnalystPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.generation_attempts.add(attempt)
        await bundle.analyst_outputs.add(output)
        await bundle.verification_results.add(verification_result)

    async with migrated_database.engine.connect() as connection:
        attempt_rows = (
            await connection.execute(
                select(generation_attempts).where(
                    generation_attempts.c.attempt_id == attempt.attempt_id
                )
            )
        ).all()
        assert len(attempt_rows) == 1

        output_rows = (
            await connection.execute(
                select(analyst_outputs).where(analyst_outputs.c.output_id == output.output_id)
            )
        ).all()
        assert len(output_rows) == 1

        segment_rows = (
            await connection.execute(
                select(analyst_narrative_segments).where(
                    analyst_narrative_segments.c.output_id == output.output_id
                )
            )
        ).all()
        assert len(segment_rows) == 2

        verification_rows = (
            await connection.execute(
                select(verification_results).where(
                    verification_results.c.verification_id
                    == verification_result.verification_id
                )
            )
        ).all()
        assert len(verification_rows) == 1

        check_rows = (
            await connection.execute(
                select(verification_checks).where(
                    verification_checks.c.verification_id
                    == verification_result.verification_id
                )
            )
        ).all()
        assert len(check_rows) == 19


async def test_mid_sequence_failure_leaves_no_partial_rows_from_same_block(
    migrated_database: MigratedDatabase,
) -> None:
    packet_id = await _seed_packet_id(migrated_database)

    attempt = make_generation_attempt(attempt_id=uuid4(), human_review_packet_id=packet_id)
    output = make_valid_analyst_output(
        output_id=uuid4(), human_review_packet_id=packet_id, attempt_id=attempt.attempt_id
    )

    with pytest.raises(DuplicateIdentifierError):
        async with AnalystPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.generation_attempts.add(attempt)
            await bundle.analyst_outputs.add(output)
            # Duplicate id on the last write of this block -- forces a
            # mid-sequence failure after two prior successful writes.
            await bundle.generation_attempts.add(attempt)

    async with migrated_database.engine.connect() as connection:
        attempt_rows = (
            await connection.execute(
                select(generation_attempts).where(
                    generation_attempts.c.attempt_id == attempt.attempt_id
                )
            )
        ).all()
        assert attempt_rows == []

        output_rows = (
            await connection.execute(
                select(analyst_outputs).where(analyst_outputs.c.output_id == output.output_id)
            )
        ).all()
        assert output_rows == []


async def test_one_row_only_failed_attempt_write_commits_standalone(
    migrated_database: MigratedDatabase,
) -> None:
    packet_id = await _seed_packet_id(migrated_database)
    attempt = make_generation_attempt(
        attempt_id=uuid4(),
        human_review_packet_id=packet_id,
        status=AttemptStatus.FAILED,
        failure_category=FailureCategory.PROVIDER_TIMEOUT,
        provider_model_id=None,
        prompt_id=None,
        prompt_version=None,
        analyst_output_id=None,
        verification_id=None,
    )

    async with AnalystPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.generation_attempts.add(attempt)

    async with AnalystPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        loaded = await bundle.generation_attempts.get(attempt.attempt_id)
        assert loaded == attempt
        with pytest.raises(RecordNotFoundError):
            await bundle.analyst_outputs.get(uuid4())
