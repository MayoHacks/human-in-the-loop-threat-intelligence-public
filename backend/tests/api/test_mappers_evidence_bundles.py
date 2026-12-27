"""Field-completeness and evaluation-truth-isolation (layer 5/5) test for
the Phase 5A evidence-bundle mapper (ADR-0013, Task 5A-5)."""

from app.adapters.postgres.retrieval_mappers import recompute_bundle_checksum
from app.api.v1.mappers.evidence_bundles import (
    evidence_bundle_to_response,
    ranked_evidence_item_to_response,
)
from app.api.v1.schemas.evidence_bundles import EvidenceBundleResponse, RankedEvidenceItemResponse
from app.schemas.metadata_visibility import assert_no_evaluation_only_fields
from tests.unit.schemas.factories import (
    make_evidence_bundle,
    make_ranked_evidence_item,
    make_retrieval_run,
)


def test_ranked_evidence_item_to_response_field_completeness_and_values() -> None:
    item = make_ranked_evidence_item()

    response = ranked_evidence_item_to_response(item)

    assert set(type(response).model_fields) == {
        "evidence_chunk_id",
        "evidence_document_id",
        "rank",
        "score",
        "classification",
    }
    assert response.evidence_chunk_id == item.evidence_chunk_id
    assert response.evidence_document_id == item.evidence_document_id
    assert response.rank == item.rank
    assert response.score == item.score
    assert response.classification == item.classification.value


def test_evidence_bundle_to_response_field_completeness_and_values() -> None:
    item = make_ranked_evidence_item(rank=0)
    run = make_retrieval_run()
    bundle = make_evidence_bundle(items=[item], retrieval_run_id=run.retrieval_run_id)
    checksum = recompute_bundle_checksum(run, [item], bundle)
    bundle = bundle.model_copy(update={"checksum": checksum})

    response = evidence_bundle_to_response(bundle)

    assert set(type(response).model_fields) == {
        "bundle_id",
        "schema_version",
        "dataset_snapshot_id",
        "scenario_id",
        "retrieval_configuration_id",
        "retrieval_run_id",
        "items",
        "warnings",
        "missing_evidence_indicators",
        "checksum",
        "is_synthetic",
        "created_at",
        "disclosure",
        "provenance",
    }
    assert response.bundle_id == bundle.bundle_id
    assert response.checksum == bundle.checksum
    assert response.disclosure == bundle.disclosure
    assert len(response.items) == 1
    assert response.items[0].evidence_chunk_id == item.evidence_chunk_id


def test_evidence_bundle_response_never_leaks_an_evaluation_only_field() -> None:
    assert_no_evaluation_only_fields(set(EvidenceBundleResponse.model_fields))
    assert_no_evaluation_only_fields(set(RankedEvidenceItemResponse.model_fields))
