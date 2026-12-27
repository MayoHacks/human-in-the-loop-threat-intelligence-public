"""Async repository Protocols for the five Phase 6 Task 6D tables
(ADR-0014 D11): ``generation_attempts``, ``analyst_outputs``,
``analyst_narrative_segments``, ``verification_results``,
``verification_checks``.

Sibling to ``app.repositories.retrieval_interfaces``, not a widening of it --
this module is never imported by, and never imports, that module (or
``app.repositories.interfaces``/``app.repositories.evaluation_interfaces``/
``app.repositories.training_interfaces``). Task 6D persists exactly the
Task 6A/6C schemas as-is (``app.schemas.analyst``); it mints no new domain
contract of its own.

Every method here is ``async def`` and speaks only in the frozen domain
types from ``app.schemas.analyst`` -- ``GenerationAttempt``, ``AnalystOutput``,
``VerificationResult`` (``AnalystNarrativeSegment``/``VerificationCheckResult``
travel only embedded inside their owning aggregate root, exactly mirroring
``ExplanationPacket``'s embedded-vs-separately-passed distinction already
established for this codebase -- see each Protocol's docstring below for
which shape applies to which aggregate). No adapter-specific type may ever
appear in one of these signatures.

Errors raised by every Protocol in this module are exactly
``app.repositories.errors.{RecordNotFoundError, DuplicateIdentifierError,
ChecksumIntegrityError}`` -- no new error class is introduced here. A
genuine Postgres foreign-key violation (e.g. an unknown
``human_review_packet_id`` on ``GenerationAttemptRepository.add``) is never
translated -- it propagates unchanged as ``sqlalchemy.exc.IntegrityError``,
exactly mirroring ``app.adapters.postgres.errors.translate_unique_violation``'s
existing, deliberately narrow scope (only a Postgres unique-violation,
SQLSTATE ``23505``, is translated to ``DuplicateIdentifierError``).

``ChecksumIntegrityError`` is raised for ``AnalystOutput``/``VerificationResult``
at both write time (the caller-supplied ``checksum`` disagrees with the
recomputed one, checked before any row is written) and load time (the
persisted row's recomputed checksum disagrees with its stored ``checksum``),
mirroring ``ExplanationRepository``'s identical write/load verification
discipline exactly. ``GenerationAttempt`` also carries a ``checksum`` field
and is verified the same way -- see
``app.adapters.postgres.analyst_mappers.recompute_generation_attempt_checksum``.

There is no ``UPDATE``/``DELETE`` method on any Protocol in this module --
append-only by construction (ADR-0014 D7's lifecycle table guarantees every
row is fully decided in memory before its single insert), matching every
prior Phase 5A aggregate's identical convention. ``generation_attempts``/
``verification_results`` additionally carry a database-level append-only
trigger (ADR-0014 D11, resolves test-auditor finding F-3) -- a genuine
database guarantee, not merely the absence of a repository method.
"""

from typing import Protocol
from uuid import UUID

from app.schemas.analyst import AnalystOutput, GenerationAttempt, VerificationResult


class GenerationAttemptRepository(Protocol):
    """Stores/loads ``GenerationAttempt`` records, addressed by
    ``attempt_id`` or queried by the ``human_review_packet_id`` they belong
    to (ADR-0014 D7/D11, Task 6D).

    ``add`` raises ``DuplicateIdentifierError`` if ``attempt.attempt_id`` is
    already present. Recomputes and compares ``attempt.checksum`` before
    writing (see ``app.adapters.postgres.analyst_mappers
    .recompute_generation_attempt_checksum``), raising
    ``ChecksumIntegrityError`` on mismatch before any row is written. A real
    Postgres foreign-key violation on ``human_review_packet_id`` (the one
    and only Phase 6 foreign key into a Phase 5A table, ADR-0014 D11's AR-1)
    propagates unchanged as ``sqlalchemy.exc.IntegrityError`` -- never
    translated, mirroring ``translate_unique_violation``'s deliberately
    narrow scope.

    ``get`` raises ``RecordNotFoundError`` if no attempt with the given id
    exists; it recomputes and compares the checksum on load, raising
    ``ChecksumIntegrityError`` on mismatch -- a corrupted record is never
    silently returned as valid.

    ``list_for_packet`` returns every attempt whose ``human_review_packet_id``
    matches, ordered by ``(created_at, attempt_id)`` ascending -- the
    explicit total order every adapter must produce, never insertion or
    adapter-native order. A packet id with no matching attempts returns an
    empty list; this is a query by foreign key, not a lookup by primary
    identifier, so it never raises ``RecordNotFoundError``.
    """

    async def add(self, attempt: GenerationAttempt) -> None: ...

    async def get(self, attempt_id: UUID) -> GenerationAttempt: ...

    async def list_for_packet(self, human_review_packet_id: UUID) -> list[GenerationAttempt]: ...


