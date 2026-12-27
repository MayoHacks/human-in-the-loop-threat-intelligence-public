"""Evidence-corpus registration use case (Phase 5A, Task 5A-2A; ADR-0013).

Mirrors ``app.services.evaluation``'s ``RunBenchmark`` pattern exactly:
constructor-injected repository Protocols (plus a ``Clock``), one
``async def execute(command) -> Result`` use case, and sequential (not
gathered) repository calls so a caller's unit of work can wrap the sequence
transactionally without restructuring it.

``RegisterEvidenceCorpus`` never calls the pure generator
(``synthetic_data.generators.evidence_corpus_generator
.generate_evidence_corpus``) itself -- it receives an already-generated,
already-validated ``EvidenceCorpusManifest``/``list[EvidenceDocument]``/
``list[EvidenceChunk]`` bundle via ``RegisterEvidenceCorpusCommand`` and is
responsible only for verifying in-aggregate linkage and persisting it.
"""

from uuid import UUID

from app.audit.service import record_event
from app.clock import Clock
from app.repositories.interfaces import AuditRepository
from app.repositories.retrieval_interfaces import (
    EvidenceChunkRepository,
    EvidenceCorpusManifestRepository,
    EvidenceDocumentRepository,
)
from app.schemas.enums import AuditAction
from app.schemas.evidence_corpus import EvidenceCorpusManifest, EvidenceDocument
from app.services.commands import RegisterEvidenceCorpusCommand


def _verify_in_aggregate_linkage(command: RegisterEvidenceCorpusCommand) -> None:
    """Verifies the already-generated bundle is internally consistent before
    any repository call is made -- a caller-contract violation (not a
    repository-layer concern), so it is rejected here with a plain
    ``ValueError`` rather than a new typed error.

    There is no live cross-reference to a separately-persisted scenario/
    dataset-manifest table here: Task 5A-2A's approved dependency list is
    exactly the three evidence-corpus repositories plus audit/clock, nothing
    else (see ADR-0013 plan section R). This check is purely in-aggregate,
    over the command's own ``manifest``/``documents``/``chunks``.
    """
    manifest = command.manifest
    scenario_ids = set(manifest.scenario_ids)

    for document in command.documents:
        if document.dataset_snapshot_id != manifest.dataset_snapshot_id:
            raise ValueError(
                f"EvidenceDocument {document.evidence_document_id} dataset_snapshot_id "
                f"{document.dataset_snapshot_id} does not match manifest "
                f"{manifest.manifest_id}'s dataset_snapshot_id {manifest.dataset_snapshot_id}."
            )
        if document.scenario_id not in scenario_ids:
            raise ValueError(
                f"EvidenceDocument {document.evidence_document_id} scenario_id "
                f"{document.scenario_id} is not a member of manifest "
                f"{manifest.manifest_id}'s scenario_ids."
            )
        if document.evidence_corpus_id != manifest.manifest_id:
            raise ValueError(
                f"EvidenceDocument {document.evidence_document_id} evidence_corpus_id "
                f"{document.evidence_corpus_id} does not match manifest_id "
                f"{manifest.manifest_id}."
            )

    documents_by_id = {document.evidence_document_id: document for document in command.documents}
    for chunk in command.chunks:
        owning_document = documents_by_id.get(chunk.evidence_document_id)
        if owning_document is None:
            raise ValueError(
                f"EvidenceChunk {chunk.evidence_chunk_id} evidence_document_id "
                f"{chunk.evidence_document_id} does not refer to any document in this batch."
            )
        if chunk.evidence_corpus_id != owning_document.evidence_corpus_id:
            raise ValueError(
                f"EvidenceChunk {chunk.evidence_chunk_id} evidence_corpus_id "
                f"{chunk.evidence_corpus_id} does not match its owning document "
                f"{owning_document.evidence_document_id}'s evidence_corpus_id "
                f"{owning_document.evidence_corpus_id}."
            )
        if chunk.dataset_snapshot_id != owning_document.dataset_snapshot_id:
            raise ValueError(
                f"EvidenceChunk {chunk.evidence_chunk_id} dataset_snapshot_id "
                f"{chunk.dataset_snapshot_id} does not match its owning document "
                f"{owning_document.evidence_document_id}'s dataset_snapshot_id "
                f"{owning_document.dataset_snapshot_id}."
            )
        if chunk.scenario_id != owning_document.scenario_id:
            raise ValueError(
                f"EvidenceChunk {chunk.evidence_chunk_id} scenario_id {chunk.scenario_id} "
                f"does not match its owning document {owning_document.evidence_document_id}'s "
                f"scenario_id {owning_document.scenario_id}."
            )


