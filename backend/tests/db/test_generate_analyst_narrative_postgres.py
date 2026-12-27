"""``GenerateAnalystNarrative`` against real PostgreSQL (Phase 6, Task 6E,
ADR-0014 D7/D11) -- Testcontainers, serial, mirrors
``tests/db/test_analyst_atomicity.py``'s own pattern applied to the real
service/agent rather than hand-built fixtures.
"""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.postgres.analyst_unit_of_work import AnalystPostgresUnitOfWork
from app.adapters.postgres.repositories import PostgresAuditRepository
from app.adapters.postgres.retrieval_repositories import (
    PostgresEvidenceBundleRepository,
    PostgresExplanationRepository,
    PostgresHumanReviewPacketRepository,
)
from app.analyst.errors import AnalystProviderRateLimitError
from app.analyst.interfaces import AnalystModelProvider
from app.analyst.providers.deterministic_template import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    DeterministicTemplateAnalystProvider,
)
from app.clock import FixedClock
from app.db.analyst_models import (
    analyst_narrative_segments,
    analyst_outputs,
    generation_attempts,
    verification_checks,
    verification_results,
)
from app.schemas.analyst import (
    AnalystGenerationRequest,
    AnalystGenerationResult,
    AttemptStatus,
    FailureCategory,
)
from app.services.analyst import GenerateAnalystNarrative, default_analyst_context_budget
from app.services.analyst_commands import GenerateAnalystNarrativeCommand
from tests.db.conftest import MigratedDatabase
from tests.fixtures.analyst.db_seed import seed_human_review_packet
from tests.unit.analyst.test_agent import FIXTURE_TIME, _SequentialIdFactory


async def _seed_packet_id(migrated_database: MigratedDatabase) -> UUID:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)
        await session.commit()
        return packet_id
    finally:
        await session.close()


def _build_service(
    migrated_database: MigratedDatabase,
    session: AsyncSession,
    *,
    provider_factory: Callable[[], AnalystModelProvider] | None = None,
    id_factory: Callable[[], UUID] | None = None,
) -> GenerateAnalystNarrative:
    return GenerateAnalystNarrative(
        human_review_packets=PostgresHumanReviewPacketRepository(session),
        explanations=PostgresExplanationRepository(session),
        evidence_bundles=PostgresEvidenceBundleRepository(session),
        repository_session_factory=lambda: AnalystPostgresUnitOfWork(
            migrated_database.session_factory
        ),
        audit=PostgresAuditRepository(session),
        clock=FixedClock(start=FIXTURE_TIME),
        id_factory=id_factory if id_factory is not None else _SequentialIdFactory(),
        provider_id=PROVIDER_ID,
        provider_adapter_version=PROVIDER_ADAPTER_VERSION,
        provider_factory=(
            provider_factory
            if provider_factory is not None
            else (lambda: DeterministicTemplateAnalystProvider())
        ),
        context_budget=default_analyst_context_budget(),
        prompt_id="analyst_v1",
        prompt_version="1.0",
    )


async def test_successful_generation_commits_five_rows_atomically(
    migrated_database: MigratedDatabase,
) -> None:
    packet_id = await _seed_packet_id(migrated_database)
    read_session = migrated_database.session_factory()
    try:
        await read_session.begin()
        service = _build_service(migrated_database, read_session)
        result = await service.execute(
            GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
        )
        await read_session.commit()
    finally:
        await read_session.close()

    assert result.attempt.status is AttemptStatus.SUCCEEDED
    assert result.output is not None
    assert result.verification is not None

    async with migrated_database.engine.connect() as connection:
        attempt_rows = (
            await connection.execute(
                select(generation_attempts).where(
                    generation_attempts.c.attempt_id == result.attempt.attempt_id
                )
            )
        ).all()
        assert len(attempt_rows) == 1

        output_rows = (
            await connection.execute(
                select(analyst_outputs).where(
                    analyst_outputs.c.output_id == result.output.output_id
                )
            )
        ).all()
        assert len(output_rows) == 1

        segment_rows = (
            await connection.execute(
                select(analyst_narrative_segments).where(
                    analyst_narrative_segments.c.output_id == result.output.output_id
                )
            )
        ).all()
        assert len(segment_rows) == len(result.output.segments)

        verification_rows = (
            await connection.execute(
                select(verification_results).where(
                    verification_results.c.verification_id == result.verification.verification_id
                )
            )
        ).all()
        assert len(verification_rows) == 1

        check_rows = (
            await connection.execute(
                select(verification_checks).where(
                    verification_checks.c.verification_id == result.verification.verification_id
                )
            )
        ).all()
        assert len(check_rows) == 19


