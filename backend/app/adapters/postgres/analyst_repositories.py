"""PostgreSQL-backed repository adapters for the five Phase 6 Task 6D
tables (ADR-0014 D11).

Sibling to ``app.adapters.postgres.retrieval_repositories``, not a
modification of it: each class here implements one Protocol from
``app.repositories.analyst_interfaces`` -- see that module's docstrings for
the full behaviour contract (ordering rules, which methods raise
``RecordNotFoundError``/``DuplicateIdentifierError``/``ChecksumIntegrityError``
versus return an empty list/``None``) -- this module only supplies the
Postgres mechanics for that already-documented contract, never re-deriving
it.

Every instance is constructed around one shared ``AsyncSession``. No method
here ever calls ``session.commit()`` or ``session.rollback()``: that is
exclusively ``app.adapters.postgres.analyst_unit_of_work
.AnalystPostgresUnitOfWork``'s responsibility.

A real Postgres foreign-key violation (e.g. an unknown
``human_review_packet_id`` on ``PostgresGenerationAttemptRepository.add``)
is never translated by this module -- it propagates unchanged as
``sqlalchemy.exc.IntegrityError``, via ``translate_unique_violation``'s
deliberately narrow scope (only a unique-violation, SQLSTATE ``23505``, is
translated to ``DuplicateIdentifierError``; every other ``IntegrityError``
propagates unchanged).
"""

from uuid import UUID

from sqlalchemy import RowMapping, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.postgres.analyst_mappers import (
    analyst_narrative_segment_to_row,
    analyst_output_to_row,
    generation_attempt_to_row,
    recompute_analyst_output_checksum,
    recompute_generation_attempt_checksum,
    row_to_analyst_narrative_segment,
    row_to_analyst_output,
    row_to_generation_attempt,
    row_to_verification_check_result,
    row_to_verification_result,
    verification_check_result_to_row,
    verification_result_to_row,
)
from app.adapters.postgres.errors import translate_unique_violation
from app.analyst.verifier import compute_verification_checksum
from app.db.analyst_models import (
    analyst_narrative_segments,
    analyst_outputs,
    generation_attempts,
    verification_checks,
    verification_results,
)
from app.repositories.errors import ChecksumIntegrityError, RecordNotFoundError
from app.schemas.analyst import AnalystOutput, GenerationAttempt, VerificationResult


class PostgresGenerationAttemptRepository:
    """Postgres ``GenerationAttemptRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour, including
    write-time checksum verification and the deliberately-unhandled
    ``human_review_packet_id`` foreign-key violation)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, attempt: GenerationAttempt) -> None:
        recomputed = recompute_generation_attempt_checksum(attempt)
        if recomputed != attempt.checksum:
            raise ChecksumIntegrityError(
                f"GenerationAttempt {attempt.attempt_id} supplied checksum "
                f"{attempt.checksum!r} does not match recomputed checksum {recomputed!r}."
            )
        message = f"GenerationAttempt {attempt.attempt_id} already exists."
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(generation_attempts).values(**generation_attempt_to_row(attempt))
            )

    async def get(self, attempt_id: UUID) -> GenerationAttempt:
        stmt = select(generation_attempts).where(generation_attempts.c.attempt_id == attempt_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"GenerationAttempt {attempt_id} not found.")
        return row_to_generation_attempt(row)

    async def list_for_packet(self, human_review_packet_id: UUID) -> list[GenerationAttempt]:
        stmt = (
            select(generation_attempts)
            .where(generation_attempts.c.human_review_packet_id == human_review_packet_id)
            .order_by(generation_attempts.c.created_at, generation_attempts.c.attempt_id)
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_generation_attempt(row) for row in rows]


class PostgresAnalystOutputRepository:
    """Postgres ``AnalystOutputRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour, including ``add``'s
    checksum-then-write order and ``get_latest_for_packet``'s optionality)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, output: AnalystOutput) -> None:
        recomputed = recompute_analyst_output_checksum(output)
        if recomputed != output.checksum:
            raise ChecksumIntegrityError(
                f"AnalystOutput {output.output_id} supplied checksum {output.checksum!r} "
                f"does not match recomputed checksum {recomputed!r}."
            )
        output_message = f"AnalystOutput {output.output_id} already exists."
        async with translate_unique_violation(output_message):
            await self._session.execute(
                insert(analyst_outputs).values(**analyst_output_to_row(output))
            )
        if output.segments:
            segments_message = (
                f"AnalystNarrativeSegment(s) for output_id {output.output_id} already exist."
            )
            async with translate_unique_violation(segments_message):
                await self._session.execute(
                    insert(analyst_narrative_segments).values(
                        [
                            analyst_narrative_segment_to_row(
                                segment, output_id=output.output_id
                            )
                            for segment in output.segments
                        ]
                    )
                )

    async def get(self, output_id: UUID) -> AnalystOutput:
        stmt = select(analyst_outputs).where(analyst_outputs.c.output_id == output_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"AnalystOutput {output_id} not found.")
        return await self._load(row)

    async def get_latest_for_packet(
        self, human_review_packet_id: UUID
    ) -> AnalystOutput | None:
        # Genuinely optional -- a packet legitimately has no analyst
        # narrative yet. The most recently created row wins, tie-broken by
        # output_id ascending, mirroring
        # PostgresHumanReviewPacketRepository.get_for_assessment's identical
        # selection rule.
        stmt = (
            select(analyst_outputs)
            .where(analyst_outputs.c.human_review_packet_id == human_review_packet_id)
            .order_by(
                analyst_outputs.c.created_at.desc(),
                analyst_outputs.c.output_id.asc(),
            )
            .limit(1)
        )
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            return None
        return await self._load(row)

    async def _load(self, row: RowMapping) -> AnalystOutput:
        segment_rows_stmt = (
            select(analyst_narrative_segments)
            .where(analyst_narrative_segments.c.output_id == row["output_id"])
            .order_by(analyst_narrative_segments.c.sequence_index)
        )
        segment_rows = (await self._session.execute(segment_rows_stmt)).mappings().all()
        segments = [row_to_analyst_narrative_segment(r) for r in segment_rows]
        return row_to_analyst_output(row, segments)


