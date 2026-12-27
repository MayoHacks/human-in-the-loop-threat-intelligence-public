"""Async repository Protocols for the Task 5A-2A evidence-corpus tables
(ADR-0013).

Sibling to ``app.repositories.interfaces`` and ``app.repositories
.evaluation_interfaces``, not a modification of either: these three
Protocols are corpus-scoped only, covering the ``evidence_corpus_manifests``,
``evidence_documents``, and ``evidence_chunks`` tables defined in
``app.db.evidence_corpus_models``. Per ADR-0013's persistence design (plan
section L), this module is widened -- never replaced -- in later Phase 5A
tasks as new repository Protocols are added (``RetrievalRunRepository``,
``EvidenceBundleRepository`` in Task 5A-2B; ``ExplanationRepository`` in
Task 5A-4A; ``ClaimRepository``, ``CitationRepository``,
``HumanReviewPacketRepository`` in Task 5A-4B; ``RetrievalEvaluationRepository``,
``RetrievalGroundTruthRepository`` in Task 5A-5).

**Durable convention, recorded here per Task 5A-3's Blocker 5 remediation
(plan section AA):** a later task may widen an *existing* Protocol in this
module with a new, purely additive method (rather than only adding new
Protocols to the module) when that existing Protocol's already-committed
task did not, and reasonably could not, anticipate the later capability --
Task 5A-3's addition of ``list_candidates`` to Task 5A-2A's
``EvidenceChunkRepository`` (immediately below) is the precedent instance.
This is backward-compatible (no existing method signature changes) and does
not reopen or modify any already-committed method's behaviour or tests.

Every method here is ``async def`` and speaks only in the frozen domain
types from ``app.schemas.evidence_corpus`` -- ``EvidenceCorpusManifest``,
``EvidenceDocument``, ``EvidenceChunk``. No adapter-specific type may ever
appear in one of these signatures, for the same reason stated in
``app.repositories.interfaces``'s own module docstring.

Errors raised by the three Task 5A-2A corpus Protocols above are exactly
``app.repositories.errors.{RecordNotFoundError,
DuplicateIdentifierError,ChecksumIntegrityError}``. ``ChecksumIntegrityError``
is raised whenever a document's/chunk's recomputed content checksum
disagrees with its stored ``content_checksum``, at either the write or load
persistence boundary (see ``app.adapters.postgres.retrieval_mappers``'s
``recompute_content_checksum`` for the single place the checksum algorithm
is defined).

The four Task 5A-2B Protocols below (``RetrievalConfigurationRepository``,
``RetrievalRunRepository``, ``RetrievalResultRepository``,
``EvidenceBundleRepository``) additionally raise
``app.repositories.errors.OwnershipIntegrityError`` -- see
``RetrievalRunRepository.add_complete_aggregate``'s docstring -- and use the
same ``ChecksumIntegrityError``/``RecordNotFoundError`` conventions, applied
to ``EvidenceBundle``'s checksum (``app.adapters.postgres.retrieval_mappers
.recompute_bundle_checksum``) instead of ``EvidenceDocument``/
``EvidenceChunk``'s content checksum. No other error type is introduced by
this module.
"""

from typing import Protocol
from uuid import UUID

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


class EvidenceCorpusManifestRepository(Protocol):
    """Stores ``EvidenceCorpusManifest`` records, addressed by
    ``manifest_id``.

    Append-only: regenerating a corpus for the same dataset snapshot always
    inserts a new manifest, never overwrites one. ``add`` raises
    ``DuplicateIdentifierError`` if ``manifest.manifest_id`` is already
    present. ``get`` raises ``RecordNotFoundError`` if no manifest with the
    given id exists.
    """

    async def add(self, manifest: EvidenceCorpusManifest) -> None: ...

    async def get(self, manifest_id: UUID) -> EvidenceCorpusManifest: ...


