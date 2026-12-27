"""PostgreSQL-backed repository adapters for the three Task 5A-2A
evidence-corpus tables, widened in Task 5A-2B to also cover the four
retrieval-run/evidence-bundle tables (ADR-0013).

Sibling to ``app.adapters.postgres.repositories`` and ``app.adapters
.postgres.evaluation_repositories``, not a modification of either: each
class here implements one Protocol from ``app.repositories
.retrieval_interfaces`` -- see that module's docstrings for the full
behaviour contract (ordering rules, which methods raise
``RecordNotFoundError``/``DuplicateIdentifierError``/``ChecksumIntegrityError``/
``OwnershipIntegrityError`` versus return an empty list) -- this module only
supplies the Postgres mechanics for that already-documented contract, never
re-deriving it.

Every instance is constructed around one shared ``AsyncSession``. No method
here ever calls ``session.commit()`` or ``session.rollback()``: that is
exclusively ``app.adapters.postgres.retrieval_unit_of_work
.RetrievalPostgresUnitOfWork``'s responsibility.

``add_many`` on the document/chunk repositories recomputes every record's
content checksum against its stored ``content_checksum`` *before* building
the insert statement or calling ``session.execute(...)`` at all -- a checksum
mismatch anywhere in the batch raises ``ChecksumIntegrityError`` immediately,
so a mismatch never reaches the database. Only once every record in the
batch passes this check is one multi-row ``insert(table).values([...])``
statement issued, still wrapped in ``translate_unique_violation`` so a
unique-constraint violation anywhere in the batch surfaces as one
``DuplicateIdentifierError`` and leaves nothing committed (the caller's
transaction, owned by ``RetrievalPostgresUnitOfWork``, is never partially
applied). An empty batch is a no-op: no statement is executed, matching this
codebase's existing empty-input-skips-the-query convention.

``list_for_corpus``/``list_for_document`` apply the documented deterministic
ordering via ``.order_by(...)`` in the SQL query itself -- never a
Python-side sort after fetching -- and run every returned row through the
same load-side-verifying mapper function ``get`` uses.

**``PostgresRetrievalRunRepository.add_complete_aggregate``** (Task 5A-2B)
performs, in order, before writing any row: (1) ownership validation
(``_verify_ownership`` below issues one batched ``SELECT`` against
``evidence_chunks``, keyed by ``evidence_chunk_id``, and first confirms
every ``evidence_chunk_id`` in ``results`` actually came back -- raising
``RecordNotFoundError`` for any that didn't, exactly mirroring the
in-memory adapter's behaviour -- before comparing each resolved row's
actual, registered ownership against ``run``'s/``bundle``'s ownership
fields and raising ``OwnershipIntegrityError`` on any disagreement); (2)
checksum validation (recomputing via ``recompute_bundle_checksum`` and
comparing to ``bundle.checksum`` -- raising ``ChecksumIntegrityError`` on
mismatch); (3) only once both checks pass, ``run`` is inserted, then
``results`` (one multi-row insert), then ``bundle`` -- sequentially,
mirroring Task 5A-2A's manifest -> documents -> chunks sequencing exactly.
The real foreign key on ``retrieval_results.evidence_chunk_id`` is
therefore a pure defense-in-depth backstop -- structurally unreachable in
normal correct operation, since the pre-check's existence check already
catches an unknown ``evidence_chunk_id`` before any row is written --
exactly like Task 5A-2A's checksum pre-check treats its own database
constraints as a backstop, never the primary detection path.
"""

from uuid import UUID