class RegisterEvidenceCorpus:
    """Persists an already-generated ``EvidenceCorpusManifest`` +
    ``EvidenceDocument``\\ s + ``EvidenceChunk``\\ s, then appends exactly one
    audit event.

    **Atomicity boundary, stated explicitly (mirrors ``RunBenchmark``,
    ADR-0011/ADR-0013):** the manifest, documents, and chunks are written
    sequentially here so that whatever transaction the caller's
    ``RetrievalPostgresUnitOfWork`` opened commits or rolls back all three
    together -- a failure partway through (including a
    ``ChecksumIntegrityError`` raised by the document/chunk repository)
    never leaves some of the three tables written and others not. The
    audit-event append, however, goes through the SEPARATE, pre-existing
    ``AuditRepository`` (a different repository bundle/unit-of-work entirely
    -- see ADR-0011's sibling-bundle decision, reused verbatim here), so it
    is NOT part of that same atomic transaction: it is called strictly after
    all three writes succeed, so a failed transaction can never produce a
    misleading successful audit record, and a rollback leaves neither corpus
    rows nor an audit event behind. This is an accepted, deliberate
    consequence of keeping the existing repository contracts' blast radius
    at zero, not a defect to silently work around here.
    """

    def __init__(
        self,
        evidence_corpus_manifests: EvidenceCorpusManifestRepository,
        evidence_documents: EvidenceDocumentRepository,
        evidence_chunks: EvidenceChunkRepository,
        audit: AuditRepository,
        clock: Clock,
    ) -> None:
        self._evidence_corpus_manifests = evidence_corpus_manifests
        self._evidence_documents = evidence_documents
        self._evidence_chunks = evidence_chunks
        self._audit = audit
        self._clock = clock

    async def execute(self, command: RegisterEvidenceCorpusCommand) -> EvidenceCorpusManifest:
        _verify_in_aggregate_linkage(command)

        manifest = command.manifest

        # Sequential, not gathered -- see class docstring on the atomicity
        # boundary.
        await self._evidence_corpus_manifests.add(manifest)
        await self._evidence_documents.add_many(command.documents)
        await self._evidence_chunks.add_many(command.chunks)

        audit_event = record_event(
            action=AuditAction.EVIDENCE_CORPUS_REGISTERED,
            subject_type="EvidenceCorpusManifest",
            subject_id=manifest.manifest_id,
            actor=manifest.generator_id,
            actor_type="evidence_corpus_registrar",
            occurred_at=self._clock.now(),
            new_state="registered",
            reason=(
                f"Evidence corpus for dataset snapshot {manifest.dataset_snapshot_id} using "
                f"generator {manifest.generator_id} v{manifest.generator_version} registered "
                f"with {manifest.document_count} documents and {manifest.chunk_count} chunks."
            ),
            ruleset_version=manifest.generator_version,
            details={
                "dataset_snapshot_id": str(manifest.dataset_snapshot_id),
                "document_count": str(manifest.document_count),
                "chunk_count": str(manifest.chunk_count),
            },
        )
        await self._audit.append(audit_event)

        return manifest


class ListEvidenceDocuments:
    """Lists every ``EvidenceDocument`` belonging to one evidence corpus
    (``EvidenceCorpusManifest.manifest_id``), in that repository's documented
    total order (Task 5A-5, ADR-0013). Read-only -- appends no audit event."""

    def __init__(self, evidence_documents: EvidenceDocumentRepository) -> None:
        self._evidence_documents = evidence_documents

    async def execute(self, evidence_corpus_id: UUID) -> list[EvidenceDocument]:
        return await self._evidence_documents.list_for_corpus(evidence_corpus_id)
