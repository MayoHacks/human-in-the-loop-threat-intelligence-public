"""Phase 5A evidence-document read routes (ADR-0013, Task 5A-5).

Read-only: no route in this module creates, updates, or deletes an
``EvidenceDocument`` -- corpora are generated out-of-band (CLI/script) by
``RegisterEvidenceCorpus``, never via HTTP (decision W.5). No free-text
query parameter exists anywhere in this module.
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import ListEvidenceDocumentsServiceDep
from app.api.v1.mappers.evidence import evidence_document_to_response
from app.api.v1.schemas.evidence import EvidenceDocumentResponse

router = APIRouter(tags=["evidence"])


@router.get(
    "/evidence/corpora/{evidence_corpus_id}/documents",
    response_model=list[EvidenceDocumentResponse],
    status_code=status.HTTP_200_OK,
)
async def list_evidence_documents(
    evidence_corpus_id: UUID, service: ListEvidenceDocumentsServiceDep
) -> list[EvidenceDocumentResponse]:
    documents = await service.execute(evidence_corpus_id)
    # Deterministic order per plan section N's pagination/ordering decision:
    # evidence documents ordered by evidence_document_id -- resorted here,
    # explicitly, regardless of the repository's own (document_timestamp,
    # evidence_document_id) natural order, so this is a stored/query-level
    # ordering guarantee at the API boundary, not incidental.
    ordered = sorted(documents, key=lambda document: str(document.evidence_document_id))
    return [evidence_document_to_response(document) for document in ordered]
