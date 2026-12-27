"""Mapper from a stored ``EvidenceDocument`` to its response DTO (ADR-0013,
Task 5A-5)."""

from app.api.v1.schemas.evidence import EvidenceDocumentResponse
from app.schemas.evidence_corpus import EvidenceDocument


def evidence_document_to_response(document: EvidenceDocument) -> EvidenceDocumentResponse:
    return EvidenceDocumentResponse(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=document.evidence_corpus_id,
        dataset_snapshot_id=document.dataset_snapshot_id,
        scenario_id=document.scenario_id,
        document_type=document.document_type.value,
        source_category=document.source_category.value,
        document_timestamp=document.document_timestamp,
        content=document.content,
        evidentiary_stance=document.evidentiary_stance.value,
        reliability=document.reliability.value if document.reliability is not None else None,
        schema_version=document.schema_version,
        is_synthetic=document.is_synthetic,
        provenance=document.provenance.model_dump(mode="json"),
    )
