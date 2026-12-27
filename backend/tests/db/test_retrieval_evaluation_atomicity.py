"""Transaction-boundary atomicity for ``RetrievalPostgresUnitOfWork``'s two
Task 5A-5 retrieval-evaluation repositories (ADR-0013). Mirrors
``tests/db/test_retrieval_run_atomicity.py``'s exact pattern: the in-memory
adapter has no transaction concept to test this against, so this is
Postgres-only.

``RunRetrievalBenchmark`` (``app.services.retrieval_evaluation``) writes its
whole ``retrieval_evaluation_results`` batch via one ``add_many`` call, which
is itself all-or-nothing at the repository layer (see
``PostgresRetrievalEvaluationRepository.add_many``'s module docstring) --
there is no seam to inject a failure *between* two of its own internal rows
without editing that production method. This module instead proves the
*unit of work's own* transaction boundary directly: a successful
``retrieval_evaluation_results.add_many`` write, followed by a later failure
still inside the same ``RetrievalPostgresUnitOfWork`` context, rolls
everything back together -- proving no partial row from either write
survives a failed transaction, resolving plan section S's "a real-Postgres
rollback test proving no partial ``retrieval_evaluation_results`` row
survives a failed write" bullet.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.postgres.evaluation_mappers import dataset_manifest_to_row
from app.adapters.postgres.evaluation_repositories import PostgresDatasetManifestRepository
from app.adapters.postgres.repositories import PostgresAuditRepository
from app.adapters.postgres.retrieval_mappers import recompute_content_checksum
from app.adapters.postgres.retrieval_repositories import (
    PostgresEvidenceChunkRepository,
    PostgresEvidenceCorpusManifestRepository,
    PostgresEvidenceDocumentRepository,
    PostgresRetrievalConfigurationRepository,
    PostgresRetrievalGroundTruthRepository,
)
from app.adapters.postgres.retrieval_unit_of_work import RetrievalPostgresUnitOfWork
from app.clock import FixedClock
from app.db.evaluation_models import dataset_manifests
from app.repositories.errors import DuplicateIdentifierError
from app.repositories.retrieval_interfaces import RetrievalEvaluationRepository
from app.retrieval.lexical import LexicalRetriever
from app.schemas.retrieval_evaluation import RetrievalEvaluationResult
from app.services.commands import RunRetrievalBenchmarkCommand
from app.services.retrieval import RetrieveEvidenceForScenario
from app.services.retrieval_evaluation import RunRetrievalBenchmark
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.db.conftest import MigratedDatabase
from tests.unit.evaluation.factories import make_manifest
from tests.unit.schemas.factories import (
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_retrieval_configuration,
    make_retrieval_evaluation_result,
    make_retrieval_ground_truth_label,
)

_SEED = 29
_SCENARIO_COUNT = 2
_START_TIME = datetime(2026, 1, 1, tzinfo=UTC)


async def test_add_many_commits_across_a_full_unit_of_work(
    migrated_database: MigratedDatabase,
) -> None:
    run_id = uuid4()
    results = [
        make_retrieval_evaluation_result(run_id=run_id, metric_name="mrr"),
        make_retrieval_evaluation_result(run_id=run_id, metric_name="recall_at_5"),
    ]
    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.retrieval_evaluation_results.add_many(results)

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        fetched = await bundle.retrieval_evaluation_results.list_for_run(run_id)
    assert {r.result_id for r in fetched} == {r.result_id for r in results}


async def test_partial_failure_after_a_committed_batch_rolls_back_the_later_write_only(
    migrated_database: MigratedDatabase,
) -> None:
    """A prior, separately-committed unit-of-work's rows are unaffected by a
    later, failed unit-of-work -- proving each transaction boundary is
    genuinely independent, and that a failed write never partially lands."""
    first_run_id = uuid4()
    first_result = make_retrieval_evaluation_result(run_id=first_run_id, metric_name="mrr")
    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.retrieval_evaluation_results.add_many([first_result])

    second_run_id = uuid4()
    ok_result = make_retrieval_evaluation_result(run_id=second_run_id, metric_name="mrr")
    duplicate_id_result = make_retrieval_evaluation_result(
        result_id=ok_result.result_id, run_id=second_run_id, metric_name="recall_at_5"
    )
    with pytest.raises(DuplicateIdentifierError):
        async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.retrieval_evaluation_results.add_many([ok_result])
            # A second add_many reusing the same result_id within the SAME
            # unit-of-work triggers the real Postgres unique-violation path.
            await bundle.retrieval_evaluation_results.add_many([duplicate_id_result])

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        first_fetched = await bundle.retrieval_evaluation_results.list_for_run(first_run_id)
        second_fetched = await bundle.retrieval_evaluation_results.list_for_run(second_run_id)
    # The earlier, already-committed batch survives untouched.
    assert [r.result_id for r in first_fetched] == [first_result.result_id]
    # No partial row from the failed later transaction survives -- not even
    # the first, individually-valid add_many call within that same,
    # ultimately-rolled-back unit of work.
    assert second_fetched == []


async def test_ground_truth_label_add_commits_across_a_full_unit_of_work(
    migrated_database: MigratedDatabase,
) -> None:
    from app.adapters.postgres.retrieval_mappers import recompute_content_checksum
    from tests.unit.schemas.factories import (
        make_evidence_chunk,
        make_evidence_corpus_manifest,
        make_evidence_document,
        make_retrieval_ground_truth_label,
    )

    document_content = "Fixture document content for retrieval-evaluation atomicity tests."
    chunk_content = "Fixture chunk content for retrieval-evaluation atomicity tests."
    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        manifest = make_evidence_corpus_manifest()
        await bundle.evidence_corpus_manifests.add(manifest)
        document = make_evidence_document(
            evidence_corpus_id=manifest.manifest_id,
            content=document_content,
            content_checksum=recompute_content_checksum(document_content),
        )
        await bundle.evidence_documents.add_many([document])
        chunk = make_evidence_chunk(
            evidence_document_id=document.evidence_document_id,
            evidence_corpus_id=manifest.manifest_id,
            content=chunk_content,
            content_checksum=recompute_content_checksum(chunk_content),
        )
        await bundle.evidence_chunks.add_many([chunk])
        label = make_retrieval_ground_truth_label(
            scenario_id=chunk.scenario_id, evidence_chunk_id=chunk.evidence_chunk_id
        )
        await bundle.retrieval_ground_truth_labels.add(label)

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        fetched = await bundle.retrieval_ground_truth_labels.list_for_scenario(chunk.scenario_id)
    assert [item.label_id for item in fetched] == [label.label_id]


class _AlwaysFailingRetrievalEvaluationRepository:
    """See ``tests/db/test_retrieval_service_atomicity.py``'s identical
    ``_AlwaysFailingRetrievalRunRepository`` double -- reused here to prove
    the same "zero audit events on persistence failure" guarantee holds for
    ``RunRetrievalBenchmark`` when every OTHER dependency
    (``PostgresDatasetManifestRepository``,
    ``PostgresRetrievalConfigurationRepository``,
    ``PostgresRetrievalGroundTruthRepository``,
    ``PostgresEvidenceChunkRepository``, ``PostgresAuditRepository``) is a
    real Postgres adapter, not only in-memory."""

    async def add_many(self, results: list[RetrievalEvaluationResult]) -> None:
        raise DuplicateIdentifierError(
            "simulated duplicate-identifier failure against real Postgres deps"
        )

    async def get(self, result_id: UUID) -> RetrievalEvaluationResult:
        raise NotImplementedError

    async def list_for_run(self, run_id: UUID) -> list[RetrievalEvaluationResult]:
        raise NotImplementedError


async def _seed_benchmark_environment(session: AsyncSession) -> tuple[UUID, UUID, UUID]:
    """Seeds a real ``dataset_manifests`` row plus a matching evidence
    corpus (manifest/document/chunk), retrieval configuration, and a
    registered ``RetrievalGroundTruthLabel`` for that chunk -- so
    ``RunRetrievalBenchmark`` reaches its ``add_many`` write instead of
    raising ``NoGroundTruthLabelsForScenarioError``. Mirrors
    ``tests/db/test_retrieval_service_atomicity.py``'s ``_seed_environment``,
    extended with the ground-truth-label registration this benchmark service
    additionally requires. Returns ``(dataset_snapshot_id, scenario_id,
    retrieval_configuration_id)``."""
    manifest = make_manifest(seed=_SEED, scenario_count=_SCENARIO_COUNT)
    await session.execute(insert(dataset_manifests).values(**dataset_manifest_to_row(manifest)))

    scenario = generate_dataset(_SEED, _SCENARIO_COUNT)[0]
    dataset_snapshot_id = manifest.dataset_id
    scenario_id = scenario.scenario_id

    corpus_manifests = PostgresEvidenceCorpusManifestRepository(session)
    documents = PostgresEvidenceDocumentRepository(session)
    chunks = PostgresEvidenceChunkRepository(session)
    configs = PostgresRetrievalConfigurationRepository(session)
    ground_truth = PostgresRetrievalGroundTruthRepository(session)

    corpus_manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=dataset_snapshot_id, scenario_ids=[scenario_id]
    )
    await corpus_manifests.add(corpus_manifest)

    content = f"{scenario.assessment.risk_tier.value} activity detected in the sector."
    document = make_evidence_document(
        evidence_corpus_id=corpus_manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=content,
        content_checksum=recompute_content_checksum(content),
    )
    await documents.add_many([document])

    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=corpus_manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=content,
        content_checksum=recompute_content_checksum(content),
    )
    await chunks.add_many([chunk])

    config = make_retrieval_configuration(top_k=5)
    await configs.add(config)

    label = make_retrieval_ground_truth_label(
        scenario_id=scenario_id, evidence_chunk_id=chunk.evidence_chunk_id
    )
    await ground_truth.add(label)

    return dataset_snapshot_id, scenario_id, config.retrieval_configuration_id


async def test_run_retrieval_benchmark_appends_no_audit_event_against_real_postgres_on_failure(
    migrated_database: MigratedDatabase,
) -> None:
    """Mirrors ``tests/db/test_retrieval_service_atomicity.py``'s
    ``test_create_evidence_bundle_appends_no_audit_event_against_real_postgres_on_failure``
    and ``tests/db/test_claims_atomicity.py``'s
    ``test_build_human_review_packet_appends_no_audit_event_against_real_postgres_on_failure``:
    proves ``RunRetrievalBenchmark``'s separate, post-write
    ``self._audit.append(...)`` call is never reached when the
    ``retrieval_evaluation_results.add_many`` write itself fails, against two
    real Postgres unit-of-work objects (one for the failing aggregate write,
    one for the audit repository whose emptiness this test asserts)."""
    session = migrated_database.session_factory()
    try:
        dataset_snapshot_id, scenario_id, config_id = await _seed_benchmark_environment(session)

        dataset_manifests_repo = PostgresDatasetManifestRepository(session)
        configs_repo = PostgresRetrievalConfigurationRepository(session)
        chunks_repo = PostgresEvidenceChunkRepository(session)
        documents_repo = PostgresEvidenceDocumentRepository(session)
        ground_truth_repo = PostgresRetrievalGroundTruthRepository(session)
        audit_repo = PostgresAuditRepository(session)

        retriever = LexicalRetriever(chunks_repo, documents_repo)
        clock = FixedClock(start=_START_TIME)
        retrieve_evidence = RetrieveEvidenceForScenario(
            dataset_manifests_repo, configs_repo, retriever, clock
        )
        failing_results: RetrievalEvaluationRepository = (
            _AlwaysFailingRetrievalEvaluationRepository()
        )
        service = RunRetrievalBenchmark(
            retrieve_evidence, ground_truth_repo, failing_results, chunks_repo, audit_repo, clock
        )
        command = RunRetrievalBenchmarkCommand(
            dataset_snapshot_id=dataset_snapshot_id,
            retrieval_configuration_id=config_id,
            scenario_ids=[scenario_id],
        )

        with pytest.raises(DuplicateIdentifierError):
            await service.execute(command)

        events = await audit_repo.list_all()
        assert events == []
    finally:
        await session.close()
