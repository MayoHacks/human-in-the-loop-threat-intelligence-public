"""Async in-memory repository adapters for the three Task 5A-2A
evidence-corpus tables, widened in Task 5A-2B to also cover the four
retrieval-run/evidence-bundle tables (ADR-0013).

Sibling to ``app.adapters.memory`` and ``app.adapters.memory_evaluation``,
not a modification of either: each class here implements one Protocol from
``app.repositories.retrieval_interfaces`` using the exact same conventions
as those modules' classes -- plain in-process ``dict``-backed storage, no
I/O, deep-copy on every write and read (returned-object isolation), and
sequential-only execution (no operation here runs concurrently with
another).

``add_many`` on ``InMemoryEvidenceDocumentRepository`` and
``InMemoryEvidenceChunkRepository`` is all-or-nothing: every record's content
checksum is recomputed and compared against its stored ``content_checksum``
*before* anything is written, then every id in the batch (both against
already-stored ids and against duplicates within the batch itself) is
checked before anything is inserted, so a checksum mismatch or a colliding id
anywhere in the batch leaves the store completely unchanged rather than
partially written.

Both repositories import ``recompute_content_checksum`` from
``app.adapters.postgres.retrieval_mappers`` -- the one place the checksum
algorithm is defined -- rather than reimplementing it, so adapter parity
(in-memory vs. Postgres) is guaranteed by construction. That function has
zero SQLAlchemy imports, so this import does not pull SQLAlchemy into this
module's actual runtime behaviour.

``get`` on both repositories re-verifies the checksum on load (recomputing
against the stored ``content``) before returning the copy, even though
in-memory storage can't "corrupt" on its own -- this exists so a test can
simulate load-time corruption by directly mutating the stored dict and
confirm both adapters detect it identically. ``list_for_corpus``/
``list_for_document`` apply the same deterministic ordering (via Python-side
``.sort(key=...)``) as the matching Postgres ``.order_by(...)`` calls, using
identical tuple keys, so both adapters produce provably identical ordering
for the same data.

**Task 5A-2B's four in-memory repositories**
(``InMemoryRetrievalConfigurationRepository``, ``InMemoryRetrievalRunRepository``,
``InMemoryRetrievalResultRepository``, ``InMemoryEvidenceBundleRepository``)
follow the same conventions, plus two more specific to this task:

- ``InMemoryRetrievalRunRepository`` is constructed with a reference to the
  already-constructed ``InMemoryEvidenceChunkRepository`` (same module,
  Task 5A-2A) so ``add_complete_aggregate`` can resolve each
  ``RankedEvidenceItem``'s real, registered ownership the same way the
  Postgres adapter resolves it via a query against ``evidence_chunks`` --
  guaranteeing identical accept/reject decisions between adapters for the
  same input. An unknown ``evidence_chunk_id`` propagates
  ``RecordNotFoundError`` unchanged (checked before the ownership
  comparisons, via ``InMemoryEvidenceChunkRepository.get``), simulating,
  in-memory, the real foreign-key violation the Postgres adapter would hit
  at insert time instead.
- ``InMemoryRetrievalRunRepository``/``InMemoryRetrievalResultRepository``/
  ``InMemoryEvidenceBundleRepository`` share three plain ``dict`` stores
  (runs/results/bundles), constructed once and passed by reference to each
  repository's constructor in ``build_in_memory_retrieval_repository_bundle``,
  so the latter two repositories can read what
  ``InMemoryRetrievalRunRepository.add_complete_aggregate`` writes without
  reaching into another class's private attributes. There is no standalone
  ``add`` on either ``InMemoryRetrievalResultRepository`` or
  ``InMemoryEvidenceBundleRepository`` -- results and bundles only ever enter
  storage via ``InMemoryRetrievalRunRepository.add_complete_aggregate``.
- ``InMemoryEvidenceBundleRepository.get``/``get_for_run`` both recompute the
  bundle's canonical checksum (via
  ``app.adapters.postgres.retrieval_mappers.recompute_bundle_checksum`` --
  reused, not reimplemented, exactly like ``recompute_content_checksum``
  above) over the full aggregate (the bundle's own run and persisted-order
  results) before returning a copy, raising ``ChecksumIntegrityError`` on
  mismatch.

**``InMemoryEvidenceChunkRepository.list_candidates`` (added by Task 5A-3,
plan section AA Blocker 5 remediation):** applies the same deterministic
filter/order/checksum-verification contract documented on
``app.repositories.retrieval_interfaces.EvidenceChunkRepository
.list_candidates`` -- Python-side filtering over the in-memory ``dict``,
never a database query, but identical accept/reject and ordering decisions
to the Postgres adapter for the same input.
"""

import math
from dataclasses import dataclass
from uuid import UUID

from app.adapters.postgres.retrieval_mappers import (
    recompute_bundle_checksum,
    recompute_content_checksum,
    recompute_explanation_checksum,
    recompute_human_review_packet_checksum,
    validate_explanation_aggregate,
)
from app.repositories.errors import (
    ChecksumIntegrityError,
    DuplicateIdentifierError,
    OwnershipIntegrityError,
    RecordNotFoundError,
)
from app.repositories.interfaces import ReviewRepository
from app.repositories.retrieval_interfaces import (
    CitationRepository,
    ClaimRepository,
    EvidenceBundleRepository,
    EvidenceChunkRepository,
    EvidenceCorpusManifestRepository,
    EvidenceDocumentRepository,
    ExplanationRepository,
    HumanReviewPacketRepository,
    RetrievalConfigurationRepository,
    RetrievalEvaluationRepository,
    RetrievalGroundTruthRepository,
    RetrievalResultRepository,
    RetrievalRunRepository,
)
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.schemas.evidence_corpus import EvidenceChunk, EvidenceCorpusManifest, EvidenceDocument
from app.schemas.explanation import ExplanationPacket, FeatureContribution, RuleExplanationComponent
from app.schemas.retrieval import (
    EvidenceBundle,
    RankedEvidenceItem,
    RetrievalConfiguration,
    RetrievalFilterSpecification,
    RetrievalRun,
)
from app.schemas.retrieval_evaluation import RetrievalEvaluationResult, RetrievalGroundTruthLabel