from sqlalchemy import RowMapping, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.postgres.errors import translate_unique_violation
from app.adapters.postgres.retrieval_mappers import (
    analysis_claim_to_row,
    claim_evidence_link_to_row,
    evidence_bundle_to_row,
    evidence_chunk_to_row,
    evidence_citation_to_row,
    evidence_corpus_manifest_to_row,
    evidence_document_to_row,
    explanation_packet_to_row,
    feature_contribution_to_row,
    human_review_packet_to_row,
    ranked_evidence_item_to_row,
    recompute_bundle_checksum,
    recompute_content_checksum,
    recompute_explanation_checksum,
    recompute_human_review_packet_checksum,
    retrieval_configuration_to_row,
    retrieval_evaluation_result_to_row,
    retrieval_ground_truth_label_to_row,
    retrieval_run_to_row,
    row_to_analysis_claim,
    row_to_claim_evidence_link,
    row_to_evidence_bundle,
    row_to_evidence_chunk,
    row_to_evidence_citation,
    row_to_evidence_corpus_manifest,
    row_to_evidence_document,
    row_to_explanation_packet,
    row_to_feature_contribution,
    row_to_human_review_packet,
    row_to_ranked_evidence_item,
    row_to_retrieval_configuration,
    row_to_retrieval_evaluation_result,
    row_to_retrieval_ground_truth_label,
    row_to_retrieval_run,
    row_to_rule_explanation_component,
    rule_explanation_component_to_row,
    validate_explanation_aggregate,
)
from app.db.claims_models import citations as citations_table
from app.db.claims_models import claim_evidence_links as claim_evidence_links_table
from app.db.claims_models import claims as claims_table
from app.db.claims_models import human_review_packets as human_review_packets_table
from app.db.evidence_corpus_models import (
    evidence_chunks,
    evidence_corpus_manifests,
    evidence_documents,
)
from app.db.explanation_models import (
    explanation_runs,
    feature_contribution_records,
    rule_explanation_components,
)
from app.db.models import human_reviews as human_reviews_table
from app.db.retrieval_evaluation_models import (
    retrieval_evaluation_results,
    retrieval_ground_truth_labels,
)
from app.db.retrieval_run_models import (
    evidence_bundles,
    retrieval_configs,
    retrieval_results,
    retrieval_runs,
)
from app.repositories.errors import (
    ChecksumIntegrityError,
    OwnershipIntegrityError,
    RecordNotFoundError,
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


def _verify_batch_checksums(records: list[EvidenceDocument] | list[EvidenceChunk]) -> None:
    """Recomputes and compares every record's checksum before any row is
    written -- raises ``ChecksumIntegrityError`` on the first mismatch found,
    so a mismatch never reaches the database (see module docstring)."""
    for record in records:
        recomputed = recompute_content_checksum(record.content)
        if recomputed != record.content_checksum:
            record_id = getattr(record, "evidence_document_id", None) or getattr(
                record, "evidence_chunk_id", None
            )
            raise ChecksumIntegrityError(
                f"{type(record).__name__} {record_id} supplied content_checksum "
                f"{record.content_checksum!r} does not match recomputed checksum "
                f"{recomputed!r}."
            )


class PostgresEvidenceCorpusManifestRepository:
    """Postgres ``EvidenceCorpusManifestRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, manifest: EvidenceCorpusManifest) -> None:
        message = f"EvidenceCorpusManifest {manifest.manifest_id} already exists."
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(evidence_corpus_manifests).values(
                    **evidence_corpus_manifest_to_row(manifest)
                )
            )

    async def get(self, manifest_id: UUID) -> EvidenceCorpusManifest:
        stmt = select(evidence_corpus_manifests).where(
            evidence_corpus_manifests.c.manifest_id == manifest_id
        )
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"EvidenceCorpusManifest {manifest_id} not found.")
        return row_to_evidence_corpus_manifest(row)


class PostgresEvidenceDocumentRepository:
    """Postgres ``EvidenceDocumentRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour, including
    ``add_many``'s all-or-nothing batch and checksum-verification
    semantics)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_many(self, documents: list[EvidenceDocument]) -> None:
        if not documents:
            return
        # Checksum verification happens before the insert statement is even
        # built -- a mismatch anywhere in the batch never reaches the
        # database. See module docstring.
        _verify_batch_checksums(documents)
        message = (
            "EvidenceDocument id(s) "
            f"{[str(document.evidence_document_id) for document in documents]} already exist."
        )
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(evidence_documents).values(
                    [evidence_document_to_row(document) for document in documents]
                )
            )

    async def get(self, evidence_document_id: UUID) -> EvidenceDocument:
        stmt = select(evidence_documents).where(
            evidence_documents.c.evidence_document_id == evidence_document_id
        )
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"EvidenceDocument {evidence_document_id} not found.")
        return row_to_evidence_document(row)

    async def list_for_corpus(self, evidence_corpus_id: UUID) -> list[EvidenceDocument]:
        stmt = (
            select(evidence_documents)
            .where(evidence_documents.c.evidence_corpus_id == evidence_corpus_id)
            .order_by(
                evidence_documents.c.document_timestamp,
                evidence_documents.c.evidence_document_id,
            )
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_evidence_document(row) for row in rows]