class PostgresVerificationResultRepository:
    """Postgres ``VerificationResultRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour, including
    ``add``'s checksum-then-write order and ``get_for_output``'s
    non-optionality)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, result: VerificationResult) -> None:
        recomputed = compute_verification_checksum(
            verification_id=result.verification_id,
            analyst_output_id=result.analyst_output_id,
            verifier_version=result.verifier_version,
            checks=result.checks,
            overall_status=result.overall_status,
        )
        if recomputed != result.checksum:
            raise ChecksumIntegrityError(
                f"VerificationResult {result.verification_id} supplied checksum "
                f"{result.checksum!r} does not match recomputed checksum {recomputed!r}."
            )
        result_message = f"VerificationResult {result.verification_id} already exists."
        async with translate_unique_violation(result_message):
            await self._session.execute(
                insert(verification_results).values(**verification_result_to_row(result))
            )
        if result.checks:
            checks_message = (
                f"VerificationCheckResult(s) for verification_id {result.verification_id} "
                "already exist."
            )
            async with translate_unique_violation(checks_message):
                await self._session.execute(
                    insert(verification_checks).values(
                        [
                            verification_check_result_to_row(
                                check,
                                verification_id=result.verification_id,
                                sequence_index=index,
                            )
                            for index, check in enumerate(result.checks)
                        ]
                    )
                )

    async def get(self, verification_id: UUID) -> VerificationResult:
        stmt = select(verification_results).where(
            verification_results.c.verification_id == verification_id
        )
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"VerificationResult {verification_id} not found.")
        return await self._load(row)

    async def get_for_output(self, analyst_output_id: UUID) -> VerificationResult:
        # Non-optional: per ADR-0014 D7's lifecycle table, a
        # VerificationResult always exists whenever an AnalystOutput was
        # persisted at all -- see the Protocol docstring for the full
        # reasoning (contrast with AnalystOutputRepository
        # .get_latest_for_packet's genuine optionality).
        stmt = select(verification_results).where(
            verification_results.c.analyst_output_id == analyst_output_id
        )
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(
                f"VerificationResult for AnalystOutput {analyst_output_id} not found."
            )
        return await self._load(row)

    async def _load(self, row: RowMapping) -> VerificationResult:
        check_rows_stmt = (
            select(verification_checks)
            .where(verification_checks.c.verification_id == row["verification_id"])
            .order_by(verification_checks.c.sequence_index)
        )
        check_rows = (await self._session.execute(check_rows_stmt)).mappings().all()
        checks = [row_to_verification_check_result(r) for r in check_rows]
        return row_to_verification_result(row, checks)
