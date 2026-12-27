"""Load-time checksum tamper detection for the three Phase 6 Task 6D
Postgres analyst repositories (ADR-0014 D11).

``tests/contract/test_analyst_repository_contract.py`` already covers
write-time checksum verification (``add()`` rejects a mismatch *before* any
row is written -- see e.g.
``test_analyst_output_checksum_mismatch_rejected_before_write``). What this
module covers instead is the complementary *load-time* path: a row that was
written validly, then corrupted directly in Postgres afterward (bypassing
the repository layer entirely), must be rejected on the normal
``get()``/``get_for_output()`` load path by
``app.adapters.postgres.analyst_mappers``'s ``row_to_generation_attempt``/
``row_to_analyst_output``/``row_to_verification_result`` -- each of which
recomputes the canonical checksum over the loaded row and raises
``app.repositories.errors.ChecksumIntegrityError`` on a mismatch. This
module tests that already-existing load-side logic; it adds no new
production behaviour.

**Trigger-protected tables require a scoped bypass.** The ``e5a9c2d7f104``
migration installs a ``BEFORE UPDATE OR DELETE FOR EACH ROW`` append-only
trigger on ``generation_attempts``/``verification_results`` only (see
``tests/db/test_analyst_immutability.py``'s module docstring) -- a plain
``UPDATE`` against either table is rejected by that trigger before it ever
reaches load-time checksum validation. To reach the checksum-validation path
for those two tables, each corrupting test wraps its single-column
``UPDATE`` in ``ALTER TABLE ... DISABLE TRIGGER <row_trigger_name>`` /
``... ENABLE TRIGGER <row_trigger_name>`` on the same connection,
immediately before/after the ``UPDATE`` -- standard practice for testing
load-time integrity as defense-in-depth against a threat the append-only
trigger alone doesn't cover (e.g. a privileged actor or storage-level
tamper bypassing normal DML), never a weakening of the trigger itself.
``analyst_outputs`` carries no such trigger (confirmed by
``test_analyst_immutability.py``'s own negative-control test), so its
corrupting ``UPDATE`` needs no disable/enable wrap.

In every case the stored ``checksum`` column itself is left untouched --
the whole point is that it goes stale relative to the now-corrupted
payload, which is exactly what the load-time recompute-and-compare check
is meant to catch.
"""

from uuid import uuid4

import pytest
from sqlalchemy import text, update

from app.adapters.postgres.analyst_unit_of_work import AnalystPostgresUnitOfWork
from app.db.analyst_models import (
    analyst_outputs,
    generation_attempts,
    verification_results,
)
from app.repositories.errors import ChecksumIntegrityError
from tests.db.conftest import MigratedDatabase
from tests.fixtures.analyst.db_seed import seed_human_review_packet
from tests.fixtures.analyst.persistence_fixtures import (
    make_generation_attempt,
    make_valid_analyst_output,
    make_valid_verification_result,
)


async def _seed_packet_id(migrated_database: MigratedDatabase) -> object:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)
        await session.commit()
        return packet_id
    finally:
        await session.close()


async def test_generation_attempt_load_time_tamper_detected(
    migrated_database: MigratedDatabase,
) -> None:
    """A valid ``GenerationAttempt`` row, corrupted (``provider_id``) in
    Postgres directly after a valid write, is rejected by
    ``PostgresGenerationAttemptRepository.get`` with
    ``ChecksumIntegrityError``."""
    packet_id = await _seed_packet_id(migrated_database)
    attempt = make_generation_attempt(attempt_id=uuid4(), human_review_packet_id=packet_id)

    async with AnalystPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.generation_attempts.add(attempt)

    # Corrupt provider_id (checksum-covered, per
    # recompute_generation_attempt_checksum) directly in Postgres, bypassing
    # the append-only trigger via a scoped disable/enable wrap. checksum
    # column deliberately left untouched, so it goes stale.
    async with migrated_database.engine.connect() as conn:
        await conn.execute(
            text(
                "ALTER TABLE generation_attempts DISABLE TRIGGER "
                "generation_attempts_reject_update_delete"
            )
        )
        await conn.execute(
            update(generation_attempts)
            .where(generation_attempts.c.attempt_id == attempt.attempt_id)
            .values(provider_id="tampered-provider")
        )
        await conn.execute(
            text(
                "ALTER TABLE generation_attempts ENABLE TRIGGER "
                "generation_attempts_reject_update_delete"
            )
        )
        await conn.commit()

    async with AnalystPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(ChecksumIntegrityError):
            await bundle.generation_attempts.get(attempt.attempt_id)


