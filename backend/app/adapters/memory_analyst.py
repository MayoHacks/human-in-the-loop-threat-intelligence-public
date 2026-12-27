"""Async in-memory repository adapters for the five Phase 6 Task 6D tables
(ADR-0014 D11).

Sibling to ``app.adapters.memory_retrieval``, not a modification of it: each
class here implements one Protocol from ``app.repositories.analyst_interfaces``
using the exact same conventions as that module's classes -- plain
in-process ``dict``-backed storage, no I/O, deep-copy on every write and
read (returned-object isolation), and sequential-only execution (no
operation here runs concurrently with another).

Every checksum-recompute function this module calls
(``recompute_generation_attempt_checksum``/``recompute_analyst_output_checksum``
from ``app.adapters.postgres.analyst_mappers``,
``compute_verification_checksum`` from ``app.analyst.verifier``) is
imported and reused, never reimplemented, so adapter parity (in-memory vs.
Postgres) is guaranteed by construction -- exactly mirroring
``app.adapters.memory_retrieval``'s identical "reuse, don't reimplement"
discipline. Neither imported module has any SQLAlchemy-session coupling
(``app.adapters.postgres.analyst_mappers`` has no ``AsyncSession`` usage of
its own -- only the type-only ``RowMapping`` import already present in the
Postgres retrieval mapper this module's sibling already tolerates), so this
import does not pull a live database dependency into this module's actual
runtime behaviour.

This adapter deliberately performs **no** foreign-key-equivalent ownership
simulation (unlike ``InMemoryHumanReviewPacketRepository``'s
``_verify_ownership``) -- Task 6D's scope authorizes checksum verification
and duplicate-id rejection only; a genuine foreign-key violation (e.g. an
unknown ``human_review_packet_id``) is exercised only against the Postgres
adapter, via a raw-insert test, per this task's own test-matrix instructions.
"""

from dataclasses import dataclass
from uuid import UUID

from app.adapters.postgres.analyst_mappers import (
    recompute_analyst_output_checksum,
    recompute_generation_attempt_checksum,
)
from app.analyst.verifier import compute_verification_checksum
from app.repositories.errors import (
    ChecksumIntegrityError,
    DuplicateIdentifierError,
    RecordNotFoundError,
)
from app.schemas.analyst import AnalystOutput, GenerationAttempt, VerificationResult


class InMemoryGenerationAttemptRepository:
    """In-memory ``GenerationAttemptRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour)."""

    def __init__(self) -> None:
        self._attempts: dict[UUID, GenerationAttempt] = {}

    async def add(self, attempt: GenerationAttempt) -> None:
        recomputed = recompute_generation_attempt_checksum(attempt)
        if recomputed != attempt.checksum:
            raise ChecksumIntegrityError(
                f"GenerationAttempt {attempt.attempt_id} supplied checksum "
                f"{attempt.checksum!r} does not match recomputed checksum {recomputed!r}."
            )
        if attempt.attempt_id in self._attempts:
            raise DuplicateIdentifierError(
                f"GenerationAttempt {attempt.attempt_id} already exists."
            )
        self._attempts[attempt.attempt_id] = attempt.model_copy(deep=True)

    async def get(self, attempt_id: UUID) -> GenerationAttempt:
        try:
            stored = self._attempts[attempt_id]
        except KeyError:
            raise RecordNotFoundError(f"GenerationAttempt {attempt_id} not found.") from None
        return self._verify_and_copy(stored)

    async def list_for_packet(self, human_review_packet_id: UUID) -> list[GenerationAttempt]:
        matches = [
            attempt
            for attempt in self._attempts.values()
            if attempt.human_review_packet_id == human_review_packet_id
        ]
        matches.sort(key=lambda attempt: (attempt.created_at, str(attempt.attempt_id)))
        return [self._verify_and_copy(attempt) for attempt in matches]

    @staticmethod
    def _verify_and_copy(stored: GenerationAttempt) -> GenerationAttempt:
        recomputed = recompute_generation_attempt_checksum(stored)
        if recomputed != stored.checksum:
            raise ChecksumIntegrityError(
                f"GenerationAttempt {stored.attempt_id} stored checksum {stored.checksum!r} "
                f"does not match recomputed checksum {recomputed!r}."
            )
        return stored.model_copy(deep=True)


