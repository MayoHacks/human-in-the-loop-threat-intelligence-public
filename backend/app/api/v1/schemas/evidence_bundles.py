"""Phase 5A evidence-bundle API v1 DTOs (ADR-0013, Task 5A-5).

Read-only: no request DTO -- bundles are produced out-of-band via
``run_retrieval.py``/``CreateEvidenceBundleForScenario``, never via HTTP
(decision W.5). ``disclosure`` is mandatory and non-empty, mirroring
``EVIDENCE_BUNDLE_DISCLOSURE_TEXT``'s already-established requirement.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class RankedEvidenceItemResponse(BaseModel):
    """Response-side mirror of one ``RankedEvidenceItem``."""

    model_config = ConfigDict(frozen=True)

    evidence_chunk_id: UUID
    evidence_document_id: UUID
    rank: int
    score: float
    classification: str


class EvidenceBundleResponse(BaseModel):
    """Response-side mirror of a stored ``EvidenceBundle``. Never carries a
    ``RetrievalGroundTruthLabel`` field (layer 5/5 of the evaluation-truth
    isolation guarantee, plan section K)."""

    model_config = ConfigDict(frozen=True)

    bundle_id: UUID
    schema_version: str
    dataset_snapshot_id: UUID
    scenario_id: UUID
    retrieval_configuration_id: UUID
    retrieval_run_id: UUID
    items: list[RankedEvidenceItemResponse]
    warnings: list[str]
    missing_evidence_indicators: bool
    checksum: str
    is_synthetic: bool
    created_at: datetime
    disclosure: str = Field(min_length=1)
    provenance: dict[str, object]