class EvidenceDocumentRepository(Protocol):
    """Stores ``EvidenceDocument`` records, addressed by
    ``evidence_document_id`` and queried by the corpus they belong to.

    ``add_many`` is all-or-nothing: every document's content checksum is
    recomputed and compared against its stored ``content_checksum`` *before*
    any row is written, raising ``ChecksumIntegrityError`` on the first
    mismatch found -- no row from the batch is ever written if any one
    document fails this check. It raises ``DuplicateIdentifierError`` if any
    document's ``evidence_document_id`` is already present (whether already
    stored or repeated within the same batch). An empty batch is a no-op.

    ``get`` raises ``RecordNotFoundError`` if no document with the given id
    exists; it recomputes the checksum over the loaded content and raises
    ``ChecksumIntegrityError`` if the persisted content no longer matches its
    stored ``content_checksum`` -- a corrupted record is never silently
    returned as valid.

    ``list_for_corpus`` returns every document whose ``evidence_corpus_id``
    matches, ordered by ``(document_timestamp, evidence_document_id)`` -- the
    explicit total order every adapter must produce, never insertion or
    adapter-native order. Each returned document is checksum-verified the
    same way ``get`` verifies a single document. A corpus id with no matching
    documents returns an empty list; this is a query by foreign key, not a
    lookup by primary identifier, so it never raises ``RecordNotFoundError``.
    """

    async def add_many(self, documents: list[EvidenceDocument]) -> None: ...

    async def get(self, evidence_document_id: UUID) -> EvidenceDocument: ...

    async def list_for_corpus(self, evidence_corpus_id: UUID) -> list[EvidenceDocument]: ...


class EvidenceChunkRepository(Protocol):
    """Stores ``EvidenceChunk`` records, addressed by ``evidence_chunk_id``
    and queried by the document they belong to.

    ``add_many`` is all-or-nothing: every chunk's content checksum is
    recomputed and compared against its stored ``content_checksum`` *before*
    any row is written, raising ``ChecksumIntegrityError`` on the first
    mismatch found -- no row from the batch is ever written if any one chunk
    fails this check. It raises ``DuplicateIdentifierError`` if any chunk's
    ``evidence_chunk_id`` is already present (whether already stored or
    repeated within the same batch). An empty batch is a no-op.

    ``get`` raises ``RecordNotFoundError`` if no chunk with the given id
    exists; it recomputes the checksum over the loaded content and raises
    ``ChecksumIntegrityError`` if the persisted content no longer matches its
    stored ``content_checksum`` -- a corrupted record is never silently
    returned as valid.

    ``list_for_document`` returns every chunk whose ``evidence_document_id``
    matches, ordered by ``chunk_index`` -- the natural deterministic order
    every adapter must produce, never insertion or adapter-native order.
    Each returned chunk is checksum-verified the same way ``get`` verifies a
    single chunk. A document id with no matching chunks returns an empty
    list; this is a query by foreign key, not a lookup by primary
    identifier, so it never raises ``RecordNotFoundError``.

    ``list_candidates`` (added by Task 5A-3, plan section AA Blocker 5
    remediation) returns every chunk belonging to a document within the
    given ``dataset_snapshot_id``/``scenario_id`` whose ``source_category``/
    ``document_timestamp`` satisfy ``filter_specification``'s predicates --
    an empty list/``None`` field on ``RetrievalFilterSpecification`` means
    no restriction on that dimension. Applies only
    ``allowed_source_categories`` and ``timestamp_range_start``/
    ``timestamp_range_end`` -- the two dimensions with a real column on
    ``EvidenceChunk``. **It does NOT apply ``document_type_filter``**: that
    field has no corresponding column on ``EvidenceChunk`` (only
    ``EvidenceDocument`` carries ``document_type``), and honoring it here
    would require a join to ``evidence_documents``/a constructor change to
    the in-memory adapter that Blocker 5's remediation deliberately declined
    to introduce -- the field remains on ``RetrievalFilterSpecification``
    for use elsewhere, but callers must not assume setting it has any effect
    on this method. Returns the complete filtered result set with **no
    implicit row cap** -- top-K selection happens exclusively in
    ``app.retrieval.lexical``, never here. Ordered by
    ``(document_timestamp, evidence_chunk_id)`` ascending. Each returned
    chunk is checksum-verified the same way ``get``/``list_for_document``
    already verify a chunk. A snapshot/scenario/filter combination with no
    matching chunks returns an empty list; this is a query by predicate, not
    a lookup by primary identifier, so it never raises
    ``RecordNotFoundError``.
    """

    async def add_many(self, chunks: list[EvidenceChunk]) -> None: ...

    async def get(self, evidence_chunk_id: UUID) -> EvidenceChunk: ...

    async def list_for_document(self, evidence_document_id: UUID) -> list[EvidenceChunk]: ...

    async def list_candidates(
        self,
        dataset_snapshot_id: UUID,
        scenario_id: UUID,
        filter_specification: RetrievalFilterSpecification,
    ) -> list[EvidenceChunk]: ...


