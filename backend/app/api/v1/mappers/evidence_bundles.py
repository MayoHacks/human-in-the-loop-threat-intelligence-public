"""Mapper from a stored ``EvidenceBundle`` to its response DTO (ADR-0013,
Task 5A-5)."""

from app.api.v1.schemas.evidence_bundles import (
    EvidenceBundleResponse,
    RankedEvidenceItemResponse,
)
from app.schemas.retrieval import EvidenceBundle, RankedEvidenceItem


def ranked_evidence_item_to_response(item: RankedEvidenceItem) -> RankedEvidenceItemResponse:
    return RankedEvidenceItemResponse(
        evidence_chunk_id=item.evidence_chunk_id,
        evidence_document_id=item.evidence_document_id,
        rank=item.rank,
        score=item.score,
        classification=item.classification.value,
    )


def evidence_bundle_to_response(bundle: EvidenceBundle) -> EvidenceBundleResponse:
    return EvidenceBundleResponse(
        bundle_id=bundle.bundle_id,
        schema_version=bundle.schema_version,
        dataset_snapshot_id=bundle.dataset_snapshot_id,
        scenario_id=bundle.scenario_id,
        retrieval_configuration_id=bundle.retrieval_configuration_id,
        retrieval_run_id=bundle.retrieval_run_id,
        items=[ranked_evidence_item_to_response(item) for item in bundle.items],
        warnings=[warning.value for warning in bundle.warnings],
        missing_evidence_indicators=bundle.missing_evidence_indicators,
        checksum=bundle.checksum,
        is_synthetic=bundle.is_synthetic,
        created_at=bundle.created_at,
        disclosure=bundle.disclosure,
        provenance=bundle.provenance.model_dump(mode="json"),
    )
