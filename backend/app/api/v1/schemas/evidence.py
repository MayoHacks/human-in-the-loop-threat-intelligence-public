"""Phase 5A evidence-document API v1 DTOs (ADR-0013, Task 5A-5).

Read-only: there is no request DTO here -- evidence documents are produced
out-of-band (CLI/script), never via HTTP (decision W.5). ``provenance`` is
exposed as a plain JSON-safe ``dict`` (via ``model_dump(mode="json")``)
rather than redeclaring ``Provenance``'s full field set, mirroring
``app.api.v1.mappers.evaluation``'s already-established, documented
exception for nested Pydantic submodels.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class EvidenceDocumentResponse(BaseModel):
    """Response-side mirror of a stored ``EvidenceDocument``. Never carries
    a ``RetrievalGroundTruthLabel`` field (layer 5/5 of the evaluation-truth
    isolation guarantee, plan section K)."""

    model_config = ConfigDict(frozen=True)

    evidence_document_id: UUID
    evidence_corpus_id: UUID
    dataset_snapshot_id: UUID
    scenario_id: UUID
    document_type: str
    source_category: str
    document_timestamp: datetime
    content: str
    evidentiary_stance: str
    reliability: str | None
    schema_version: str
    is_synthetic: bool
    provenance: dict[str, object]