class RetrievalConfigurationRepository(Protocol):
    """Stores ``RetrievalConfiguration`` records, addressed by
    ``retrieval_configuration_id`` (ADR-0013, Task 5A-2B).

    Independently registered and immutable (plan section L's "Aggregate and
    transaction boundaries"): a config is written once, or reused by id
    across many runs, and is never part of any single run's transaction.
    ``add`` raises ``DuplicateIdentifierError`` if
    ``config.retrieval_configuration_id`` is already present. ``get`` raises
    ``RecordNotFoundError`` if no config with the given id exists.
    """

    async def add(self, config: RetrievalConfiguration) -> None: ...

    async def get(self, retrieval_configuration_id: UUID) -> RetrievalConfiguration: ...


class RetrievalRunRepository(Protocol):
    """Stores a complete ``RetrievalRun`` aggregate -- the run itself, its
    ordered ``RankedEvidenceItem`` results, and its ``EvidenceBundle`` --
    addressed by ``retrieval_run_id`` (ADR-0013, Task 5A-2B).

    ``add_complete_aggregate`` is the single entry point for writing this
    entire aggregate (plan sections C/J/L): it receives an already-complete,
    already-approved aggregate produced by a future trusted service (Task
    5A-3's ``CreateEvidenceBundleForScenario``) and performs, in order,
    before writing anything:

    1. **Ownership validation.** For every item in ``results``, this method
       resolves the item's *actual, registered* ``evidence_document_id``/
       ``dataset_snapshot_id``/``scenario_id`` by looking up its
       ``evidence_chunk_id`` against Task 5A-2A's real evidence tables --
       never trusting the item's own denormalized fields alone -- and
       confirms it agrees with ``run.dataset_snapshot_id``/
       ``run.scenario_id``/the item's own ``evidence_document_id``. It also
       confirms ``bundle.dataset_snapshot_id``/``bundle.scenario_id`` agree
       with ``run.dataset_snapshot_id``/``run.scenario_id``, and that
       ``bundle.retrieval_run_id == run.retrieval_run_id``. Any disagreement
       raises ``OwnershipIntegrityError`` -- before any row is written.
    2. **Checksum validation.** The bundle's canonical checksum is
       recomputed from ``run``/``results``/``bundle`` (see
       ``app.adapters.postgres.retrieval_mappers.recompute_bundle_checksum``)
       and compared against ``bundle.checksum``. A mismatch raises
       ``ChecksumIntegrityError`` -- before any row is written.
    3. Only once both checks pass: ``run`` is written, then ``results``,
       then ``bundle`` -- sequentially, inside the caller's already-open
       unit of work.

    A real foreign-key violation (e.g. an unknown
    ``retrieval_configuration_id`` or ``evidence_chunk_id``) surfaces via
    this codebase's existing Postgres-integrity-translation convention
    (``app.adapters.postgres.errors``), never silently swallowed.

    ``get`` raises ``RecordNotFoundError`` if no run with the given id
    exists.
    """

    async def add_complete_aggregate(
        self, run: RetrievalRun, results: list[RankedEvidenceItem], bundle: EvidenceBundle
    ) -> None: ...

    async def get(self, retrieval_run_id: UUID) -> RetrievalRun: ...


class RetrievalResultRepository(Protocol):
    """Queries persisted ``RankedEvidenceItem`` rows by the
    ``RetrievalRun`` they belong to (ADR-0013, Task 5A-2B).

    There is no standalone ``add``: results only ever enter storage via
    ``RetrievalRunRepository.add_complete_aggregate``.

    ``list_for_run`` returns every result whose ``retrieval_run_id`` matches,
    ordered by ``rank`` ascending -- the explicit total order every adapter
    must produce, never insertion or adapter-native order. A run id with no
    matching results returns an empty list; this is a query by foreign key,
    not a lookup by primary identifier, so it never raises
    ``RecordNotFoundError``.
    """

    async def list_for_run(self, retrieval_run_id: UUID) -> list[RankedEvidenceItem]: ...