class PostgresEvidenceChunkRepository:
    """Postgres ``EvidenceChunkRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour, including ``add_many``'s
    all-or-nothing batch and checksum-verification semantics)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_many(self, chunks: list[EvidenceChunk]) -> None:
        if not chunks:
            return
        # Checksum verification happens before the insert statement is even
        # built -- a mismatch anywhere in the batch never reaches the
        # database. See module docstring.
        _verify_batch_checksums(chunks)
        message = (
            "EvidenceChunk id(s) "
            f"{[str(chunk.evidence_chunk_id) for chunk in chunks]} already exist."
        )
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(evidence_chunks).values([evidence_chunk_to_row(chunk) for chunk in chunks])
            )

    async def get(self, evidence_chunk_id: UUID) -> EvidenceChunk:
        stmt = select(evidence_chunks).where(
            evidence_chunks.c.evidence_chunk_id == evidence_chunk_id
        )
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"EvidenceChunk {evidence_chunk_id} not found.")
        return row_to_evidence_chunk(row)

    async def list_for_document(self, evidence_document_id: UUID) -> list[EvidenceChunk]:
        stmt = (
            select(evidence_chunks)
            .where(evidence_chunks.c.evidence_document_id == evidence_document_id)
            .order_by(evidence_chunks.c.chunk_index)
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_evidence_chunk(row) for row in rows]

    async def list_candidates(
        self,
        dataset_snapshot_id: UUID,
        scenario_id: UUID,
        filter_specification: RetrievalFilterSpecification,
    ) -> list[EvidenceChunk]:
        """See ``EvidenceChunkRepository.list_candidates``'s Protocol
        docstring (Task 5A-3) for the full behaviour contract. Filter
        predicates (``allowed_source_categories``/``timestamp_range_start``/
        ``timestamp_range_end`` -- never ``document_type_filter``, which has
        no column here) are pushed into the SQL ``WHERE`` clause, per plan
        section D; no implicit row cap (top-K happens only in
        ``app.retrieval.lexical``); ``(document_timestamp,
        evidence_chunk_id)`` ascending order via ``.order_by(...)``, never a
        Python-side sort."""
        stmt = select(evidence_chunks).where(
            evidence_chunks.c.dataset_snapshot_id == dataset_snapshot_id,
            evidence_chunks.c.scenario_id == scenario_id,
        )
        if filter_specification.allowed_source_categories:
            allowed = [
                category.value for category in filter_specification.allowed_source_categories
            ]
            stmt = stmt.where(evidence_chunks.c.source_category.in_(allowed))
        if filter_specification.timestamp_range_start is not None:
            stmt = stmt.where(
                evidence_chunks.c.document_timestamp >= filter_specification.timestamp_range_start
            )
        if filter_specification.timestamp_range_end is not None:
            stmt = stmt.where(
                evidence_chunks.c.document_timestamp <= filter_specification.timestamp_range_end
            )
        stmt = stmt.order_by(
            evidence_chunks.c.document_timestamp, evidence_chunks.c.evidence_chunk_id
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_evidence_chunk(row) for row in rows]


async def _verify_ownership(
    session: AsyncSession,
    run: RetrievalRun,
    results: list[RankedEvidenceItem],
    bundle: EvidenceBundle,
) -> None:
    """Resolves every ``results`` item's actual, registered evidence
    ownership from Task 5A-2A's ``evidence_chunks`` table in one batched
    query, and confirms it agrees with ``run``'s/``bundle``'s ownership
    fields -- raising ``OwnershipIntegrityError`` on any disagreement,
    before any row is written (see
    ``app.repositories.retrieval_interfaces.RetrievalRunRepository
    .add_complete_aggregate``'s documented three-step order).

    An ``evidence_chunk_id`` with no matching row raises
    ``RecordNotFoundError`` explicitly, checked before the ownership
    comparisons -- mirroring ``InMemoryRetrievalRunRepository``'s identical
    behaviour exactly, so both adapters raise the same error type for the
    same input (see module docstring). This makes the real foreign key on
    ``retrieval_results.evidence_chunk_id`` a pure defense-in-depth
    backstop, not the primary detection path."""
    if bundle.retrieval_run_id != run.retrieval_run_id:
        raise OwnershipIntegrityError(
            f"EvidenceBundle {bundle.bundle_id} retrieval_run_id {bundle.retrieval_run_id} "
            f"does not match RetrievalRun {run.retrieval_run_id}."
        )
    if bundle.dataset_snapshot_id != run.dataset_snapshot_id:
        raise OwnershipIntegrityError(
            f"EvidenceBundle {bundle.bundle_id} dataset_snapshot_id "
            f"{bundle.dataset_snapshot_id} does not match RetrievalRun "
            f"{run.retrieval_run_id}'s dataset_snapshot_id {run.dataset_snapshot_id}."
        )
    if bundle.scenario_id != run.scenario_id:
        raise OwnershipIntegrityError(
            f"EvidenceBundle {bundle.bundle_id} scenario_id {bundle.scenario_id} does not "
            f"match RetrievalRun {run.retrieval_run_id}'s scenario_id {run.scenario_id}."
        )
    if not results:
        return
    chunk_ids = [item.evidence_chunk_id for item in results]
    stmt = select(
        evidence_chunks.c.evidence_chunk_id,
        evidence_chunks.c.evidence_document_id,
        evidence_chunks.c.dataset_snapshot_id,
        evidence_chunks.c.scenario_id,
    ).where(evidence_chunks.c.evidence_chunk_id.in_(chunk_ids))
    rows = (await session.execute(stmt)).mappings().all()
    chunk_by_id: dict[UUID, RowMapping] = {row["evidence_chunk_id"]: row for row in rows}
    missing_chunk_ids = [
        item.evidence_chunk_id for item in results if item.evidence_chunk_id not in chunk_by_id
    ]
    if missing_chunk_ids:
        raise RecordNotFoundError(
            f"EvidenceChunk id(s) {sorted(missing_chunk_ids, key=str)} not found -- cannot "
            "resolve ownership for the corresponding RankedEvidenceItem(s)."
        )
    for item in results:
        chunk_row = chunk_by_id[item.evidence_chunk_id]
        if chunk_row["evidence_document_id"] != item.evidence_document_id:
            raise OwnershipIntegrityError(
                f"RankedEvidenceItem for evidence_chunk_id {item.evidence_chunk_id} claims "
                f"evidence_document_id {item.evidence_document_id}, but the registered "
                f"evidence_document_id is {chunk_row['evidence_document_id']}."
            )
        if chunk_row["dataset_snapshot_id"] != run.dataset_snapshot_id:
            raise OwnershipIntegrityError(
                f"RankedEvidenceItem for evidence_chunk_id {item.evidence_chunk_id} belongs "
                f"to dataset_snapshot_id {chunk_row['dataset_snapshot_id']}, which does not "
                f"match RetrievalRun {run.retrieval_run_id}'s dataset_snapshot_id "
                f"{run.dataset_snapshot_id}."
            )
        if chunk_row["scenario_id"] != run.scenario_id:
            raise OwnershipIntegrityError(
                f"RankedEvidenceItem for evidence_chunk_id {item.evidence_chunk_id} belongs "
                f"to scenario_id {chunk_row['scenario_id']}, which does not match "
                f"RetrievalRun {run.retrieval_run_id}'s scenario_id {run.scenario_id}."
            )


class PostgresRetrievalConfigurationRepository:
    """Postgres ``RetrievalConfigurationRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, config: RetrievalConfiguration) -> None:
        message = f"RetrievalConfiguration {config.retrieval_configuration_id} already exists."
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(retrieval_configs).values(**retrieval_configuration_to_row(config))
            )

    async def get(self, retrieval_configuration_id: UUID) -> RetrievalConfiguration:
        stmt = select(retrieval_configs).where(
            retrieval_configs.c.retrieval_configuration_id == retrieval_configuration_id
        )
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(
                f"RetrievalConfiguration {retrieval_configuration_id} not found."
            )
        return row_to_retrieval_configuration(row)