def _verify_checksum(record: EvidenceDocument | EvidenceChunk, record_id: UUID) -> None:
    recomputed = recompute_content_checksum(record.content)
    if recomputed != record.content_checksum:
        raise ChecksumIntegrityError(
            f"{type(record).__name__} {record_id} content_checksum "
            f"{record.content_checksum!r} does not match recomputed checksum {recomputed!r}."
        )


class InMemoryEvidenceCorpusManifestRepository:
    """In-memory ``EvidenceCorpusManifestRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour)."""

    def __init__(self) -> None:
        self._manifests: dict[UUID, EvidenceCorpusManifest] = {}

    async def add(self, manifest: EvidenceCorpusManifest) -> None:
        if manifest.manifest_id in self._manifests:
            raise DuplicateIdentifierError(
                f"EvidenceCorpusManifest {manifest.manifest_id} already exists."
            )
        self._manifests[manifest.manifest_id] = manifest.model_copy(deep=True)

    async def get(self, manifest_id: UUID) -> EvidenceCorpusManifest:
        try:
            stored = self._manifests[manifest_id]
        except KeyError:
            raise RecordNotFoundError(f"EvidenceCorpusManifest {manifest_id} not found.") from None
        return stored.model_copy(deep=True)


class InMemoryEvidenceDocumentRepository:
    """In-memory ``EvidenceDocumentRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour, including
    ``add_many``'s all-or-nothing batch and checksum-verification
    semantics)."""

    def __init__(self) -> None:
        self._documents: dict[UUID, EvidenceDocument] = {}

    async def add_many(self, documents: list[EvidenceDocument]) -> None:
        if not documents:
            return
        for document in documents:
            _verify_checksum(document, document.evidence_document_id)
        batch_ids = [document.evidence_document_id for document in documents]
        duplicate_within_batch = {
            document_id for document_id in batch_ids if batch_ids.count(document_id) > 1
        }
        if duplicate_within_batch:
            raise DuplicateIdentifierError(
                f"EvidenceDocument id(s) {sorted(duplicate_within_batch)} appear more than "
                "once in the same add_many batch."
            )
        already_present = [
            document_id for document_id in batch_ids if document_id in self._documents
        ]
        if already_present:
            raise DuplicateIdentifierError(
                f"EvidenceDocument id(s) {already_present} already exist."
            )
        for document in documents:
            self._documents[document.evidence_document_id] = document.model_copy(deep=True)

    async def get(self, evidence_document_id: UUID) -> EvidenceDocument:
        try:
            stored = self._documents[evidence_document_id]
        except KeyError:
            raise RecordNotFoundError(
                f"EvidenceDocument {evidence_document_id} not found."
            ) from None
        _verify_checksum(stored, evidence_document_id)
        return stored.model_copy(deep=True)

    async def list_for_corpus(self, evidence_corpus_id: UUID) -> list[EvidenceDocument]:
        matches = [
            document
            for document in self._documents.values()
            if document.evidence_corpus_id == evidence_corpus_id
        ]
        matches.sort(
            key=lambda document: (document.document_timestamp, document.evidence_document_id)
        )
        for document in matches:
            _verify_checksum(document, document.evidence_document_id)
        return [document.model_copy(deep=True) for document in matches]


class InMemoryEvidenceChunkRepository:
    """In-memory ``EvidenceChunkRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour, including ``add_many``'s
    all-or-nothing batch and checksum-verification semantics)."""

    def __init__(self) -> None:
        self._chunks: dict[UUID, EvidenceChunk] = {}

    async def add_many(self, chunks: list[EvidenceChunk]) -> None:
        if not chunks:
            return
        for chunk in chunks:
            _verify_checksum(chunk, chunk.evidence_chunk_id)
        batch_ids = [chunk.evidence_chunk_id for chunk in chunks]
        duplicate_within_batch = {
            chunk_id for chunk_id in batch_ids if batch_ids.count(chunk_id) > 1
        }
        if duplicate_within_batch:
            raise DuplicateIdentifierError(
                f"EvidenceChunk id(s) {sorted(duplicate_within_batch)} appear more than once "
                "in the same add_many batch."
            )
        already_present = [chunk_id for chunk_id in batch_ids if chunk_id in self._chunks]
        if already_present:
            raise DuplicateIdentifierError(f"EvidenceChunk id(s) {already_present} already exist.")
        for chunk in chunks:
            self._chunks[chunk.evidence_chunk_id] = chunk.model_copy(deep=True)

    async def get(self, evidence_chunk_id: UUID) -> EvidenceChunk:
        try:
            stored = self._chunks[evidence_chunk_id]
        except KeyError:
            raise RecordNotFoundError(f"EvidenceChunk {evidence_chunk_id} not found.") from None
        _verify_checksum(stored, evidence_chunk_id)
        return stored.model_copy(deep=True)

    async def list_for_document(self, evidence_document_id: UUID) -> list[EvidenceChunk]:
        matches = [
            chunk
            for chunk in self._chunks.values()
            if chunk.evidence_document_id == evidence_document_id
        ]
        matches.sort(key=lambda chunk: chunk.chunk_index)
        for chunk in matches:
            _verify_checksum(chunk, chunk.evidence_chunk_id)
        return [chunk.model_copy(deep=True) for chunk in matches]

    async def list_candidates(
        self,
        dataset_snapshot_id: UUID,
        scenario_id: UUID,
        filter_specification: RetrievalFilterSpecification,
    ) -> list[EvidenceChunk]:
        """See ``EvidenceChunkRepository.list_candidates``'s Protocol
        docstring (Task 5A-3) for the full behaviour contract -- applies
        only ``allowed_source_categories``/``timestamp_range_start``/
        ``timestamp_range_end``, deliberately never ``document_type_filter``
        (no corresponding column on ``EvidenceChunk``); no implicit row cap;
        ``(document_timestamp, evidence_chunk_id)`` ascending order."""
        matches = [
            chunk
            for chunk in self._chunks.values()
            if chunk.dataset_snapshot_id == dataset_snapshot_id
            and chunk.scenario_id == scenario_id
        ]
        if filter_specification.allowed_source_categories:
            allowed = set(filter_specification.allowed_source_categories)
            matches = [chunk for chunk in matches if chunk.source_category in allowed]
        if filter_specification.timestamp_range_start is not None:
            start = filter_specification.timestamp_range_start
            matches = [chunk for chunk in matches if chunk.document_timestamp >= start]
        if filter_specification.timestamp_range_end is not None:
            end = filter_specification.timestamp_range_end
            matches = [chunk for chunk in matches if chunk.document_timestamp <= end]
        matches.sort(key=lambda chunk: (chunk.document_timestamp, str(chunk.evidence_chunk_id)))
        for chunk in matches:
            _verify_checksum(chunk, chunk.evidence_chunk_id)
        return [chunk.model_copy(deep=True) for chunk in matches]


