"""Real-PostgreSQL integration tests for the Task 5A-3 application services
(ADR-0013): ``CreateEvidenceBundleForScenario`` end-to-end against a real,
Alembic-migrated database, plus its transaction/rollback and
zero-audit-on-failure guarantees.

Mirrors ``tests/db/test_evidence_corpus_atomicity.py``/
``tests/db/test_retrieval_run_atomicity.py``'s conventions: one freshly
provisioned, freshly migrated database per test (``migrated_database``),
Postgres repository adapters wired directly to a shared session (mirroring
``tests/contract/conftest.py``'s pooled-bundle style) for the happy-path/
zero-audit-on-failure tests, and the real ``RetrievalPostgresUnitOfWork``
context manager for the rollback test.
"""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.postgres.evaluation_mappers import dataset_manifest_to_row
from app.adapters.postgres.evaluation_repositories import PostgresDatasetManifestRepository
from app.adapters.postgres.repositories import PostgresAuditRepository
from app.adapters.postgres.retrieval_mappers import recompute_content_checksum
from app.adapters.postgres.retrieval_repositories import (
    PostgresEvidenceBundleRepository,
    PostgresEvidenceChunkRepository,
    PostgresEvidenceCorpusManifestRepository,
    PostgresEvidenceDocumentRepository,
    PostgresRetrievalConfigurationRepository,
    PostgresRetrievalResultRepository,
    PostgresRetrievalRunRepository,
)
from app.adapters.postgres.retrieval_unit_of_work import RetrievalPostgresUnitOfWork
from app.clock import FixedClock
from app.db.evaluation_models import dataset_manifests
from app.repositories.errors import ChecksumIntegrityError, RecordNotFoundError
from app.repositories.retrieval_interfaces import RetrievalRunRepository
from app.retrieval.lexical import LexicalRetriever
from app.schemas.enums import AuditAction
from app.schemas.retrieval import EvidenceBundle, RankedEvidenceItem, RetrievalRun
from app.services.commands import CreateEvidenceBundleForScenarioCommand
from app.services.retrieval import CreateEvidenceBundleForScenario
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.db.conftest import MigratedDatabase
from tests.unit.evaluation.factories import make_manifest
from tests.unit.schemas.factories import (
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_retrieval_configuration,
)

_SEED = 23
_SCENARIO_COUNT = 2
_START_TIME = datetime(2026, 1, 1, tzinfo=UTC)


class _DeliberateFailure(Exception):
    """Raised deliberately, after the service's own writes already
    succeeded, to prove the ENCLOSING transaction's rollback takes
    everything the service wrote down with it -- mirrors
    ``tests/db/test_retrieval_run_atomicity.py``'s identical technique."""


class _AlwaysFailingRetrievalRunRepository:
    """See ``tests/integration/test_retrieval_services.py``'s identical
    double -- reused here to prove the same "zero audit events on
    persistence failure" guarantee holds when every OTHER dependency
    (``DatasetManifestRepository``, ``RetrievalConfigurationRepository``,
    ``AuditRepository``) is a real Postgres adapter, not only in-memory."""

    async def add_complete_aggregate(
        self, run: RetrievalRun, results: list[RankedEvidenceItem], bundle: EvidenceBundle
    ) -> None:
        raise ChecksumIntegrityError("simulated checksum failure against real Postgres deps")

    async def get(self, retrieval_run_id: UUID) -> RetrievalRun:
        raise NotImplementedError


async def _seed_environment(session: AsyncSession) -> tuple[UUID, UUID, UUID]:
    """Seeds a real ``dataset_manifests`` row plus a matching evidence
    corpus (manifest/document/chunk) and retrieval configuration, all via
    ``session`` (not committed here). Returns
    ``(dataset_snapshot_id, scenario_id, retrieval_configuration_id)``."""
    manifest = make_manifest(seed=_SEED, scenario_count=_SCENARIO_COUNT)
    await session.execute(insert(dataset_manifests).values(**dataset_manifest_to_row(manifest)))

    scenario = generate_dataset(_SEED, _SCENARIO_COUNT)[0]
    dataset_snapshot_id = manifest.dataset_id
    scenario_id = scenario.scenario_id

    corpus_manifests = PostgresEvidenceCorpusManifestRepository(session)
    documents = PostgresEvidenceDocumentRepository(session)
    chunks = PostgresEvidenceChunkRepository(session)
    configs = PostgresRetrievalConfigurationRepository(session)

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

    return dataset_snapshot_id, scenario_id, config.retrieval_configuration_id