class PostgresRetrievalRunRepository:
    """Postgres ``RetrievalRunRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour, including
    ``add_complete_aggregate``'s ownership-then-checksum-then-write order)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_complete_aggregate(
        self, run: RetrievalRun, results: list[RankedEvidenceItem], bundle: EvidenceBundle
    ) -> None:
        await _verify_ownership(self._session, run, results, bundle)
        recomputed = recompute_bundle_checksum(run, results, bundle)
        if recomputed != bundle.checksum:
            raise ChecksumIntegrityError(
                f"EvidenceBundle {bundle.bundle_id} supplied checksum {bundle.checksum!r} "
                f"does not match recomputed checksum {recomputed!r}."
            )
        run_message = f"RetrievalRun {run.retrieval_run_id} already exists."
        async with translate_unique_violation(run_message):
            await self._session.execute(
                insert(retrieval_runs).values(**retrieval_run_to_row(run))
            )
        if results:
            results_message = (
                f"RetrievalResult(s) for retrieval_run_id {run.retrieval_run_id} already exist."
            )
            async with translate_unique_violation(results_message):
                await self._session.execute(
                    insert(retrieval_results).values(
                        [
                            ranked_evidence_item_to_row(item, run.retrieval_run_id)
                            for item in results
                        ]
                    )
                )
        bundle_message = f"EvidenceBundle {bundle.bundle_id} already exists."
        async with translate_unique_violation(bundle_message):
            await self._session.execute(
                insert(evidence_bundles).values(**evidence_bundle_to_row(bundle))
            )

    async def get(self, retrieval_run_id: UUID) -> RetrievalRun:
        stmt = select(retrieval_runs).where(retrieval_runs.c.retrieval_run_id == retrieval_run_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"RetrievalRun {retrieval_run_id} not found.")
        return row_to_retrieval_run(row)


class PostgresRetrievalResultRepository:
    """Postgres ``RetrievalResultRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_run(self, retrieval_run_id: UUID) -> list[RankedEvidenceItem]:
        stmt = (
            select(retrieval_results)
            .where(retrieval_results.c.retrieval_run_id == retrieval_run_id)
            .order_by(retrieval_results.c.rank)
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_ranked_evidence_item(row) for row in rows]