class InMemoryRetrievalConfigurationRepository:
    """In-memory ``RetrievalConfigurationRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour)."""

    def __init__(self) -> None:
        self._configs: dict[UUID, RetrievalConfiguration] = {}

    async def add(self, config: RetrievalConfiguration) -> None:
        if config.retrieval_configuration_id in self._configs:
            raise DuplicateIdentifierError(
                f"RetrievalConfiguration {config.retrieval_configuration_id} already exists."
            )
        self._configs[config.retrieval_configuration_id] = config.model_copy(deep=True)

    async def get(self, retrieval_configuration_id: UUID) -> RetrievalConfiguration:
        try:
            stored = self._configs[retrieval_configuration_id]
        except KeyError:
            raise RecordNotFoundError(
                f"RetrievalConfiguration {retrieval_configuration_id} not found."
            ) from None
        return stored.model_copy(deep=True)


class InMemoryRetrievalRunRepository:
    """In-memory ``RetrievalRunRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour, including
    ``add_complete_aggregate``'s ownership-then-checksum-then-write order).

    Constructed with a reference to the already-constructed
    ``InMemoryEvidenceChunkRepository`` (Task 5A-2A, same module) so it can
    resolve each ``RankedEvidenceItem``'s real, registered ownership --
    mirroring the Postgres adapter's query against ``evidence_chunks`` -- and
    with three shared, empty dict stores (``runs_store``/``results_store``/
    ``bundles_store``) so ``InMemoryRetrievalResultRepository``/
    ``InMemoryEvidenceBundleRepository`` can read what this repository's
    ``add_complete_aggregate`` writes, without reaching into this class's own
    private attributes. All three stores are created once, in
    ``build_in_memory_retrieval_repository_bundle``, and shared by reference
    across all four Task 5A-2B in-memory repositories.
    """

    def __init__(
        self,
        evidence_chunks: EvidenceChunkRepository,
        runs_store: dict[UUID, RetrievalRun],
        results_store: dict[UUID, list[RankedEvidenceItem]],
        bundles_store: dict[UUID, EvidenceBundle],
    ) -> None:
        self._evidence_chunks = evidence_chunks
        self._runs = runs_store
        self._results = results_store
        self._bundles = bundles_store

    async def add_complete_aggregate(
        self, run: RetrievalRun, results: list[RankedEvidenceItem], bundle: EvidenceBundle
    ) -> None:
        await self._verify_ownership(run, results, bundle)
        recomputed = recompute_bundle_checksum(run, results, bundle)
        if recomputed != bundle.checksum:
            raise ChecksumIntegrityError(
                f"EvidenceBundle {bundle.bundle_id} supplied checksum {bundle.checksum!r} "
                f"does not match recomputed checksum {recomputed!r}."
            )
        if run.retrieval_run_id in self._runs:
            raise DuplicateIdentifierError(f"RetrievalRun {run.retrieval_run_id} already exists.")
        if bundle.bundle_id in self._bundles:
            raise DuplicateIdentifierError(f"EvidenceBundle {bundle.bundle_id} already exists.")
        if any(
            existing.retrieval_run_id == run.retrieval_run_id
            for existing in self._bundles.values()
        ):
            raise DuplicateIdentifierError(
                f"EvidenceBundle for RetrievalRun {run.retrieval_run_id} already exists."
            )
        self._runs[run.retrieval_run_id] = run.model_copy(deep=True)
        self._results[run.retrieval_run_id] = [item.model_copy(deep=True) for item in results]
        self._bundles[bundle.bundle_id] = bundle.model_copy(deep=True)

    async def get(self, retrieval_run_id: UUID) -> RetrievalRun:
        try:
            stored = self._runs[retrieval_run_id]
        except KeyError:
            raise RecordNotFoundError(f"RetrievalRun {retrieval_run_id} not found.") from None
        return stored.model_copy(deep=True)

    async def _verify_ownership(
        self, run: RetrievalRun, results: list[RankedEvidenceItem], bundle: EvidenceBundle
    ) -> None:
        """Mirrors ``app.adapters.postgres.retrieval_repositories
        ._verify_ownership``'s decisions exactly (see module docstring on
        the parity guarantee), simulated in-memory."""
        if bundle.retrieval_run_id != run.retrieval_run_id:
            raise OwnershipIntegrityError(
                f"EvidenceBundle {bundle.bundle_id} retrieval_run_id "
                f"{bundle.retrieval_run_id} does not match RetrievalRun "
                f"{run.retrieval_run_id}."
            )
        if bundle.dataset_snapshot_id != run.dataset_snapshot_id:
            raise OwnershipIntegrityError(
                f"EvidenceBundle {bundle.bundle_id} dataset_snapshot_id "
                f"{bundle.dataset_snapshot_id} does not match RetrievalRun "
                f"{run.retrieval_run_id}'s dataset_snapshot_id {run.dataset_snapshot_id}."
            )
        if bundle.scenario_id != run.scenario_id:
            raise OwnershipIntegrityError(
                f"EvidenceBundle {bundle.bundle_id} scenario_id {bundle.scenario_id} does "
                f"not match RetrievalRun {run.retrieval_run_id}'s scenario_id "
                f"{run.scenario_id}."
            )
        for item in results:
            # RecordNotFoundError propagates unchanged for an unknown
            # evidence_chunk_id -- simulating, in-memory, the real
            # foreign-key violation the Postgres adapter would hit at
            # insert time instead (see module docstring).
            chunk = await self._evidence_chunks.get(item.evidence_chunk_id)
            if chunk.evidence_document_id != item.evidence_document_id:
                raise OwnershipIntegrityError(
                    f"RankedEvidenceItem for evidence_chunk_id {item.evidence_chunk_id} "
                    f"claims evidence_document_id {item.evidence_document_id}, but the "
                    f"registered evidence_document_id is {chunk.evidence_document_id}."
                )
            if chunk.dataset_snapshot_id != run.dataset_snapshot_id:
                raise OwnershipIntegrityError(
                    f"RankedEvidenceItem for evidence_chunk_id {item.evidence_chunk_id} "
                    f"belongs to dataset_snapshot_id {chunk.dataset_snapshot_id}, which "
                    f"does not match RetrievalRun {run.retrieval_run_id}'s "
                    f"dataset_snapshot_id {run.dataset_snapshot_id}."
                )
            if chunk.scenario_id != run.scenario_id:
                raise OwnershipIntegrityError(
                    f"RankedEvidenceItem for evidence_chunk_id {item.evidence_chunk_id} "
                    f"belongs to scenario_id {chunk.scenario_id}, which does not match "
                    f"RetrievalRun {run.retrieval_run_id}'s scenario_id {run.scenario_id}."
                )


