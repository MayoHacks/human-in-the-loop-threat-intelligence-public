"""Phase 4A evaluation read routes (ADR-0011).

Read-only: no route in this module (or anywhere in Phase 4A) creates,
updates, or deletes a dataset manifest or benchmark run -- both are
produced out-of-band (CLI/script) by ``BuildDatasetSnapshot``/
``RunBenchmark`` in ``app.services.evaluation``, never via HTTP. This
module carries no POST, PUT, or DELETE route, and no endpoint here ever
accepts a request body of any kind.
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import (
    GetBenchmarkRunServiceDep,
    GetDatasetManifestServiceDep,
    ListBenchmarkRunsServiceDep,
)
from app.api.v1.mappers.evaluation import (
    benchmark_run_record_to_summary_response,
    benchmark_run_to_detail_response,
    dataset_manifest_to_response,
)
from app.api.v1.schemas.evaluation import (
    BenchmarkRunDetailResponse,
    BenchmarkRunSummaryResponse,
    DatasetManifestResponse,
)

router = APIRouter(tags=["evaluation"])


@router.get(
    "/evaluation/dataset-manifests/{dataset_id}",
    response_model=DatasetManifestResponse,
    status_code=status.HTTP_200_OK,
)
async def get_dataset_manifest(
    dataset_id: UUID, service: GetDatasetManifestServiceDep
) -> DatasetManifestResponse:
    manifest = await service.execute(dataset_id)
    return dataset_manifest_to_response(manifest)


@router.get(
    "/evaluation/benchmark-runs/{benchmark_run_id}",
    response_model=BenchmarkRunDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def get_benchmark_run(
    benchmark_run_id: UUID, service: GetBenchmarkRunServiceDep
) -> BenchmarkRunDetailResponse:
    run, metrics = await service.execute(benchmark_run_id)
    return benchmark_run_to_detail_response(run, metrics)


@router.get(
    "/evaluation/benchmark-runs",
    response_model=list[BenchmarkRunSummaryResponse],
    status_code=status.HTTP_200_OK,
)
async def list_benchmark_runs(
    service: ListBenchmarkRunsServiceDep,
) -> list[BenchmarkRunSummaryResponse]:
    runs = await service.execute()
    return [benchmark_run_record_to_summary_response(run) for run in runs]