class PostgresEvidenceBundleRepository:
    """Postgres ``EvidenceBundleRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour, including checksum
    verification on load)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, bundle_id: UUID) -> EvidenceBundle:
        stmt = select(evidence_bundles).where(evidence_bundles.c.bundle_id == bundle_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"EvidenceBundle {bundle_id} not found.")
        return await self._load(row)

    async def get_for_run(self, retrieval_run_id: UUID) -> EvidenceBundle:
        stmt = select(evidence_bundles).where(
            evidence_bundles.c.retrieval_run_id == retrieval_run_id
        )
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(
                f"EvidenceBundle for RetrievalRun {retrieval_run_id} not found."
            )
        return await self._load(row)

    async def _load(self, row: RowMapping) -> EvidenceBundle:
        run_stmt = select(retrieval_runs).where(
            retrieval_runs.c.retrieval_run_id == row["retrieval_run_id"]
        )
        run_row = (await self._session.execute(run_stmt)).mappings().one_or_none()
        if run_row is None:
            raise RecordNotFoundError(
                f"RetrievalRun {row['retrieval_run_id']} not found for EvidenceBundle "
                f"{row['bundle_id']}."
            )
        run = row_to_retrieval_run(run_row)
        results_stmt = (
            select(retrieval_results)
            .where(retrieval_results.c.retrieval_run_id == row["retrieval_run_id"])
            .order_by(retrieval_results.c.rank)
        )
        result_rows = (await self._session.execute(results_stmt)).mappings().all()
        results = [row_to_ranked_evidence_item(result_row) for result_row in result_rows]
        return row_to_evidence_bundle(row, run, results)


class PostgresExplanationRepository:
    """Postgres ``ExplanationRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour, including ``add``'s
    aggregate-invariant-then-checksum-then-write order)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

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
        run_message = f"ExplanationPacket {packet.explanation_id} already exists."
        async with translate_unique_violation(run_message):
            await self._session.execute(
                insert(explanation_runs).values(**explanation_packet_to_row(packet))
            )
        if feature_contributions:
            features_message = (
                f"FeatureContribution(s) for explanation_id {packet.explanation_id} already "
                "exist."
            )
            async with translate_unique_violation(features_message):
                await self._session.execute(
                    insert(feature_contribution_records).values(
                        [feature_contribution_to_row(value) for value in feature_contributions]
                    )
                )
        if rule_components:
            rules_message = (
                f"RuleExplanationComponent(s) for explanation_id {packet.explanation_id} "
                "already exist."
            )
            async with translate_unique_violation(rules_message):
                await self._session.execute(
                    insert(rule_explanation_components).values(
                        [rule_explanation_component_to_row(value) for value in rule_components]
                    )
                )

    async def get(
        self, explanation_id: UUID
    ) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]:
        stmt = select(explanation_runs).where(explanation_runs.c.explanation_id == explanation_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"ExplanationPacket {explanation_id} not found.")
        return await self._load(row)

    async def get_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]:
        # Append-only: regenerating an explanation for the same assessment
        # always inserts a new row rather than overwriting, so more than one
        # row may exist for one assessment_id over time -- the most
        # recently created one wins, deterministically tie-broken by
        # explanation_id, mirroring InMemoryExplanationRepository's
        # identical selection rule.
        stmt = (
            select(explanation_runs)
            .where(explanation_runs.c.assessment_id == assessment_id)
            .order_by(
                explanation_runs.c.created_at.desc(), explanation_runs.c.explanation_id.desc()
            )
            .limit(1)
        )
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(
                f"ExplanationPacket for assessment {assessment_id} not found."
            )
        return await self._load(row)

    async def _load(
        self, row: RowMapping
    ) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]:
        feature_rows_stmt = (
            select(feature_contribution_records)
            .where(feature_contribution_records.c.explanation_id == row["explanation_id"])
            .order_by(feature_contribution_records.c.feature_position)
        )
        feature_rows = (await self._session.execute(feature_rows_stmt)).mappings().all()
        feature_contributions = [row_to_feature_contribution(r) for r in feature_rows]

        rule_rows_stmt = (
            select(rule_explanation_components)
            .where(rule_explanation_components.c.explanation_id == row["explanation_id"])
            .order_by(rule_explanation_components.c.stable_order)
        )
        rule_rows = (await self._session.execute(rule_rows_stmt)).mappings().all()
        rule_components = [row_to_rule_explanation_component(r) for r in rule_rows]

        packet = row_to_explanation_packet(row, feature_contributions, rule_components)
        return packet, feature_contributions, rule_components