class InMemoryRetrievalResultRepository:
    """In-memory ``RetrievalResultRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour).

    Reads from the same ``results_store`` dict
    ``InMemoryRetrievalRunRepository.add_complete_aggregate`` writes to --
    shared by reference, constructed once in
    ``build_in_memory_retrieval_repository_bundle``. There is no standalone
    ``add``: results only ever enter storage via
    ``InMemoryRetrievalRunRepository.add_complete_aggregate``.
    """

    def __init__(self, results_store: dict[UUID, list[RankedEvidenceItem]]) -> None:
        self._results = results_store

    async def list_for_run(self, retrieval_run_id: UUID) -> list[RankedEvidenceItem]:
        stored = sorted(self._results.get(retrieval_run_id, []), key=lambda item: item.rank)
        return [item.model_copy(deep=True) for item in stored]


class InMemoryEvidenceBundleRepository:
    """In-memory ``EvidenceBundleRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour, including
    checksum verification on load).

    Reads from the same ``bundles_store``/``runs_store``/``results_store``
    dicts ``InMemoryRetrievalRunRepository.add_complete_aggregate`` writes
    to -- shared by reference, constructed once in
    ``build_in_memory_retrieval_repository_bundle``. There is no standalone
    ``add``: bundles only ever enter storage via
    ``InMemoryRetrievalRunRepository.add_complete_aggregate``.
    """

    def __init__(
        self,
        bundles_store: dict[UUID, EvidenceBundle],
        runs_store: dict[UUID, RetrievalRun],
        results_store: dict[UUID, list[RankedEvidenceItem]],
    ) -> None:
        self._bundles = bundles_store
        self._runs = runs_store
        self._results = results_store

    async def get(self, bundle_id: UUID) -> EvidenceBundle:
        try:
            stored = self._bundles[bundle_id]
        except KeyError:
            raise RecordNotFoundError(f"EvidenceBundle {bundle_id} not found.") from None
        return self._verify_and_copy(stored)

    async def get_for_run(self, retrieval_run_id: UUID) -> EvidenceBundle:
        for stored in self._bundles.values():
            if stored.retrieval_run_id == retrieval_run_id:
                return self._verify_and_copy(stored)
        raise RecordNotFoundError(
            f"EvidenceBundle for RetrievalRun {retrieval_run_id} not found."
        )

    def _verify_and_copy(self, stored: EvidenceBundle) -> EvidenceBundle:
        run = self._runs[stored.retrieval_run_id]
        results = sorted(
            self._results.get(stored.retrieval_run_id, []), key=lambda item: item.rank
        )
        recomputed = recompute_bundle_checksum(run, results, stored)
        if recomputed != stored.checksum:
            raise ChecksumIntegrityError(
                f"EvidenceBundle {stored.bundle_id} stored checksum {stored.checksum!r} "
                f"does not match recomputed checksum {recomputed!r}."
            )
        return stored.model_copy(deep=True, update={"items": results})


def _check_finite(value: float | None, *, label: str) -> None:
    """Non-finite-value load-boundary guard (plan section L's updated
    Decision 3), mirroring
    ``app.adapters.postgres.retrieval_mappers._check_row_floats_finite``.
    In-memory storage cannot "corrupt" a value on its own -- every domain
    constructor already rejects a non-finite float at construction time
    (``FiniteFloat``) -- but this exists so a test can simulate load-time
    corruption (e.g. via ``ExplanationPacket.model_construct(...)``,
    bypassing Pydantic validation the same way a raw SQL statement bypasses
    the ORM's construction-time guard) and confirm both adapters detect it
    identically."""
    if value is not None and (math.isnan(value) or math.isinf(value)):
        raise ChecksumIntegrityError(
            f"{label} carries a non-finite value ({value!r}) -- corrupted persisted state, "
            "rejected before checksum recomputation."
        )