class EvidenceBundleRepository(Protocol):
    """Stores/loads ``EvidenceBundle`` records, addressed by ``bundle_id``
    or by the ``RetrievalRun`` they belong to (ADR-0013, Task 5A-2B).

    There is no standalone ``add``: a bundle only ever enters storage via
    ``RetrievalRunRepository.add_complete_aggregate``.

    Both ``get`` and ``get_for_run`` recompute the bundle's canonical
    checksum on load (over the full aggregate -- the bundle's own run and
    persisted-order results) and compare it against the stored ``checksum``,
    raising ``ChecksumIntegrityError`` on mismatch -- a corrupted record is
    never silently returned as valid. ``get`` raises ``RecordNotFoundError``
    if no bundle with the given ``bundle_id`` exists. ``get_for_run`` raises
    ``RecordNotFoundError`` if no bundle exists for the given
    ``retrieval_run_id`` (at most one ever does -- enforced by
    ``evidence_bundles``'s unique constraint on ``retrieval_run_id``).
    """

    async def get(self, bundle_id: UUID) -> EvidenceBundle: ...

    async def get_for_run(self, retrieval_run_id: UUID) -> EvidenceBundle: ...


class ExplanationRepository(Protocol):
    """Stores/loads a complete ``ExplanationPacket`` aggregate -- the packet
    root plus **exactly one** ordered child-record family
    (``FeatureContribution`` for ``LOGISTIC_REGRESSION``,
    ``RuleExplanationComponent`` for ``DETERMINISTIC_RULES``) -- addressed
    by ``explanation_id`` or by the ``assessment_id`` it explains (ADR-0013,
    Task 5A-4A).

    ``add`` is the single entry point for writing this entire aggregate,
    atomically, in one unit-of-work call (plan sections H/L):

    1. **Aggregate-invariant validation.** Exactly one non-empty child
       collection must be supplied and it must match ``packet
       .explanation_kind`` (``feature_contributions`` non-empty and
       ``rule_components`` empty for ``LOGISTIC_REGRESSION``; the reverse
       for ``DETERMINISTIC_RULES``); every child's own ``explanation_id``
       must equal ``packet.explanation_id``. Any disagreement raises
       ``ExplanationAggregateError`` -- before any row is written.
    2. **Checksum validation.** The packet's canonical checksum is
       recomputed from ``packet`` plus its one present child collection (see
       ``app.adapters.postgres.retrieval_mappers
       .recompute_explanation_checksum``) and compared against
       ``packet.checksum``. A mismatch raises ``ChecksumIntegrityError`` --
       before any row is written.
    3. Only once both checks pass: the ``explanation_runs`` row is written,
       then the one present child family's rows -- sequentially, inside the
       caller's already-open unit of work.

    Child records are addressable only via their owning ``explanation_id``;
    ``feature_contribution_id``/``rule_component_id`` are globally unique
    (``DuplicateIdentifierError`` on collision). There is no ``UPDATE``
    path anywhere for any of the three tables -- regenerating an
    explanation for the same identity always inserts a new versioned
    ``explanation_runs`` row plus fresh child rows, never overwrites.

    ``get``/``get_for_assessment`` symmetrically load the complete aggregate
    (root plus its one child family, resolved via ``explanation_kind``,
    ordered by the persisted ``feature_position``/``stable_order``, never
    re-sorted) in one call -- returned as the same
    ``(packet, feature_contributions, rule_components)`` triple shape
    ``add`` accepts (the family not present for this packet's
    ``explanation_kind`` is always an empty list, never omitted), so a
    caller never receives a packet without its children or children without
    their packet. Both recompute/compare the checksum on load
    (``ChecksumIntegrityError`` on mismatch, never silently repaired) and
    guard against a non-finite loaded value (a value that could only reach
    the database via a bypass of the ORM's Python-side ``FiniteFloat``
    construction-time guard) before the checksum recomputation --
    ``ChecksumIntegrityError`` on a detected non-finite value too, reusing
    that class's "corrupted persisted state" semantics rather than a new
    class. ``get`` raises ``RecordNotFoundError`` if no explanation with the
    given ``explanation_id`` exists. ``get_for_assessment`` raises
    ``RecordNotFoundError`` if no explanation exists for the given
    ``assessment_id``.
    """

    async def add(
        self,
        packet: ExplanationPacket,
        feature_contributions: list[FeatureContribution],
        rule_components: list[RuleExplanationComponent],
    ) -> None: ...

    async def get(
        self, explanation_id: UUID
    ) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]: ...

    async def get_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]: ...