async def _verify_human_review_packet_ownership(
    session: AsyncSession,
    packet: HumanReviewPacket,
    claims: list[AnalysisClaim],
    citations: list[EvidenceCitation],
    links: list[ClaimEvidenceLink],
) -> None:
    """Resolves the linked ``ExplanationPacket``'s own ``evidence_bundle_id``
    and every citation's real, registered chunk ownership, comparing them
    against ``packet``'s own fields -- raising ``OwnershipIntegrityError`` on
    any disagreement, before any row is written (mirrors
    ``InMemoryHumanReviewPacketRepository._verify_ownership`` exactly, so
    both adapters raise the same error type for the same input)."""
    explanation_stmt = select(
        explanation_runs.c.evidence_bundle_id
    ).where(explanation_runs.c.explanation_id == packet.explanation_id)
    explanation_row = (await session.execute(explanation_stmt)).mappings().one_or_none()
    if explanation_row is None:
        raise RecordNotFoundError(f"ExplanationPacket {packet.explanation_id} not found.")
    linked_evidence_bundle_id = explanation_row["evidence_bundle_id"]
    if (
        linked_evidence_bundle_id is not None
        and linked_evidence_bundle_id != packet.evidence_bundle_id
    ):
        raise OwnershipIntegrityError(
            f"HumanReviewPacket {packet.packet_id}'s evidence_bundle_id "
            f"{packet.evidence_bundle_id} does not match the linked ExplanationPacket "
            f"{packet.explanation_id}'s own evidence_bundle_id {linked_evidence_bundle_id}."
        )

    bundle_stmt = select(evidence_bundles.c.bundle_id).where(
        evidence_bundles.c.bundle_id == packet.evidence_bundle_id
    )
    bundle_row = (await session.execute(bundle_stmt)).mappings().one_or_none()
    if bundle_row is None:
        raise RecordNotFoundError(f"EvidenceBundle {packet.evidence_bundle_id} not found.")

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
                f"match HumanReviewPacket {packet.packet_id}'s scenario_id {packet.scenario_id}."
            )
        if claim.assessment_id != packet.assessment_id:
            raise OwnershipIntegrityError(
                f"AnalysisClaim {claim.claim_id} assessment_id {claim.assessment_id} does not "
                f"match HumanReviewPacket {packet.packet_id}'s assessment_id "
                f"{packet.assessment_id}."
            )

    if citations:
        chunk_ids = [citation.chunk_id for citation in citations]
        chunk_stmt = select(
            evidence_chunks.c.evidence_chunk_id,
            evidence_chunks.c.dataset_snapshot_id,
            evidence_chunks.c.scenario_id,
        ).where(evidence_chunks.c.evidence_chunk_id.in_(chunk_ids))
        chunk_rows = (await session.execute(chunk_stmt)).mappings().all()
        chunk_by_id: dict[UUID, RowMapping] = {
            row["evidence_chunk_id"]: row for row in chunk_rows
        }
        missing_chunk_ids = [cid for cid in chunk_ids if cid not in chunk_by_id]
        if missing_chunk_ids:
            raise RecordNotFoundError(
                f"EvidenceChunk id(s) {sorted(missing_chunk_ids, key=str)} not found -- cannot "
                "resolve ownership for the corresponding EvidenceCitation(s)."
            )
        for citation in citations:
            chunk_row = chunk_by_id[citation.chunk_id]
            if (
                packet.dataset_snapshot_id is not None
                and chunk_row["dataset_snapshot_id"] != packet.dataset_snapshot_id
            ):
                raise OwnershipIntegrityError(
                    f"EvidenceCitation {citation.citation_id}'s chunk {citation.chunk_id} "
                    f"belongs to dataset_snapshot_id {chunk_row['dataset_snapshot_id']}, which "
                    f"does not match HumanReviewPacket {packet.packet_id}'s "
                    f"dataset_snapshot_id {packet.dataset_snapshot_id}."
                )
            if packet.scenario_id is not None and chunk_row["scenario_id"] != packet.scenario_id:
                raise OwnershipIntegrityError(
                    f"EvidenceCitation {citation.citation_id}'s chunk {citation.chunk_id} "
                    f"belongs to scenario_id {chunk_row['scenario_id']}, which does not match "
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
                f"ClaimEvidenceLink {link.link_id} references claim_id {link.claim_id}, which "
                "is not among the claims being persisted in this same add call."
            )
        if link.citation_id not in citation_ids:
            raise OwnershipIntegrityError(
                f"ClaimEvidenceLink {link.link_id} references citation_id {link.citation_id}, "
                "which is not among the citations being persisted in this same add call."
            )