async def test_failed_generation_commits_only_the_attempt_row(
    migrated_database: MigratedDatabase,
) -> None:
    packet_id = await _seed_packet_id(migrated_database)

    class _RateLimitedProvider:
        provider_id = "stub-provider"
        provider_adapter_version = "stub-provider-v1"

        async def generate_narrative(
            self, request: AnalystGenerationRequest
        ) -> AnalystGenerationResult:
            raise AnalystProviderRateLimitError("rate limited")

    read_session = migrated_database.session_factory()
    try:
        await read_session.begin()
        service = _build_service(
            migrated_database, read_session, provider_factory=lambda: _RateLimitedProvider()
        )
        result = await service.execute(
            GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
        )
        await read_session.commit()
    finally:
        await read_session.close()

    assert result.attempt.status is AttemptStatus.FAILED
    assert result.attempt.failure_category is FailureCategory.PROVIDER_RATE_LIMITED

    async with migrated_database.engine.connect() as connection:
        attempt_rows = (
            await connection.execute(
                select(generation_attempts).where(
                    generation_attempts.c.attempt_id == result.attempt.attempt_id
                )
            )
        ).all()
        assert len(attempt_rows) == 1

        output_rows = (await connection.execute(select(analyst_outputs))).all()
        assert output_rows == []
        verification_rows = (await connection.execute(select(verification_results))).all()
        assert verification_rows == []


async def test_mid_sequence_write_failure_leaves_no_partial_analyst_rows(
    migrated_database: MigratedDatabase,
) -> None:
    """A forced failure between writes (a pre-existing duplicate
    ``attempt_id`` collision) leaves no partial rows from that transaction --
    the same atomicity guarantee ``tests/db/test_analyst_atomicity.py``
    proves against hand-built fixtures, proven here against the real
    ``AnalystAgent``/``GenerateAnalystNarrative`` pipeline instead."""
    packet_id = await _seed_packet_id(migrated_database)
    fixed_id_factory = _SequentialIdFactory(start=1)

    # Pre-insert a real GenerationAttempt row using the exact same
    # attempt_id the service's own deterministic id_factory will mint next
    # (the first id it produces), forcing a DuplicateIdentifierError on the
    # service's own subsequent write.
    from tests.fixtures.analyst.persistence_fixtures import make_generation_attempt

    colliding_attempt = make_generation_attempt(
        attempt_id=fixed_id_factory(), human_review_packet_id=packet_id
    )
    async with AnalystPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.generation_attempts.add(colliding_attempt)

    read_session = migrated_database.session_factory()
    try:
        await read_session.begin()
        service = _build_service(
            migrated_database, read_session, id_factory=_SequentialIdFactory(start=1)
        )
        raised = False
        try:
            await service.execute(
                GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
            )
        except Exception:
            raised = True
        await read_session.commit()
    finally:
        await read_session.close()

    assert raised

    async with migrated_database.engine.connect() as connection:
        # Only the one pre-existing, deliberately-seeded row exists -- the
        # service's own attempted (colliding) write contributed nothing.
        attempt_rows = (
            await connection.execute(
                select(generation_attempts).where(
                    generation_attempts.c.human_review_packet_id == packet_id
                )
            )
        ).all()
        assert len(attempt_rows) == 1
        assert attempt_rows[0].attempt_id == colliding_attempt.attempt_id

        output_rows = (await connection.execute(select(analyst_outputs))).all()
        assert output_rows == []
