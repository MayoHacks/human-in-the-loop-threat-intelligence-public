"""Integration tests exercising the ``RegisterEvidenceCorpus`` application
service (Task 5A-2A, ADR-0013) against real in-memory repository I/O,
including the audit-event side effect.

Mirrors ``test_evaluation_services.py``'s in-process composition
convention exactly (real seeded/generated data, no mocks; a
``_build_register_evidence_corpus`` helper mirroring that file's
``_build_run_benchmark``) -- exercising the ``RegisterEvidenceCorpus``
application-service *class* itself (via ``.execute``) against the real
``InMemoryRetrievalRepositoryBundle`` and the pre-existing six-repository
``InMemoryRepositoryBundle`` (for ``.audit``), exactly as
``RegisterEvidenceCorpus``/``RunBenchmark`` both inject it.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
    build_in_memory_retrieval_repository_bundle,
)
from app.adapters.postgres.retrieval_mappers import recompute_content_checksum
from app.clock import FixedClock
from app.repositories.errors import ChecksumIntegrityError, RecordNotFoundError
from app.repositories.interfaces import AuditRepository
from app.schemas.enums import AuditAction
from app.services.commands import RegisterEvidenceCorpusCommand
from app.services.evidence_corpus import RegisterEvidenceCorpus
from tests.unit.schemas.factories import (
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
)

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)

_DOCUMENT_CONTENT = "Fixture evidence-document content describing a fictional scenario."
_CHUNK_CONTENT = "Fixture chunk content."


def _build_register_evidence_corpus(
    retrieval_bundle: InMemoryRetrievalRepositoryBundle,
    audit: AuditRepository,
    clock: FixedClock,
) -> RegisterEvidenceCorpus:
    return RegisterEvidenceCorpus(
        retrieval_bundle.evidence_corpus_manifests,
        retrieval_bundle.evidence_documents,
        retrieval_bundle.evidence_chunks,
        audit,
        clock,
    )


def _valid_command(**manifest_overrides: Any) -> RegisterEvidenceCorpusCommand:
    """An already-generated, internally-consistent manifest + one document +
    one chunk, with explicit matching id overrides across all three levels
    (see this task's brief on the factories' independent-``uuid4``
    gotcha) and a genuinely valid, recomputed ``content_checksum`` on both
    the document and the chunk."""
    corpus_id = uuid4()
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    document_id = uuid4()

    defaults: dict[str, Any] = {
        "manifest_id": corpus_id,
        "dataset_snapshot_id": dataset_snapshot_id,
        "scenario_ids": [scenario_id],
        "document_count": 1,
        "chunk_count": 1,
    }
    defaults.update(manifest_overrides)
    manifest = make_evidence_corpus_manifest(**defaults)

    document = make_evidence_document(
        evidence_document_id=document_id,
        evidence_corpus_id=corpus_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=_DOCUMENT_CONTENT,
        content_checksum=recompute_content_checksum(_DOCUMENT_CONTENT),
    )
    chunk = make_evidence_chunk(
        evidence_document_id=document_id,
        evidence_corpus_id=corpus_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=_CHUNK_CONTENT,
        content_checksum=recompute_content_checksum(_CHUNK_CONTENT),
    )
    return RegisterEvidenceCorpusCommand(manifest=manifest, documents=[document], chunks=[chunk])


async def test_register_evidence_corpus_round_trips_via_repository() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    register = _build_register_evidence_corpus(retrieval_bundle, bundle.audit, clock)
    command = _valid_command()

    result = await register.execute(command)

    assert result == command.manifest

    stored_manifest = await retrieval_bundle.evidence_corpus_manifests.get(
        command.manifest.manifest_id
    )
    assert stored_manifest == command.manifest

    for document in command.documents:
        stored_document = await retrieval_bundle.evidence_documents.get(
            document.evidence_document_id
        )
        assert stored_document == document

    for chunk in command.chunks:
        stored_chunk = await retrieval_bundle.evidence_chunks.get(chunk.evidence_chunk_id)
        assert stored_chunk == chunk


async def test_register_evidence_corpus_records_exactly_one_audit_event_with_expected_shape() -> (
    None
):
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    register = _build_register_evidence_corpus(retrieval_bundle, bundle.audit, clock)
    command = _valid_command()

    manifest = await register.execute(command)

    events = await bundle.audit.list_all()
    assert len(events) == 1
    event = events[0]

    # Confirms this event's shape matches exactly what
    # ``app.audit.service.record_event`` (the single sanctioned construction
    # path for every AuditEvent -- ADR-0004) would produce for this call,
    # since "which function was called" cannot be asserted directly.
    assert event.action == AuditAction.EVIDENCE_CORPUS_REGISTERED
    assert event.subject_type == "EvidenceCorpusManifest"
    assert event.subject_id == manifest.manifest_id
    assert event.occurred_at == clock.now()
    assert event.is_synthetic is True
    assert event.actor == manifest.generator_id
    assert event.actor_type == "evidence_corpus_registrar"
    assert event.new_state == "registered"
    assert event.details == {
        "dataset_snapshot_id": str(manifest.dataset_snapshot_id),
        "document_count": str(manifest.document_count),
        "chunk_count": str(manifest.chunk_count),
    }


async def test_register_evidence_corpus_rejects_document_scenario_id_not_in_manifest() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    register = _build_register_evidence_corpus(retrieval_bundle, bundle.audit, clock)
    command = _valid_command()
    bad_document = command.documents[0].model_copy(update={"scenario_id": uuid4()})
    bad_command = command.model_copy(update={"documents": [bad_document]})

    with pytest.raises(ValueError):
        await register.execute(bad_command)

    # No partial write: the manifest itself was never persisted, since
    # in-aggregate linkage is verified before any repository call is made.
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_corpus_manifests.get(command.manifest.manifest_id)


async def test_register_evidence_corpus_rejects_chunk_referencing_unknown_document() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    register = _build_register_evidence_corpus(retrieval_bundle, bundle.audit, clock)
    command = _valid_command()
    bad_chunk = command.chunks[0].model_copy(update={"evidence_document_id": uuid4()})
    bad_command = command.model_copy(update={"chunks": [bad_chunk]})

    with pytest.raises(ValueError):
        await register.execute(bad_command)

    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_corpus_manifests.get(command.manifest.manifest_id)


async def test_register_evidence_corpus_rejects_document_dataset_snapshot_id_mismatch() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    register = _build_register_evidence_corpus(retrieval_bundle, bundle.audit, clock)
    command = _valid_command()
    bad_document = command.documents[0].model_copy(update={"dataset_snapshot_id": uuid4()})
    bad_command = command.model_copy(update={"documents": [bad_document]})

    with pytest.raises(ValueError):
        await register.execute(bad_command)

    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_corpus_manifests.get(command.manifest.manifest_id)


@pytest.mark.parametrize("field", ["dataset_snapshot_id", "scenario_id", "evidence_corpus_id"])
async def test_register_evidence_corpus_rejects_chunk_linkage_mismatch(field: str) -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    register = _build_register_evidence_corpus(retrieval_bundle, bundle.audit, clock)
    command = _valid_command()
    bad_chunk = command.chunks[0].model_copy(update={field: uuid4()})
    bad_command = command.model_copy(update={"chunks": [bad_chunk]})

    with pytest.raises(ValueError):
        await register.execute(bad_command)

    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_corpus_manifests.get(command.manifest.manifest_id)


async def test_register_evidence_corpus_does_not_append_audit_event_on_checksum_failure() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=START_TIME)
    register = _build_register_evidence_corpus(retrieval_bundle, bundle.audit, clock)
    command = _valid_command()
    bad_document = command.documents[0].model_copy(update={"content_checksum": "deadbeef"})
    bad_command = command.model_copy(update={"documents": [bad_document]})

    with pytest.raises(ChecksumIntegrityError):
        await register.execute(bad_command)

    # The concrete "no successful audit event after failed persistence"
    # proof the Blocker-4 remediation exists for.
    assert await bundle.audit.list_all() == []