class AnalystOutputRepository(Protocol):
    """Stores/loads a complete ``AnalystOutput`` aggregate -- the output root
    plus its ordered ``segments`` -- addressed by ``output_id`` or queried by
    the ``human_review_packet_id`` it was generated for (ADR-0014 D6/D11,
    Task 6D).

    Unlike ``ExplanationRepository.add``/``HumanReviewPacketRepository.add``,
    ``add`` takes a **single** ``AnalystOutput`` argument -- ``output.segments``
    is already embedded on the domain object (Task 6A's schema shape), so
    there is no separately-passed child-collection parameter. Writes the
    ``analyst_outputs`` row plus one ``analyst_narrative_segments`` row per
    ``output.segments`` entry (each segment's own ``sequence_index`` is
    already present on the domain object -- no mapper-injected ordering
    counter is needed, unlike ``claims.stable_order``). Recomputes and
    compares ``output.checksum`` before writing (see
    ``app.adapters.postgres.analyst_mappers.recompute_analyst_output_checksum``),
    raising ``ChecksumIntegrityError`` on mismatch before any row is written.
    ``add`` raises ``DuplicateIdentifierError`` if ``output.output_id`` (or
    any segment's ``segment_id``) is already present.

    ``get`` raises ``RecordNotFoundError`` if no output with the given id
    exists; it reconstructs ``segments`` ordered by ``sequence_index`` and
    recomputes/compares the checksum on load, raising
    ``ChecksumIntegrityError`` on mismatch.

    ``get_latest_for_packet`` returns the most-recently-created
    ``AnalystOutput`` for the given ``human_review_packet_id`` (tie-broken by
    ``output_id`` ascending, mirroring
    ``HumanReviewPacketRepository.get_for_assessment``'s identical selection
    rule), or ``None`` if no output exists yet for that packet -- this is
    genuinely optional (never raises ``RecordNotFoundError``) since a packet
    legitimately has no analyst narrative yet; this is the read Task 6E's
    human-review composition uses.
    """

    async def add(self, output: AnalystOutput) -> None: ...

    async def get(self, output_id: UUID) -> AnalystOutput: ...

    async def get_latest_for_packet(
        self, human_review_packet_id: UUID
    ) -> AnalystOutput | None: ...


class VerificationResultRepository(Protocol):
    """Stores/loads a complete ``VerificationResult`` aggregate -- the
    result root plus its ordered ``checks`` -- addressed by
    ``verification_id`` or by the ``analyst_output_id`` it verifies
    (ADR-0014 D8/D11, Task 6D).

    ``add`` takes a single ``VerificationResult`` argument -- ``result.checks``
    is already embedded (Task 6A's schema shape). Writes the
    ``verification_results`` row plus one ``verification_checks`` row per
    ``result.checks`` entry, minting a synthetic per-row primary key at
    write time (``VerificationCheckResult`` itself carries no id, mirroring
    ``retrieval_results.retrieval_result_id``'s identical "minted at write
    time" precedent) and preserving canonical order via a ``sequence_index``
    column (the ``checks`` tuple carries no ordering field of its own).
    Recomputes and compares ``result.checksum`` using
    ``app.analyst.verifier.compute_verification_checksum`` (Task 6C's own
    algorithm, reused here rather than reimplemented -- see that module's
    docstring judgment-call note #4), raising ``ChecksumIntegrityError`` on
    mismatch before any row is written. ``add`` raises
    ``DuplicateIdentifierError`` if ``result.verification_id`` is already
    present.

    ``get`` raises ``RecordNotFoundError`` if no result with the given id
    exists; checks are reconstructed ordered by ``sequence_index`` and the
    checksum is re-verified on load, raising ``ChecksumIntegrityError`` on
    mismatch.

    ``get_for_output`` raises ``RecordNotFoundError`` if no
    ``VerificationResult`` exists for the given ``analyst_output_id`` --
    deliberately **not** optional, unlike
    ``AnalystOutputRepository.get_latest_for_packet``: per ADR-0014 D7's
    lifecycle table, a ``VerificationResult`` always exists whenever an
    ``AnalystOutput`` was persisted at all (verification runs in the same
    transaction as output hydration, on every path that produces an
    ``AnalystOutput`` row), so a missing result for an existing output would
    itself be a data-integrity defect, not a legitimate "not yet generated"
    state the way an absent ``AnalystOutput`` is for a packet.
    """

    async def add(self, result: VerificationResult) -> None: ...

    async def get(self, verification_id: UUID) -> VerificationResult: ...

    async def get_for_output(self, analyst_output_id: UUID) -> VerificationResult: ...
