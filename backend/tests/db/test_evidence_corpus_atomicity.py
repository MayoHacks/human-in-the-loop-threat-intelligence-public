"""Transaction-boundary atomicity for ``RetrievalPostgresUnitOfWork`` (Phase
5A, Task 5A-2A; ADR-0013).

Mirrors ``tests/db/test_evaluation_atomicity.py``'s exact pattern, applied
to ``RegisterEvidenceCorpus.execute``'s (``app.services.evidence_corpus``)
realistic three-table write sequence: ``evidence_corpus_manifests.add``,
then ``evidence_documents.add_many``, then ``evidence_chunks.add_many``, all
inside one ``RetrievalPostgresUnitOfWork`` context that must commit or roll
back together. The in-memory adapter has no transaction concept to test
this against; this is Postgres-only.

The last test additionally composes a real, separate
``PostgresUnitOfWork`` for the audit repository -- exactly as
``RegisterEvidenceCorpus`` itself is constructed in production (see that
class's docstring on the deliberately-separate audit transaction boundary)
-- mirroring ``tests/db/test_training_services_postgres.py``'s pattern of
opening two independent Postgres unit-of-work contexts together in one
``async with (...)`` statement.
"""

from typing import Any
from uuid import uuid4

import pytest

from app.adapters.postgres.retrieval_mappers import recompute_content_checksum
from app.adapters.postgres.retrieval_unit_of_work import RetrievalPostgresUnitOfWork
from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.clock import FixedClock
from app.repositories.errors import ChecksumIntegrityError, RecordNotFoundError
from app.schemas.evidence_corpus import EvidenceChunk, EvidenceCorpusManifest, EvidenceDocument
from app.services.commands import RegisterEvidenceCorpusCommand
from app.services.evidence_corpus import RegisterEvidenceCorpus
from tests.db.conftest import MigratedDatabase
from tests.unit.schemas.factories import (
    SAMPLE_TIME,
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
)

_DOCUMENT_CONTENT = "Fixture evidence-document content describing a fictional scenario."
_CHUNK_CONTENT = "Fixture chunk content."


class _DeliberateFailure(Exception):
    """Raised mid-use-case to simulate a failure between two sequential
    repository writes that must share one transaction."""


def _consistent_bundle(
    **manifest_overrides: Any,
) -> tuple[EvidenceCorpusManifest, EvidenceDocument, EvidenceChunk]:
    """Builds one internally-consistent manifest + one document + one chunk,
    with explicit matching id overrides across all three levels (see this
    task's brief on the factories' independent-``uuid4`` gotcha) and a
    genuinely valid, recomputed ``content_checksum`` on both the document
    and the chunk."""
    manifest_id = uuid4()
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    document_id = uuid4()

    defaults: dict[str, Any] = {
        "manifest_id": manifest_id,
        "dataset_snapshot_id": dataset_snapshot_id,
        "scenario_ids": [scenario_id],
        "document_count": 1,
        "chunk_count": 1,
        "created_at": SAMPLE_TIME,
    }
    defaults.update(manifest_overrides)
    manifest = make_evidence_corpus_manifest(**defaults)

    document = make_evidence_document(
        evidence_document_id=document_id,
        evidence_corpus_id=manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=_DOCUMENT_CONTENT,
        content_checksum=recompute_content_checksum(_DOCUMENT_CONTENT),
    )
    chunk = make_evidence_chunk(
        evidence_document_id=document_id,
        evidence_corpus_id=manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=_CHUNK_CONTENT,
        content_checksum=recompute_content_checksum(_CHUNK_CONTENT),
    )
    return manifest, document, chunk


def _valid_command(**manifest_overrides: Any) -> RegisterEvidenceCorpusCommand:
    manifest, document, chunk = _consistent_bundle(**manifest_overrides)
    return RegisterEvidenceCorpusCommand(manifest=manifest, documents=[document], chunks=[chunk])