class InMemoryExplanationRepository:
    """In-memory ``ExplanationRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour, including ``add``'s
    aggregate-invariant-then-checksum-then-write order and checksum/
    non-finite-value verification on load)."""

    def __init__(self) -> None:
        self._packets: dict[UUID, ExplanationPacket] = {}
        self._feature_contributions: dict[UUID, list[FeatureContribution]] = {}
        self._rule_components: dict[UUID, list[RuleExplanationComponent]] = {}

    async def add(
        self,
        packet: ExplanationPacket,
        feature_contributions: list[FeatureContribution],
        rule_components: list[RuleExplanationComponent],
    ) -> None:
        validate_explanation_aggregate(packet, feature_contributions, rule_components)
        recomputed = recompute_explanation_checksum(packet, feature_contributions, rule_components)
        if recomputed != packet.checksum:
            raise ChecksumIntegrityError(
                f"ExplanationPacket {packet.explanation_id} supplied checksum "
                f"{packet.checksum!r} does not match recomputed checksum {recomputed!r}."
            )
        if packet.explanation_id in self._packets:
            raise DuplicateIdentifierError(
                f"ExplanationPacket {packet.explanation_id} already exists."
            )
        existing_feature_ids = {
            value.feature_contribution_id
            for values in self._feature_contributions.values()
            for value in values
        }
        existing_rule_ids = {
            value.rule_component_id
            for values in self._rule_components.values()
            for value in values
        }
        duplicate_feature_ids = {
            value.feature_contribution_id
            for value in feature_contributions
            if value.feature_contribution_id in existing_feature_ids
        }
        if duplicate_feature_ids:
            raise DuplicateIdentifierError(
                f"FeatureContribution id(s) {sorted(duplicate_feature_ids, key=str)} already "
                "exist."
            )
        duplicate_rule_ids = {
            value.rule_component_id
            for value in rule_components
            if value.rule_component_id in existing_rule_ids
        }
        if duplicate_rule_ids:
            raise DuplicateIdentifierError(
                f"RuleExplanationComponent id(s) {sorted(duplicate_rule_ids, key=str)} already "
                "exist."
            )
        self._packets[packet.explanation_id] = packet.model_copy(deep=True)
        self._feature_contributions[packet.explanation_id] = [
            value.model_copy(deep=True) for value in feature_contributions
        ]
        self._rule_components[packet.explanation_id] = [
            value.model_copy(deep=True) for value in rule_components
        ]

    async def get(
        self, explanation_id: UUID
    ) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]:
        try:
            stored = self._packets[explanation_id]
        except KeyError:
            raise RecordNotFoundError(f"ExplanationPacket {explanation_id} not found.") from None
        return self._verify_and_copy(stored)

    async def get_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]:
        # Append-only: more than one row may exist for one assessment_id
        # over time -- the most recently created one wins, deterministically
        # tie-broken by explanation_id, mirroring
        # PostgresExplanationRepository.get_for_assessment's identical
        # selection rule.
        matches = [
            stored for stored in self._packets.values() if stored.assessment_id == assessment_id
        ]
        if not matches:
            raise RecordNotFoundError(
                f"ExplanationPacket for assessment {assessment_id} not found."
            )
        matches.sort(key=lambda stored: (stored.created_at, str(stored.explanation_id)))
        return self._verify_and_copy(matches[-1])

    def _verify_and_copy(
        self, stored: ExplanationPacket
    ) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]:
        feature_contributions = sorted(
            self._feature_contributions.get(stored.explanation_id, []),
            key=lambda value: value.feature_position,
        )
        rule_components = sorted(
            self._rule_components.get(stored.explanation_id, []),
            key=lambda value: value.stable_order,
        )
        for field_name in (
            "raw_probability",
            "calibrated_probability",
            "threshold",
            "uncertainty_lower",
            "uncertainty_upper",
        ):
            _check_finite(getattr(stored, field_name), label="ExplanationPacket")
        for feature_value in feature_contributions:
            for field_name in ("raw_value", "preprocessed_value", "coefficient", "contribution"):
                _check_finite(getattr(feature_value, field_name), label="FeatureContribution")
        for rule_value in rule_components:
            _check_finite(rule_value.contribution, label="RuleExplanationComponent")

        recomputed = recompute_explanation_checksum(stored, feature_contributions, rule_components)
        if recomputed != stored.checksum:
            raise ChecksumIntegrityError(
                f"ExplanationPacket {stored.explanation_id} stored checksum {stored.checksum!r} "
                f"does not match recomputed checksum {recomputed!r}."
            )
        packet_copy = stored.model_copy(deep=True)
        feature_copies = [value.model_copy(deep=True) for value in feature_contributions]
        rule_copies = [value.model_copy(deep=True) for value in rule_components]
        return packet_copy, feature_copies, rule_copies


class InMemoryClaimRepository:
    """In-memory ``ClaimRepository`` (see that Protocol's docstring for the
    behaviour contract this must honour). Reads from the same
    ``claims_store`` dict ``InMemoryHumanReviewPacketRepository.add`` writes
    to -- shared by reference, constructed once in
    ``build_in_memory_retrieval_repository_bundle``. There is no standalone
    ``add``: claims only ever enter storage via
    ``InMemoryHumanReviewPacketRepository.add``."""

    def __init__(self, claims_store: dict[UUID, list[AnalysisClaim]]) -> None:
        self._claims = claims_store

    async def get(self, claim_id: UUID) -> AnalysisClaim:
        for claims in self._claims.values():
            for claim in claims:
                if claim.claim_id == claim_id:
                    return claim.model_copy(deep=True)
        raise RecordNotFoundError(f"AnalysisClaim {claim_id} not found.")

    async def list_for_packet(self, packet_id: UUID) -> list[AnalysisClaim]:
        # Persisted order preserved exactly (the order supplied to
        # HumanReviewPacketRepository.add), never re-sorted by id.
        stored = self._claims.get(packet_id, [])
        return [claim.model_copy(deep=True) for claim in stored]


class InMemoryCitationRepository:
    """In-memory ``CitationRepository`` (see that Protocol's docstring for
    the behaviour contract this must honour). Reads from the same
    ``citations_store`` dict ``InMemoryHumanReviewPacketRepository.add``
    writes to. There is no standalone ``add``."""

    def __init__(self, citations_store: dict[UUID, list[EvidenceCitation]]) -> None:
        self._citations = citations_store

    async def get(self, citation_id: UUID) -> EvidenceCitation:
        for citations in self._citations.values():
            for citation in citations:
                if citation.citation_id == citation_id:
                    return citation.model_copy(deep=True)
        raise RecordNotFoundError(f"EvidenceCitation {citation_id} not found.")

    async def list_for_packet(self, packet_id: UUID) -> list[EvidenceCitation]:
        # Persisted order preserved exactly, never re-sorted by id.
        stored = self._citations.get(packet_id, [])
        return [citation.model_copy(deep=True) for citation in stored]