class PostgresClaimRepository:
    """Postgres ``ClaimRepository`` (see that Protocol's docstring for the
    behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, claim_id: UUID) -> AnalysisClaim:
        stmt = select(claims_table).where(claims_table.c.claim_id == claim_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"AnalysisClaim {claim_id} not found.")
        return row_to_analysis_claim(row)

    async def list_for_packet(self, packet_id: UUID) -> list[AnalysisClaim]:
        stmt = (
            select(claims_table)
            .where(claims_table.c.packet_id == packet_id)
            .order_by(claims_table.c.stable_order)
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_analysis_claim(row) for row in rows]


class PostgresCitationRepository:
    """Postgres ``CitationRepository`` (see that Protocol's docstring for
    the behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, citation_id: UUID) -> EvidenceCitation:
        stmt = select(citations_table).where(citations_table.c.citation_id == citation_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"EvidenceCitation {citation_id} not found.")
        return row_to_evidence_citation(row)

    async def list_for_packet(self, packet_id: UUID) -> list[EvidenceCitation]:
        stmt = (
            select(citations_table)
            .where(citations_table.c.packet_id == packet_id)
            .order_by(citations_table.c.stable_order)
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_evidence_citation(row) for row in rows]


async def _verify_packet_human_decision(session: AsyncSession, packet: HumanReviewPacket) -> None:
    """A packet that carries a human decision (``decision``/``reviewer_id``/
    ``rationale``/``decided_at``) must match a persisted ``HumanReview`` for
    the same assessment (Phase 14 task C6; ``docs/phase-14/review-phases-3a-5a.md``
    F2). A packet is a read model, not authority: without this check any caller
    of ``add`` could persist an approved-looking packet whose decision no
    reviewer ever made. ``BuildHumanReviewPacket`` copies these fields from a
    real review, so it is unaffected. Raises ``OwnershipIntegrityError`` before
    any packet row is written."""
    if packet.decision is None:
        return
    if packet.assessment_id is None:
        raise OwnershipIntegrityError(
            f"HumanReviewPacket {packet.packet_id} carries a human decision but has no "
            "assessment_id to resolve a HumanReview against."
        )
    stmt = (
        select(human_reviews_table.c.review_id)
        .where(
            human_reviews_table.c.assessment_id == packet.assessment_id,
            human_reviews_table.c.reviewer_id == packet.reviewer_id,
            human_reviews_table.c.decision == packet.decision.value,
            human_reviews_table.c.rationale == packet.rationale,
            human_reviews_table.c.reviewed_at == packet.decided_at,
        )
        .limit(1)
    )
    if (await session.execute(stmt)).first() is None:
        raise OwnershipIntegrityError(
            f"HumanReviewPacket {packet.packet_id}'s human decision fields do not match any "
            f"persisted HumanReview for assessment {packet.assessment_id}."
        )


