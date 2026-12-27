"""Phase 4B training-run read routes (ADR-0012; Task #6).

Read-only: no route in this module (or anywhere in Phase 4B) starts,
mutates, or deletes a training run -- training is triggered out-of-band via
``backend/scripts/train_model.py`` (CLI only, per ADR-0012 Section T),
never via HTTP. This module carries no POST, PUT, or DELETE route, and no
endpoint here ever accepts a request body of any kind.
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import GetTrainingRunServiceDep, ListTrainingRunsServiceDep
from app.api.v1.mappers.training_runs import (
    training_run_record_to_detail_response,
    training_run_record_to_summary_response,
)
from app.api.v1.schemas.training_runs import TrainingRunDetailResponse, TrainingRunSummaryResponse

router = APIRouter(tags=["training-runs"])


@router.get(
    "/training-runs",
    response_model=list[TrainingRunSummaryResponse],
    status_code=status.HTTP_200_OK,
)
async def list_training_runs(
    service: ListTrainingRunsServiceDep,
) -> list[TrainingRunSummaryResponse]:
    runs = await service.execute()
    return [training_run_record_to_summary_response(run) for run in runs]


@router.get(
    "/training-runs/{training_run_id}",
    response_model=TrainingRunDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def get_training_run(
    training_run_id: UUID, service: GetTrainingRunServiceDep
) -> TrainingRunDetailResponse:
    run = await service.execute(training_run_id)
    return training_run_record_to_detail_response(run)
