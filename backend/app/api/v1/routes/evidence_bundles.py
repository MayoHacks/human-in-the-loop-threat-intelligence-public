"""Phase 5A evidence-bundle read routes (ADR-0013, Task 5A-5).

Read-only: no route in this module creates, updates, or deletes an
``EvidenceBundle`` -- bundles are produced out-of-band (CLI/script) by
``CreateEvidenceBundleForScenario``, never via HTTP (decision W.5 -- there is
no bounded POST retrieval endpoint anywhere in this API). No free-text query
parameter exists anywhere in this module.
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import GetEvidenceBundleServiceDep
from app.api.v1.mappers.evidence_bundles import evidence_bundle_to_response
from app.api.v1.schemas.evidence_bundles import EvidenceBundleResponse

router = APIRouter(tags=["evidence-bundles"])


@router.get(
    "/evidence-bundles/{bundle_id}",
    response_model=EvidenceBundleResponse,
    status_code=status.HTTP_200_OK,
)
async def get_evidence_bundle(
    bundle_id: UUID, service: GetEvidenceBundleServiceDep
) -> EvidenceBundleResponse:
    bundle = await service.execute(bundle_id)
    return evidence_bundle_to_response(bundle)