class PostgresHumanReviewPacketRepository:
    """Postgres ``HumanReviewPacketRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour, including
    ``add``'s ownership-then-checksum-then-write order)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
    ) -> None:
        await _verify_human_review_packet_ownership(self._session, packet, claims, citations, links)
        await _verify_packet_human_decision(self._session, packet)
        recomputed = recompute_human_review_packet_checksum(packet, claims, citations, links)
        if recomputed != packet.checksum:
            raise ChecksumIntegrityError(
                f"HumanReviewPacket {packet.packet_id} supplied checksum {packet.checksum!r} "
                f"does not match recomputed checksum {recomputed!r}."
            )
        packet_message = f"HumanReviewPacket {packet.packet_id} already exists."
        async with translate_unique_violation(packet_message):
            await self._session.execute(
                insert(human_review_packets_table).values(**human_review_packet_to_row(packet))
            )
        if claims:
            claims_message = f"AnalysisClaim(s) for packet_id {packet.packet_id} already exist."
            async with translate_unique_violation(claims_message):
                await self._session.execute(
                    insert(claims_table).values(
                        [
                            analysis_claim_to_row(claim, packet_id=packet.packet_id, stable_order=i)
                            for i, claim in enumerate(claims)
                        ]
                    )
                )
        if citations:
            citations_message = (
                f"EvidenceCitation(s) for packet_id {packet.packet_id} already exist."
            )
            async with translate_unique_violation(citations_message):
                await self._session.execute(
                    insert(citations_table).values(
                        [
                            evidence_citation_to_row(
                                citation, packet_id=packet.packet_id, stable_order=i
                            )
                            for i, citation in enumerate(citations)
                        ]
                    )
                )
        if links:
            links_message = (
                f"ClaimEvidenceLink(s) for packet_id {packet.packet_id} already exist."
            )
            async with translate_unique_violation(links_message):
                await self._session.execute(
                    insert(claim_evidence_links_table).values(
                        [
                            claim_evidence_link_to_row(
                                link, packet_id=packet.packet_id, stable_order=i
                            )
                            for i, link in enumerate(links)
                        ]
                    )
                )

    async def get(
        self, packet_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        stmt = select(human_review_packets_table).where(
            human_review_packets_table.c.packet_id == packet_id
        )
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"HumanReviewPacket {packet_id} not found.")
        return await self._load(row)

    async def get_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        # Append-only: more than one row may exist for one assessment_id
        # over time -- the most recently created one wins, deterministically
        # tie-broken by packet_id ascending (Decision 4, point 8), mirroring
        # InMemoryHumanReviewPacketRepository.get_for_assessment's identical
        # selection rule.
        stmt = (
            select(human_review_packets_table)
            .where(human_review_packets_table.c.assessment_id == assessment_id)
            .order_by(
                human_review_packets_table.c.created_at.desc(),
                human_review_packets_table.c.packet_id.asc(),
            )
            .limit(1)
        )
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(
                f"HumanReviewPacket for assessment {assessment_id} not found."
            )
        return await self._load(row)

    async def _load(
        self, row: RowMapping
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        claims_stmt = (
            select(claims_table)
            .where(claims_table.c.packet_id == row["packet_id"])
            .order_by(claims_table.c.stable_order)
        )
        claim_rows = (await self._session.execute(claims_stmt)).mappings().all()
        loaded_claims = [row_to_analysis_claim(r) for r in claim_rows]

        citations_stmt = (
            select(citations_table)
            .where(citations_table.c.packet_id == row["packet_id"])
            .order_by(citations_table.c.stable_order)
        )
        citation_rows = (await self._session.execute(citations_stmt)).mappings().all()
        loaded_citations = [row_to_evidence_citation(r) for r in citation_rows]

        links_stmt = (
            select(claim_evidence_links_table)
            .where(claim_evidence_links_table.c.packet_id == row["packet_id"])
            .order_by(claim_evidence_links_table.c.stable_order)
        )
        link_rows = (await self._session.execute(links_stmt)).mappings().all()
        loaded_links = [row_to_claim_evidence_link(r) for r in link_rows]

        packet = row_to_human_review_packet(row, loaded_claims, loaded_citations, loaded_links)
        return packet, loaded_claims, loaded_citations, loaded_links


class PostgresRetrievalEvaluationRepository:
    """Postgres ``RetrievalEvaluationRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour). No checksum
    verification anywhere -- Decision 5, point 1."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_many(self, results: list[RetrievalEvaluationResult]) -> None:
        if not results:
            return
        message = (
            "RetrievalEvaluationResult id(s) "
            f"{[str(result.result_id) for result in results]} already exist."
        )
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(retrieval_evaluation_results).values(
                    [retrieval_evaluation_result_to_row(result) for result in results]
                )
            )

    async def list_for_run(self, run_id: UUID) -> list[RetrievalEvaluationResult]:
        stmt = (
            select(retrieval_evaluation_results)
            .where(retrieval_evaluation_results.c.run_id == run_id)
            .order_by(
                retrieval_evaluation_results.c.scenario_id,
                retrieval_evaluation_results.c.metric_name,
            )
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_retrieval_evaluation_result(row) for row in rows]


class PostgresRetrievalGroundTruthRepository:
    """Postgres ``RetrievalGroundTruthRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour). No checksum
    verification anywhere -- Decision 5, point 1."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, label: RetrievalGroundTruthLabel) -> None:
        message = f"RetrievalGroundTruthLabel {label.label_id} already exists."
        async with translate_unique_violation(message):
            await self._session.execute(
                insert(retrieval_ground_truth_labels).values(
                    **retrieval_ground_truth_label_to_row(label)
                )
            )

    async def list_for_scenario(self, scenario_id: UUID) -> list[RetrievalGroundTruthLabel]:
        stmt = (
            select(retrieval_ground_truth_labels)
            .where(retrieval_ground_truth_labels.c.scenario_id == scenario_id)
            .order_by(
                retrieval_ground_truth_labels.c.evidence_chunk_id,
                retrieval_ground_truth_labels.c.label_id,
            )
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_retrieval_ground_truth_label(row) for row in rows]