class InMemoryHumanReviewPacketRepository:
    """In-memory ``HumanReviewPacketRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour, including
    ``add``'s ownership-then-checksum-then-write order).

    Constructed with references to the already-constructed
    ``InMemoryEvidenceChunkRepository``/``InMemoryEvidenceBundleRepository``/
    ``InMemoryExplanationRepository`` (same module) so it can resolve real,
    registered ownership the same way the Postgres adapter resolves it via
    queries against ``evidence_chunks``/``evidence_bundles``/
    ``explanation_runs``, and with three shared, empty dict stores
    (``claims_store``/``citations_store``/``links_store``) so
    ``InMemoryClaimRepository``/``InMemoryCitationRepository`` can read what
    this repository's ``add`` writes.
    """

    def __init__(
        self,
        evidence_chunks: EvidenceChunkRepository,
        evidence_bundles: EvidenceBundleRepository,
        explanations: ExplanationRepository,
        packets_store: dict[UUID, HumanReviewPacket],
        claims_store: dict[UUID, list[AnalysisClaim]],
        citations_store: dict[UUID, list[EvidenceCitation]],
        links_store: dict[UUID, list[ClaimEvidenceLink]],
        reviews: ReviewRepository | None = None,
    ) -> None:
        self._evidence_chunks = evidence_chunks
        self._evidence_bundles = evidence_bundles
        self._explanations = explanations
        self._reviews = reviews
        self._packets = packets_store
        self._claims = claims_store
        self._citations = citations_store
        self._links = links_store

    async def add(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
    ) -> None:
        await self._verify_ownership(packet, claims, citations, links)
        await self._verify_human_decision(packet)
        recomputed = recompute_human_review_packet_checksum(packet, claims, citations, links)
        if recomputed != packet.checksum:
            raise ChecksumIntegrityError(
                f"HumanReviewPacket {packet.packet_id} supplied checksum {packet.checksum!r} "
                f"does not match recomputed checksum {recomputed!r}."
            )
        if packet.packet_id in self._packets:
            raise DuplicateIdentifierError(f"HumanReviewPacket {packet.packet_id} already exists.")
        self._check_no_duplicate_ids(
            existing={
                claim.claim_id for values in self._claims.values() for claim in values
            },
            new_ids=[claim.claim_id for claim in claims],
            label="AnalysisClaim",
        )
        self._check_no_duplicate_ids(
            existing={
                citation.citation_id
                for values in self._citations.values()
                for citation in values
            },
            new_ids=[citation.citation_id for citation in citations],
            label="EvidenceCitation",
        )
        self._check_no_duplicate_ids(
            existing={link.link_id for values in self._links.values() for link in values},
            new_ids=[link.link_id for link in links],
            label="ClaimEvidenceLink",
        )
        self._packets[packet.packet_id] = packet.model_copy(deep=True)
        self._claims[packet.packet_id] = [claim.model_copy(deep=True) for claim in claims]
        self._citations[packet.packet_id] = [
            citation.model_copy(deep=True) for citation in citations
        ]
        self._links[packet.packet_id] = [link.model_copy(deep=True) for link in links]

    @staticmethod
    def _check_no_duplicate_ids(
        *, existing: set[UUID], new_ids: list[UUID], label: str
    ) -> None:
        duplicate_within_batch = {uid for uid in new_ids if new_ids.count(uid) > 1}
        if duplicate_within_batch:
            raise DuplicateIdentifierError(
                f"{label} id(s) {sorted(duplicate_within_batch, key=str)} appear more than "
                "once in the same add batch."
            )
        already_present = [uid for uid in new_ids if uid in existing]
        if already_present:
            raise DuplicateIdentifierError(
                f"{label} id(s) {sorted(already_present, key=str)} already exist."
            )

    async def get(
        self, packet_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        try:
            stored = self._packets[packet_id]
        except KeyError:
            raise RecordNotFoundError(f"HumanReviewPacket {packet_id} not found.") from None
        return self._verify_and_copy(stored)

    async def get_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        # Append-only: more than one row may exist for one assessment_id
        # over time (pre-/post-decision) -- the most recently created one
        # wins, deterministically tie-broken by packet_id ascending
        # (Decision 4, point 8), mirroring PostgresHumanReviewPacketRepository
        # .get_for_assessment's identical selection rule.
        matches = [
            stored for stored in self._packets.values() if stored.assessment_id == assessment_id
        ]
        if not matches:
            raise RecordNotFoundError(
                f"HumanReviewPacket for assessment {assessment_id} not found."
            )
        # Two stable sorts achieve a mixed-direction multi-key sort: the
        # packet_id-ascending pass runs first so ties from the second,
        # created_at-descending pass preserve ascending packet_id order.
        matches.sort(key=lambda stored: str(stored.packet_id))
        matches.sort(key=lambda stored: stored.created_at, reverse=True)
        return self._verify_and_copy(matches[0])

    def _verify_and_copy(
        self, stored: HumanReviewPacket
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        # Persisted order preserved exactly (the order supplied to `add`),
        # never re-sorted -- distinct from the checksum-sensitivity-to-
        # reordering guarantee below, which detects a *corrupted* order.
        claims = self._claims.get(stored.packet_id, [])
        citations = self._citations.get(stored.packet_id, [])
        links = self._links.get(stored.packet_id, [])
        recomputed = recompute_human_review_packet_checksum(stored, claims, citations, links)
        if recomputed != stored.checksum:
            raise ChecksumIntegrityError(
                f"HumanReviewPacket {stored.packet_id} stored checksum {stored.checksum!r} "
                f"does not match recomputed checksum {recomputed!r}."
            )
        return (
            stored.model_copy(deep=True),
            [claim.model_copy(deep=True) for claim in claims],
            [citation.model_copy(deep=True) for citation in citations],
            [link.model_copy(deep=True) for link in links],
        )

    async def _verify_human_decision(self, packet: HumanReviewPacket) -> None:
        """Mirrors ``app.adapters.postgres.retrieval_repositories
        ._verify_packet_human_decision`` when a ``ReviewRepository`` was
        supplied at construction (in-memory retrieval bundles are isolated
        from the main bundle, so without one the check is skipped)."""
        if self._reviews is None or packet.decision is None:
            return
        if packet.assessment_id is None:
            raise OwnershipIntegrityError(
                f"HumanReviewPacket {packet.packet_id} carries a human decision but has no "
                "assessment_id to resolve a HumanReview against."
            )
        reviews = await self._reviews.list_for_assessment(packet.assessment_id)
        if not any(
            review.reviewer_id == packet.reviewer_id
            and review.decision == packet.decision
            and review.rationale == packet.rationale
            and review.reviewed_at == packet.decided_at
            for review in reviews
        ):
            raise OwnershipIntegrityError(
                f"HumanReviewPacket {packet.packet_id}'s human decision fields do not match any "
                f"persisted HumanReview for assessment {packet.assessment_id}."
            )

    async def _verify_ownership(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
    ) -> None:
        """Mirrors ``app.adapters.postgres.retrieval_repositories
        ._verify_human_review_packet_ownership``'s decisions exactly (see
        that function's docstring on the parity guarantee), simulated
        in-memory."""
        explanation, _features, _rules = await self._explanations.get(packet.explanation_id)
        if (
            explanation.evidence_bundle_id is not None
            and explanation.evidence_bundle_id != packet.evidence_bundle_id
        ):
            raise OwnershipIntegrityError(
                f"HumanReviewPacket {packet.packet_id}'s evidence_bundle_id "
                f"{packet.evidence_bundle_id} does not match the linked ExplanationPacket "
                f"{packet.explanation_id}'s own evidence_bundle_id "
                f"{explanation.evidence_bundle_id}."
            )
        # Confirms the referenced bundle is real and registered -- RecordNotFoundError
        # propagates unchanged for an unknown evidence_bundle_id.
        await self._evidence_bundles.get(packet.evidence_bundle_id)

        for claim in claims:
            if (
                packet.dataset_snapshot_id is not None
                and claim.dataset_snapshot_id != packet.dataset_snapshot_id
            ):
                raise OwnershipIntegrityError(
                    f"AnalysisClaim {claim.claim_id} dataset_snapshot_id "
                    f"{claim.dataset_snapshot_id} does not match HumanReviewPacket "
                    f"{packet.packet_id}'s dataset_snapshot_id {packet.dataset_snapshot_id}."
                )
            if packet.scenario_id is not None and claim.scenario_id != packet.scenario_id:
                raise OwnershipIntegrityError(
                    f"AnalysisClaim {claim.claim_id} scenario_id {claim.scenario_id} does not "
                    f"match HumanReviewPacket {packet.packet_id}'s scenario_id "
                    f"{packet.scenario_id}."
                )
            if claim.assessment_id != packet.assessment_id:
                raise OwnershipIntegrityError(
                    f"AnalysisClaim {claim.claim_id} assessment_id {claim.assessment_id} does "
                    f"not match HumanReviewPacket {packet.packet_id}'s assessment_id "
                    f"{packet.assessment_id}."
                )

        for citation in citations:
            # RecordNotFoundError propagates unchanged for an unknown
            # chunk_id -- simulating, in-memory, the real foreign-key
            # violation the Postgres adapter would hit at insert time.
            chunk = await self._evidence_chunks.get(citation.chunk_id)
            if (
                packet.dataset_snapshot_id is not None
                and chunk.dataset_snapshot_id != packet.dataset_snapshot_id
            ):
                raise OwnershipIntegrityError(
                    f"EvidenceCitation {citation.citation_id}'s chunk {citation.chunk_id} "
                    f"belongs to dataset_snapshot_id {chunk.dataset_snapshot_id}, which does "
                    f"not match HumanReviewPacket {packet.packet_id}'s dataset_snapshot_id "
                    f"{packet.dataset_snapshot_id}."
                )
            if packet.scenario_id is not None and chunk.scenario_id != packet.scenario_id:
                raise OwnershipIntegrityError(
                    f"EvidenceCitation {citation.citation_id}'s chunk {citation.chunk_id} "
                    f"belongs to scenario_id {chunk.scenario_id}, which does not match "
                    f"HumanReviewPacket {packet.packet_id}'s scenario_id {packet.scenario_id}."
                )

        claim_ids = {claim.claim_id for claim in claims}
        citation_ids = {citation.citation_id for citation in citations}
        for claim in claims:
            for citation_id in (*claim.supporting_citation_ids, *claim.contradicting_citation_ids):
                if citation_id not in citation_ids:
                    raise OwnershipIntegrityError(
                        f"AnalysisClaim {claim.claim_id} references citation_id {citation_id}, "
                        "which is not among the citations being persisted in this same add call."
                    )
        for link in links:
            if link.claim_id not in claim_ids:
                raise OwnershipIntegrityError(
                    f"ClaimEvidenceLink {link.link_id} references claim_id {link.claim_id}, "
                    "which is not among the claims being persisted in this same add call."
                )
            if link.citation_id not in citation_ids:
                raise OwnershipIntegrityError(
                    f"ClaimEvidenceLink {link.link_id} references citation_id "
                    f"{link.citation_id}, which is not among the citations being persisted in "
                    "this same add call."
                )


class InMemoryRetrievalEvaluationRepository:
    """In-memory ``RetrievalEvaluationRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour). No checksum
    verification anywhere -- Decision 5, point 1."""

    def __init__(self) -> None:
        self._results: dict[UUID, RetrievalEvaluationResult] = {}

    async def add_many(self, results: list[RetrievalEvaluationResult]) -> None:
        if not results:
            return
        batch_ids = [result.result_id for result in results]
        duplicate_within_batch = {
            result_id for result_id in batch_ids if batch_ids.count(result_id) > 1
        }
        if duplicate_within_batch:
            raise DuplicateIdentifierError(
                f"RetrievalEvaluationResult id(s) {sorted(duplicate_within_batch, key=str)} "
                "appear more than once in the same add_many batch."
            )
        already_present = [result_id for result_id in batch_ids if result_id in self._results]
        if already_present:
            raise DuplicateIdentifierError(
                f"RetrievalEvaluationResult id(s) {sorted(already_present, key=str)} already "
                "exist."
            )
        for result in results:
            self._results[result.result_id] = result.model_copy(deep=True)

    async def list_for_run(self, run_id: UUID) -> list[RetrievalEvaluationResult]:
        matches = [result for result in self._results.values() if result.run_id == run_id]
        matches.sort(key=lambda result: (str(result.scenario_id), result.metric_name))
        return [result.model_copy(deep=True) for result in matches]


class InMemoryRetrievalGroundTruthRepository:
    """In-memory ``RetrievalGroundTruthRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour). No checksum
    verification anywhere -- Decision 5, point 1."""

    def __init__(self) -> None:
        self._labels: dict[UUID, RetrievalGroundTruthLabel] = {}

    async def add(self, label: RetrievalGroundTruthLabel) -> None:
        if label.label_id in self._labels:
            raise DuplicateIdentifierError(
                f"RetrievalGroundTruthLabel {label.label_id} already exists."
            )
        self._labels[label.label_id] = label.model_copy(deep=True)

    async def list_for_scenario(self, scenario_id: UUID) -> list[RetrievalGroundTruthLabel]:
        matches = [
            label for label in self._labels.values() if label.scenario_id == scenario_id
        ]
        matches.sort(key=lambda label: (str(label.evidence_chunk_id), str(label.label_id)))
        return [label.model_copy(deep=True) for label in matches]


@dataclass(frozen=True)
class InMemoryRetrievalRepositoryBundle:
    """One instance of each in-memory evidence-corpus, retrieval-run/
    evidence-bundle, explanation, claim/citation/human-review-packet, and
    retrieval-evaluation repository, all sharing the storage dicts needed
    for the Task 5A-2B repositories to see what ``retrieval_runs``'s
    ``add_complete_aggregate`` writes.

    Deliberately not a module-level singleton -- construct a fresh bundle
    via ``build_in_memory_retrieval_repository_bundle`` per isolated unit of
    work (e.g. once per test), so no two callers can observe each other's
    writes through shared storage. Every field is required (no
    ``default_factory``): correct construction requires explicit wiring
    (the chunk-repository/shared-store dependencies described on
    ``InMemoryRetrievalRunRepository``) that only
    ``build_in_memory_retrieval_repository_bundle`` performs -- the only
    supported way to construct this bundle.
    """

    evidence_corpus_manifests: EvidenceCorpusManifestRepository
    evidence_documents: EvidenceDocumentRepository
    evidence_chunks: EvidenceChunkRepository
    retrieval_configurations: RetrievalConfigurationRepository
    retrieval_runs: RetrievalRunRepository
    retrieval_results: RetrievalResultRepository
    evidence_bundles: EvidenceBundleRepository
    explanations: ExplanationRepository
    claims: ClaimRepository
    citations: CitationRepository
    human_review_packets: HumanReviewPacketRepository
    retrieval_evaluation_results: RetrievalEvaluationRepository
    retrieval_ground_truth_labels: RetrievalGroundTruthRepository


def build_in_memory_retrieval_repository_bundle(
    reviews: ReviewRepository | None = None,
) -> InMemoryRetrievalRepositoryBundle:
    """Construct a fresh ``InMemoryRetrievalRepositoryBundle`` with
    independent, empty storage in every repository. Call this once per
    isolated unit of work rather than sharing one bundle across callers that
    must not see each other's writes.

    Construction order: the three Task 5A-2A corpus repositories are built
    first -- ``evidence_chunks`` is then passed into
    ``InMemoryRetrievalRunRepository`` so it can resolve real, registered
    evidence ownership (see that class's docstring). Three shared, empty
    storage dicts are created next and passed into
    ``InMemoryRetrievalRunRepository``/``InMemoryRetrievalResultRepository``/
    ``InMemoryEvidenceBundleRepository`` so the latter two can read what the
    first writes. The final bundle is assembled last."""
    evidence_corpus_manifests = InMemoryEvidenceCorpusManifestRepository()
    evidence_documents = InMemoryEvidenceDocumentRepository()
    evidence_chunks = InMemoryEvidenceChunkRepository()

    runs_store: dict[UUID, RetrievalRun] = {}
    results_store: dict[UUID, list[RankedEvidenceItem]] = {}
    bundles_store: dict[UUID, EvidenceBundle] = {}

    retrieval_runs = InMemoryRetrievalRunRepository(
        evidence_chunks=evidence_chunks,
        runs_store=runs_store,
        results_store=results_store,
        bundles_store=bundles_store,
    )
    retrieval_results = InMemoryRetrievalResultRepository(results_store=results_store)
    evidence_bundles = InMemoryEvidenceBundleRepository(
        bundles_store=bundles_store,
        runs_store=runs_store,
        results_store=results_store,
    )

    explanations = InMemoryExplanationRepository()

    packets_store: dict[UUID, HumanReviewPacket] = {}
    claims_store: dict[UUID, list[AnalysisClaim]] = {}
    citations_store: dict[UUID, list[EvidenceCitation]] = {}
    links_store: dict[UUID, list[ClaimEvidenceLink]] = {}

    human_review_packets = InMemoryHumanReviewPacketRepository(
        evidence_chunks=evidence_chunks,
        evidence_bundles=evidence_bundles,
        explanations=explanations,
        packets_store=packets_store,
        claims_store=claims_store,
        citations_store=citations_store,
        links_store=links_store,
        reviews=reviews,
    )

    return InMemoryRetrievalRepositoryBundle(
        evidence_corpus_manifests=evidence_corpus_manifests,
        evidence_documents=evidence_documents,
        evidence_chunks=evidence_chunks,
        retrieval_configurations=InMemoryRetrievalConfigurationRepository(),
        retrieval_runs=retrieval_runs,
        retrieval_results=retrieval_results,
        evidence_bundles=evidence_bundles,
        explanations=explanations,
        claims=InMemoryClaimRepository(claims_store),
        citations=InMemoryCitationRepository(citations_store),
        human_review_packets=human_review_packets,
        retrieval_evaluation_results=InMemoryRetrievalEvaluationRepository(),
        retrieval_ground_truth_labels=InMemoryRetrievalGroundTruthRepository(),
    )