class ClaimRepository(Protocol):
    """Read-only lookups over persisted ``AnalysisClaim`` rows (ADR-0013,
    Task 5A-4B).

    There is no standalone ``add``: claims only ever enter storage via
    ``HumanReviewPacketRepository.add`` -- the same "no standalone add,
    only enters via the aggregate-root repository" convention
    ``RetrievalResultRepository``/``EvidenceBundleRepository`` already
    established for Task 5A-2B.

    ``get`` raises ``RecordNotFoundError`` if no claim with the given id
    exists. ``list_for_packet`` returns every claim whose ``packet_id``
    matches, ordered by the persisted ``stable_order`` -- the explicit total
    order every adapter must produce, never insertion or adapter-native
    order. A ``packet_id`` with no matching claims returns an empty list;
    this is a query by foreign key, not a lookup by primary identifier, so
    it never raises ``RecordNotFoundError``.
    """

    async def get(self, claim_id: UUID) -> AnalysisClaim: ...

    async def list_for_packet(self, packet_id: UUID) -> list[AnalysisClaim]: ...


class CitationRepository(Protocol):
    """Read-only lookups over persisted ``EvidenceCitation`` rows (ADR-0013,
    Task 5A-4B).

    There is no standalone ``add``: citations only ever enter storage via
    ``HumanReviewPacketRepository.add``.

    ``get`` raises ``RecordNotFoundError`` if no citation with the given id
    exists. ``list_for_packet`` returns every citation whose ``packet_id``
    matches, ordered by the persisted ``stable_order``. A ``packet_id`` with
    no matching citations returns an empty list, never
    ``RecordNotFoundError``.
    """

    async def get(self, citation_id: UUID) -> EvidenceCitation: ...

    async def list_for_packet(self, packet_id: UUID) -> list[EvidenceCitation]: ...


class HumanReviewPacketRepository(Protocol):
    """Stores/loads a complete ``HumanReviewPacket`` aggregate -- the packet
    root plus its ordered ``AnalysisClaim``/``EvidenceCitation``/
    ``ClaimEvidenceLink`` child records -- addressed by ``packet_id`` or by
    the ``assessment_id`` it reviews (ADR-0013, Task 5A-4B).

    ``add(packet, claims, citations, links)`` is the **single entry point**
    for writing this entire aggregate, atomically, in one unit-of-work call
    (plan section L), mirroring ``ExplanationRepository.add``/
    ``RetrievalRunRepository.add_complete_aggregate`` exactly:

    1. **Ownership-linkage validation.** Every claim's/citation's/link's
       resolved ``packet_id`` (the table-only linkage column -- never a
       domain-schema field, see ``app.db.claims_models``) must equal
       ``packet.packet_id``. Any disagreement raises
       ``OwnershipIntegrityError`` -- before any row is written.
    2. **``evidence_bundle_id`` ownership consistency.** The linked
       ``ExplanationPacket``'s own ``evidence_bundle_id`` (if present) must
       agree with ``packet.evidence_bundle_id`` -- the check Task 5A-4A's
       own persistence design explicitly deferred to this task (Decision 4,
       point 4). Disagreement raises ``OwnershipIntegrityError``.
    3. **Checksum validation.** The packet's canonical checksum is
       recomputed from ``packet`` plus its claims/citations/links (see
       ``app.adapters.postgres.retrieval_mappers
       .recompute_human_review_packet_checksum``) and compared against
       ``packet.checksum``. A mismatch raises ``ChecksumIntegrityError`` --
       before any row is written.
    4. Only once all checks pass: the ``human_review_packets`` row is
       written, then ``claims``, then ``citations``, then
       ``claim_evidence_links`` -- sequentially, inside the caller's
       already-open unit of work.

    Child records are addressable only via their owning ``packet_id``;
    ``claim_id``/``citation_id``/``link_id`` are globally unique
    (``DuplicateIdentifierError`` on collision), as is ``packet_id`` itself.
    There is no ``UPDATE`` path anywhere for any of the four tables -- a
    later human decision always produces a **new**, independently
    checksummed ``human_review_packets`` row (plus a fresh copy of its
    claims/citations/links), never an edit of the original (Decision 4,
    point 6).

    ``get``/``get_for_assessment`` symmetrically load the complete aggregate
    (root plus its claims/citations/links, in persisted ``stable_order``,
    never re-sorted) in one call -- returned as a ``(packet, claims,
    citations, links)`` tuple, mirroring ``ExplanationRepository``'s return
    shape. Both recompute/compare the checksum on load
    (``ChecksumIntegrityError`` on mismatch, never silently repaired).
    ``get`` raises ``RecordNotFoundError`` if no packet with the given
    ``packet_id`` exists. ``get_for_assessment`` returns the packet with the
    latest ``created_at`` for that ``assessment_id`` (ties broken by
    ``packet_id`` ascending -- Decision 4, point 8, since more than one
    packet may exist for the same assessment over time), raising
    ``RecordNotFoundError`` if none exists.
    """

    async def add(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
    ) -> None: ...

    async def get(
        self, packet_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]: ...

    async def get_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]: ...


