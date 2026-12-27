"""Field-completeness and evaluation-truth-isolation (layer 5/5) test for
the Phase 5A evidence-document mapper (ADR-0013, Task 5A-5). Mirrors
``test_mappers_evaluation.py``'s exact style."""

from app.api.v1.mappers.evidence import evidence_document_to_response
from app.api.v1.schemas.evidence import EvidenceDocumentResponse
from app.schemas.metadata_visibility import assert_no_evaluation_only_fields
from tests.unit.schemas.factories import make_evidence_document


def test_evidence_document_to_response_field_completeness_and_values() -> None:
    document = make_evidence_document()

    response = evidence_document_to_response(document)

    assert set(type(response).model_fields) == {
        "evidence_document_id",
        "evidence_corpus_id",
        "dataset_snapshot_id",
        "scenario_id",
        "document_type",
        "source_category",
        "document_timestamp",
        "content",
        "evidentiary_stance",
        "reliability",
        "schema_version",
        "is_synthetic",
        "provenance",
    }
    assert response.evidence_document_id == document.evidence_document_id
    assert response.evidence_corpus_id == document.evidence_corpus_id
    assert response.dataset_snapshot_id == document.dataset_snapshot_id
    assert response.scenario_id == document.scenario_id
    assert response.document_type == document.document_type.value
    assert response.source_category == document.source_category.value
    assert response.document_timestamp == document.document_timestamp
    assert response.content == document.content
    assert response.evidentiary_stance == document.evidentiary_stance.value
    assert document.reliability is not None
    assert response.reliability == document.reliability.value
    assert response.schema_version == document.schema_version
    assert response.is_synthetic == document.is_synthetic


def test_evidence_document_response_never_leaks_an_evaluation_only_field() -> None:
    """Layer 5/5 of the evaluation-truth isolation guarantee (plan section
    K)."""
    assert_no_evaluation_only_fields(set(EvidenceDocumentResponse.model_fields))