class InMemoryAnalystOutputRepository:
    """In-memory ``AnalystOutputRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour, including
    ``get_latest_for_packet``'s genuine optionality)."""

    def __init__(self) -> None:
        self._outputs: dict[UUID, AnalystOutput] = {}

    async def add(self, output: AnalystOutput) -> None:
        recomputed = recompute_analyst_output_checksum(output)
        if recomputed != output.checksum:
            raise ChecksumIntegrityError(
                f"AnalystOutput {output.output_id} supplied checksum {output.checksum!r} "
                f"does not match recomputed checksum {recomputed!r}."
            )
        if output.output_id in self._outputs:
            raise DuplicateIdentifierError(f"AnalystOutput {output.output_id} already exists.")
        existing_segment_ids = {
            segment.segment_id
            for stored in self._outputs.values()
            for segment in stored.segments
        }
        duplicate_segment_ids = {
            segment.segment_id
            for segment in output.segments
            if segment.segment_id in existing_segment_ids
        }
        if duplicate_segment_ids:
            raise DuplicateIdentifierError(
                f"AnalystNarrativeSegment id(s) {sorted(duplicate_segment_ids, key=str)} "
                "already exist."
            )
        self._outputs[output.output_id] = output.model_copy(deep=True)

    async def get(self, output_id: UUID) -> AnalystOutput:
        try:
            stored = self._outputs[output_id]
        except KeyError:
            raise RecordNotFoundError(f"AnalystOutput {output_id} not found.") from None
        return self._verify_and_copy(stored)

    async def get_latest_for_packet(
        self, human_review_packet_id: UUID
    ) -> AnalystOutput | None:
        matches = [
            stored
            for stored in self._outputs.values()
            if stored.human_review_packet_id == human_review_packet_id
        ]
        if not matches:
            return None
        # Two stable sorts achieve a mixed-direction multi-key sort,
        # mirroring InMemoryHumanReviewPacketRepository.get_for_assessment's
        # identical technique: output_id-ascending pass first, so ties from
        # the created_at-descending pass preserve ascending output_id order.
        matches.sort(key=lambda stored: str(stored.output_id))
        matches.sort(key=lambda stored: stored.created_at, reverse=True)
        return self._verify_and_copy(matches[0])

    @staticmethod
    def _verify_and_copy(stored: AnalystOutput) -> AnalystOutput:
        recomputed = recompute_analyst_output_checksum(stored)
        if recomputed != stored.checksum:
            raise ChecksumIntegrityError(
                f"AnalystOutput {stored.output_id} stored checksum {stored.checksum!r} does "
                f"not match recomputed checksum {recomputed!r}."
            )
        return stored.model_copy(deep=True)


class InMemoryVerificationResultRepository:
    """In-memory ``VerificationResultRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour, including
    ``get_for_output``'s non-optionality)."""

    def __init__(self) -> None:
        self._results: dict[UUID, VerificationResult] = {}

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
        if result.verification_id in self._results:
            raise DuplicateIdentifierError(
                f"VerificationResult {result.verification_id} already exists."
            )
        self._results[result.verification_id] = result.model_copy(deep=True)

    async def get(self, verification_id: UUID) -> VerificationResult:
        try:
            stored = self._results[verification_id]
        except KeyError:
            raise RecordNotFoundError(
                f"VerificationResult {verification_id} not found."
            ) from None
        return self._verify_and_copy(stored)

    async def get_for_output(self, analyst_output_id: UUID) -> VerificationResult:
        for stored in self._results.values():
            if stored.analyst_output_id == analyst_output_id:
                return self._verify_and_copy(stored)
        raise RecordNotFoundError(
            f"VerificationResult for AnalystOutput {analyst_output_id} not found."
        )

    @staticmethod
    def _verify_and_copy(stored: VerificationResult) -> VerificationResult:
        recomputed = compute_verification_checksum(
            verification_id=stored.verification_id,
            analyst_output_id=stored.analyst_output_id,
            verifier_version=stored.verifier_version,
            checks=stored.checks,
            overall_status=stored.overall_status,
        )
        if recomputed != stored.checksum:
            raise ChecksumIntegrityError(
                f"VerificationResult {stored.verification_id} stored checksum "
                f"{stored.checksum!r} does not match recomputed checksum {recomputed!r}."
            )
        return stored.model_copy(deep=True)


@dataclass(frozen=True)
class InMemoryAnalystRepositoryBundle:
    """One instance of each in-memory Task 6D repository.

    Deliberately not a module-level singleton -- construct a fresh bundle
    via ``build_in_memory_analyst_repository_bundle`` per isolated unit of
    work (e.g. once per test), so no two callers can observe each other's
    writes through shared storage.
    """

    generation_attempts: InMemoryGenerationAttemptRepository
    analyst_outputs: InMemoryAnalystOutputRepository
    verification_results: InMemoryVerificationResultRepository


def build_in_memory_analyst_repository_bundle() -> InMemoryAnalystRepositoryBundle:
    """Construct a fresh ``InMemoryAnalystRepositoryBundle`` with
    independent, empty storage in every repository. Call this once per
    isolated unit of work rather than sharing one bundle across callers that
    must not see each other's writes."""
    return InMemoryAnalystRepositoryBundle(
        generation_attempts=InMemoryGenerationAttemptRepository(),
        analyst_outputs=InMemoryAnalystOutputRepository(),
        verification_results=InMemoryVerificationResultRepository(),
    )