class RetrievalEvaluationRepository(Protocol):
    """Stores/loads ``RetrievalEvaluationResult`` rows, addressed by
    ``result_id`` or queried by the ``run_id`` grouping key one
    ``RunRetrievalBenchmark`` invocation shares across every row it produces
    (ADR-0013, Task 5A-5).

    **No standalone single-row ``add``** -- ``add_many`` is the only write
    path, mirroring ``MetricResultRepository``/``PredictionRepository``'s
    identical "one batch call per producing use case" convention
    (``app.repositories.evaluation_interfaces``). It is all-or-nothing: every
    record in the batch is written, or none are (no partial write), raising
    ``DuplicateIdentifierError`` if any record's ``result_id`` is already
    present (whether already stored or repeated within the same batch). An
    empty batch is a no-op. **No per-record checksum verification exists**
    (Decision 5, point 1 -- a deliberate asymmetry from every other Phase 5A
    aggregate, mirroring Phase 4A's own checksum-free ``metric_results``).

    ``list_for_run`` returns every record whose ``run_id`` matches, ordered
    by ``(scenario_id, metric_name)`` -- the explicit total order every
    adapter must produce (plan section N's pagination/ordering decision),
    never insertion or adapter-native order. A ``run_id`` with no matching
    records returns an empty list; this is a query by grouping key, not a
    lookup by primary identifier, so it never raises ``RecordNotFoundError``.

    **No ``UPDATE``/``DELETE`` path exists anywhere in the repository
    layer** (Decision 5, point 2) -- re-running a benchmark always inserts a
    new, independently ``run_id``-grouped batch of rows, never overwrites.
    """

    async def add_many(self, results: list[RetrievalEvaluationResult]) -> None: ...

    async def list_for_run(self, run_id: UUID) -> list[RetrievalEvaluationResult]: ...


class RetrievalGroundTruthRepository(Protocol):
    """Stores/loads ``RetrievalGroundTruthLabel`` rows, addressed by
    ``label_id`` or queried by the ``scenario_id`` they label (ADR-0013,
    Task 5A-1's schema, Task 5A-5's persistence layer).

    **Never constructor-injected into ``RegisterEvidenceCorpus``,
    ``RetrieveEvidenceForScenario``, or ``CreateEvidenceBundleForScenario``**
    (plan sections K/L/M/X) -- only into ``RunRetrievalBenchmark``, the one
    service permitted to read retrieval-evaluation ground truth. ``add``
    raises ``DuplicateIdentifierError`` if ``label.label_id`` is already
    present. **No per-record checksum verification exists** (Decision 5,
    point 1). ``list_for_scenario`` returns every label whose ``scenario_id``
    matches, ordered by ``(evidence_chunk_id, label_id)`` -- the explicit
    total order every adapter must produce, never insertion or adapter-native
    order. A ``scenario_id`` with no matching labels returns an empty list;
    this is a query by foreign key, not a lookup by primary identifier, so it
    never raises ``RecordNotFoundError``.

    **No ``UPDATE``/``DELETE`` path exists anywhere in the repository
    layer** (Decision 5, point 2) -- re-registering a ground-truth label
    always inserts a new row, never overwrites.
    """

    async def add(self, label: RetrievalGroundTruthLabel) -> None: ...

    async def list_for_scenario(self, scenario_id: UUID) -> list[RetrievalGroundTruthLabel]: ...