async def test_retrieval_postgres_unit_of_work_commits_manifest_documents_and_chunks_together(
    migrated_database: MigratedDatabase,
) -> None:
    manifest, document, chunk = _consistent_bundle()

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.evidence_corpus_manifests.add(manifest)
        await bundle.evidence_documents.add_many([document])
        await bundle.evidence_chunks.add_many([chunk])

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        stored_manifest = await bundle.evidence_corpus_manifests.get(manifest.manifest_id)
        assert stored_manifest == manifest

        stored_document = await bundle.evidence_documents.get(document.evidence_document_id)
        assert stored_document == document

        stored_chunk = await bundle.evidence_chunks.get(chunk.evidence_chunk_id)
        assert stored_chunk == chunk


async def test_retrieval_postgres_unit_of_work_rolls_back_everything_on_mid_sequence_failure(
    migrated_database: MigratedDatabase,
) -> None:
    manifest, document, _chunk = _consistent_bundle()

    with pytest.raises(_DeliberateFailure):
        async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.evidence_corpus_manifests.add(manifest)
            await bundle.evidence_documents.add_many([document])
            # In the real use case (RegisterEvidenceCorpus.execute) the next
            # call would be `await bundle.evidence_chunks.add_many(...)` --
            # raising here simulates a failure before that third write ever
            # happens.
            raise _DeliberateFailure("simulated failure before evidence_chunks.add_many")

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(RecordNotFoundError):
            await bundle.evidence_corpus_manifests.get(manifest.manifest_id)
        # Neither the manifest NOR the documents persisted -- proves the
        # whole sequence rolled back together, not just the last step.
        assert await bundle.evidence_documents.list_for_corpus(manifest.manifest_id) == []


async def test_checksum_failure_inside_unit_of_work_rolls_back_the_whole_transaction(
    migrated_database: MigratedDatabase,
) -> None:
    manifest, _document, _chunk = _consistent_bundle()
    # Deliberately uses the factory's own default (mismatched) checksum --
    # see tests/unit/schemas/factories.py's Task 5A-1 note that
    # content_checksum="deadbeef" never matches the default content string.
    bad_document = make_evidence_document(evidence_corpus_id=manifest.manifest_id)

    with pytest.raises(ChecksumIntegrityError):
        async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.evidence_corpus_manifests.add(manifest)
            # Raises ChecksumIntegrityError before any row is inserted for
            # this call (see PostgresEvidenceDocumentRepository.add_many's
            # docstring) -- but the manifest add above already happened in
            # this same unit-of-work context.
            await bundle.evidence_documents.add_many([bad_document])

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        # The manifest was ALSO rolled back, not left as an orphan row --
        # proving the checksum check's failure still triggers
        # whole-transaction rollback via the unit of work, not just an
        # isolated repository-level rejection.
        with pytest.raises(RecordNotFoundError):
            await bundle.evidence_corpus_manifests.get(manifest.manifest_id)


async def test_register_evidence_corpus_service_rolls_back_via_real_postgres_unit_of_work(
    migrated_database: MigratedDatabase,
) -> None:
    command = _valid_command()
    # Deliberately mismatched checksum, applied only to the document (the
    # manifest add already succeeded by the time this batch is attempted).
    bad_document = command.documents[0].model_copy(update={"content_checksum": "deadbeef"})
    bad_command = command.model_copy(update={"documents": [bad_document]})
    clock = FixedClock(start=SAMPLE_TIME)

    with pytest.raises(ChecksumIntegrityError):
        async with (
            RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle,
            PostgresUnitOfWork(migrated_database.session_factory) as audit_bundle,
        ):
            register = RegisterEvidenceCorpus(
                bundle.evidence_corpus_manifests,
                bundle.evidence_documents,
                bundle.evidence_chunks,
                audit_bundle.audit,
                clock,
            )
            await register.execute(bad_command)

    # No corpus rows survived the rollback...
    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(RecordNotFoundError):
            await bundle.evidence_corpus_manifests.get(bad_command.manifest.manifest_id)

    # ...and no audit event was appended either -- the failed transaction
    # never reached the (separate) audit-append call at all.
    async with PostgresUnitOfWork(migrated_database.session_factory) as audit_bundle:
        assert await audit_bundle.audit.list_all() == []
