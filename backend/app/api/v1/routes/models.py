"""Phase 4B model-governance routes (ADR-0012; Task #6/#7).

Every route here except one is read-only: no route evaluates, promotes,
approves, rejects, or retires a model, and none ever will while this
interface has no authentication (ADR-0009's documented residual risk,
unchanged by ADR-0012). Every state-changing model-governance operation --
evaluate/mark-candidate/approve/reject/retire -- is CLI/internal-service-only
(``backend/scripts/``), never exposed over HTTP.

The one exception is the single, bounded, previously-deferred
``POST /api/v1/models/{model_id}/inference`` endpoint (ADR-0012 Section T;
Task #7), now unblocked by the durable ``FilesystemArtifactStore`` and
``TrustedArtifactLoader``. It performs no lifecycle transition, no
assessment mutation, and no external action -- it is a pure, bounded,
read-and-score operation. It never accepts a raw feature dictionary, an
artifact path, or an algorithm choice; only a registered
``dataset_snapshot_id``/``scenario_id`` pair (see
``app.api.v1.schemas.inference``'s module docstring for why this
identifier shape was chosen over a raw ingested event id).
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import (
    GetModelManifestServiceDep,
    ListModelManifestsServiceDep,
    RunTrustedModelInferenceServiceDep,
)
from app.api.v1.mappers.inference import trusted_inference_result_to_response
from app.api.v1.mappers.models import (
    lifecycle_projection_and_history_to_response,
    model_manifest_record_to_card_response,
    model_manifest_record_to_detail_response,
    model_manifest_record_to_summary_response,
)
from app.api.v1.schemas.inference import TrustedInferenceRequest, TrustedInferenceResponse
from app.api.v1.schemas.models import (
    ModelCardResponse,
    ModelLifecycleHistoryResponse,
    ModelManifestDetailResponse,
    ModelManifestSummaryResponse,
)
from app.services.training_commands import RunTrustedModelInferenceCommand

router = APIRouter(tags=["models"])


@router.get(
    "/models",
    response_model=list[ModelManifestSummaryResponse],
    status_code=status.HTTP_200_OK,
)
async def list_models(
    service: ListModelManifestsServiceDep,
) -> list[ModelManifestSummaryResponse]:
    manifests = await service.execute()
    return [model_manifest_record_to_summary_response(manifest) for manifest in manifests]


@router.get(
    "/models/{model_id}",
    response_model=ModelManifestDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def get_model(
    model_id: UUID, service: GetModelManifestServiceDep
) -> ModelManifestDetailResponse:
    manifest, projection, _history = await service.execute(model_id)
    return model_manifest_record_to_detail_response(manifest, projection)


@router.get(
    "/models/{model_id}/card",
    response_model=ModelCardResponse,
    status_code=status.HTTP_200_OK,
)
async def get_model_card(model_id: UUID, service: GetModelManifestServiceDep) -> ModelCardResponse:
    manifest, _projection, _history = await service.execute(model_id)
    return model_manifest_record_to_card_response(manifest)


@router.get(
    "/models/{model_id}/lifecycle",
    response_model=ModelLifecycleHistoryResponse,
    status_code=status.HTTP_200_OK,
)
async def get_model_lifecycle(
    model_id: UUID, service: GetModelManifestServiceDep
) -> ModelLifecycleHistoryResponse:
    _manifest, projection, history = await service.execute(model_id)
    return lifecycle_projection_and_history_to_response(projection, history)


@router.post(
    "/models/{model_id}/inference",
    response_model=TrustedInferenceResponse,
    status_code=status.HTTP_200_OK,
)
async def run_trusted_model_inference(
    model_id: UUID,
    request: TrustedInferenceRequest,
    service: RunTrustedModelInferenceServiceDep,
) -> TrustedInferenceResponse:
    result = await service.execute(
        RunTrustedModelInferenceCommand(
            model_id=model_id,
            dataset_snapshot_id=request.dataset_snapshot_id,
            scenario_id=request.scenario_id,
        )
    )
    return trusted_inference_result_to_response(result)