async def test_analyst_output_load_time_tamper_detected(
    migrated_database: MigratedDatabase,
) -> None:
    """A valid ``AnalystOutput`` row, corrupted (``finish_reason``) in
    Postgres directly after a valid write, is rejected by
    ``PostgresAnalystOutputRepository.get`` with ``ChecksumIntegrityError``.
    ``analyst_outputs`` carries no append-only trigger (confirmed negative
    control in ``test_analyst_immutability.py``), so no disable/enable wrap
    is needed here -- a plain ``UPDATE`` reaches the row directly."""
    packet_id = await _seed_packet_id(migrated_database)
    attempt = make_generation_attempt(attempt_id=uuid4(), human_review_packet_id=packet_id)
    output = make_valid_analyst_output(
        output_id=uuid4(), human_review_packet_id=packet_id, attempt_id=attempt.attempt_id
    )

    async with AnalystPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.generation_attempts.add(attempt)
        await bundle.analyst_outputs.add(output)

    # Corrupt finish_reason (checksum-covered, per
    # recompute_analyst_output_checksum) directly in Postgres -- no trigger
    # on this table, so a plain UPDATE suffices. checksum column
    # deliberately left untouched.
    async with migrated_database.engine.connect() as conn:
        await conn.execute(
            update(analyst_outputs)
            .where(analyst_outputs.c.output_id == output.output_id)
            .values(finish_reason="tampered-finish-reason")
        )
        await conn.commit()

    async with AnalystPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(ChecksumIntegrityError):
            await bundle.analyst_outputs.get(output.output_id)


async def test_verification_result_load_time_tamper_detected(
    migrated_database: MigratedDatabase,
) -> None:
    """A valid ``VerificationResult`` row, corrupted (``verifier_version``)
    in Postgres directly after a valid write, is rejected by
    ``PostgresVerificationResultRepository.get_for_output`` with
    ``ChecksumIntegrityError``."""
    packet_id = await _seed_packet_id(migrated_database)
    attempt = make_generation_attempt(attempt_id=uuid4(), human_review_packet_id=packet_id)
    output = make_valid_analyst_output(
        output_id=uuid4(), human_review_packet_id=packet_id, attempt_id=attempt.attempt_id
    )
    verification_result = make_valid_verification_result(
        analyst_output=output, verification_id=uuid4()
    )

    async with AnalystPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.generation_attempts.add(attempt)
        await bundle.analyst_outputs.add(output)
        await bundle.verification_results.add(verification_result)

    # Corrupt verifier_version (checksum-covered, per
    # app.analyst.verifier.compute_verification_checksum) directly in
    # Postgres, bypassing the append-only trigger via a scoped
    # disable/enable wrap. checksum column deliberately left untouched.
    async with migrated_database.engine.connect() as conn:
        await conn.execute(
            text(
                "ALTER TABLE verification_results DISABLE TRIGGER "
                "verification_results_reject_update_delete"
            )
        )
        await conn.execute(
            update(verification_results)
            .where(
                verification_results.c.verification_id
                == verification_result.verification_id
            )
            .values(verifier_version="tampered-verifier-v1")
        )
        await conn.execute(
            text(
                "ALTER TABLE verification_results ENABLE TRIGGER "
                "verification_results_reject_update_delete"
            )
        )
        await conn.commit()

    async with AnalystPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(ChecksumIntegrityError):
            await bundle.verification_results.get_for_output(output.output_id)