async def test_create_evidence_bundle_for_scenario_persists_via_real_postgres(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        dataset_snapshot_id, scenario_id, config_id = await _seed_environment(session)

        dataset_manifests_repo = PostgresDatasetManifestRepository(session)
        configs_repo = PostgresRetrievalConfigurationRepository(session)
        chunks_repo = PostgresEvidenceChunkRepository(session)
        documents_repo = PostgresEvidenceDocumentRepository(session)
        runs_repo = PostgresRetrievalRunRepository(session)
        audit_repo = PostgresAuditRepository(session)

        retriever = LexicalRetriever(chunks_repo, documents_repo)
        clock = FixedClock(start=_START_TIME)
        service = CreateEvidenceBundleForScenario(
            dataset_manifests_repo, configs_repo, retriever, runs_repo, audit_repo, clock
        )
        command = CreateEvidenceBundleForScenarioCommand(
            retrieval_configuration_id=config_id,
            dataset_snapshot_id=dataset_snapshot_id,
            scenario_id=scenario_id,
        )

        bundle = await service.execute(command)
        await session.commit()

        assert len(bundle.items) == 1
    finally:
        await session.close()

    verify_session = migrated_database.session_factory()
    try:
        stored_bundle = await PostgresEvidenceBundleRepository(verify_session).get(
            bundle.bundle_id
        )
        assert stored_bundle == bundle

        stored_results = await PostgresRetrievalResultRepository(verify_session).list_for_run(
            bundle.retrieval_run_id
        )
        assert stored_results == bundle.items

        events = await PostgresAuditRepository(verify_session).list_for_subject(bundle.bundle_id)
        assert len(events) == 1
        assert events[0].action == AuditAction.EVIDENCE_BUNDLE_CREATED
    finally:
        await verify_session.close()


async def test_create_evidence_bundle_appends_no_audit_event_against_real_postgres_on_failure(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        dataset_snapshot_id, scenario_id, config_id = await _seed_environment(session)

        dataset_manifests_repo = PostgresDatasetManifestRepository(session)
        configs_repo = PostgresRetrievalConfigurationRepository(session)
        chunks_repo = PostgresEvidenceChunkRepository(session)
        documents_repo = PostgresEvidenceDocumentRepository(session)
        audit_repo = PostgresAuditRepository(session)

        retriever = LexicalRetriever(chunks_repo, documents_repo)
        clock = FixedClock(start=_START_TIME)
        failing_runs: RetrievalRunRepository = _AlwaysFailingRetrievalRunRepository()
        service = CreateEvidenceBundleForScenario(
            dataset_manifests_repo, configs_repo, retriever, failing_runs, audit_repo, clock
        )
        command = CreateEvidenceBundleForScenarioCommand(
            retrieval_configuration_id=config_id,
            dataset_snapshot_id=dataset_snapshot_id,
            scenario_id=scenario_id,
        )

        with pytest.raises(ChecksumIntegrityError):
            await service.execute(command)

        events = await audit_repo.list_all()
        assert events == []
    finally:
        await session.close()


async def test_create_evidence_bundle_rolls_back_via_real_retrieval_postgres_unit_of_work(
    migrated_database: MigratedDatabase,
) -> None:
    """Runs ``CreateEvidenceBundleForScenario`` fully successfully against
    the real ``RetrievalPostgresUnitOfWork``, then raises a deliberate
    failure LATER in the same logical transaction -- proving the whole
    aggregate the service just wrote (run + results + bundle) rolls back
    together, mirroring ``test_retrieval_run_atomicity.py``'s
    ``test_partial_failure_after_run_write_rolls_back_everything`` applied
    to the real service instead of a raw ``add_complete_aggregate`` call."""
    seed_session = migrated_database.session_factory()
    try:
        dataset_snapshot_id, scenario_id, config_id = await _seed_environment(seed_session)
        await seed_session.commit()
    finally:
        await seed_session.close()

    dataset_manifests_session = migrated_database.session_factory()
    audit_session = migrated_database.session_factory()
    bundle_id: UUID | None = None
    run_id: UUID | None = None

    try:
        dataset_manifests_repo = PostgresDatasetManifestRepository(dataset_manifests_session)
        audit_repo = PostgresAuditRepository(audit_session)

        with pytest.raises(_DeliberateFailure):
            async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
                retriever = LexicalRetriever(bundle.evidence_chunks, bundle.evidence_documents)
                clock = FixedClock(start=_START_TIME)
                service = CreateEvidenceBundleForScenario(
                    dataset_manifests_repo,
                    bundle.retrieval_configurations,
                    retriever,
                    bundle.retrieval_runs,
                    audit_repo,
                    clock,
                )
                command = CreateEvidenceBundleForScenarioCommand(
                    retrieval_configuration_id=config_id,
                    dataset_snapshot_id=dataset_snapshot_id,
                    scenario_id=scenario_id,
                )
                result_bundle = await service.execute(command)
                bundle_id = result_bundle.bundle_id
                run_id = result_bundle.retrieval_run_id
                raise _DeliberateFailure(
                    "simulated failure after CreateEvidenceBundleForScenario already succeeded"
                )
    finally:
        await dataset_manifests_session.close()
        await audit_session.close()

    assert bundle_id is not None
    assert run_id is not None

    verify_session = migrated_database.session_factory()
    try:
        with pytest.raises(RecordNotFoundError):
            await PostgresRetrievalRunRepository(verify_session).get(run_id)
        with pytest.raises(RecordNotFoundError):
            await PostgresEvidenceBundleRepository(verify_session).get(bundle_id)
        assert await PostgresRetrievalResultRepository(verify_session).list_for_run(run_id) == []
    finally:
        await verify_session.close()
