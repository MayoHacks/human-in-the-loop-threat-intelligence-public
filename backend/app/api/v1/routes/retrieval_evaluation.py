"""Phase 5A retrieval-evaluation-result read routes (ADR-0013, Task 5A-5).

Read-only: no route in this module creates, updates, or deletes a
``RetrievalEvaluationResult`` -- results are produced out-of-band (CLI/
script) by ``RunRetrievalBenchmark``, never via HTTP (decision W.5 -- there
is no bounded POST retrieval/benchmark-trigger endpoint anywhere in this
API). No free-text query parameter exists anywhere in this module.
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import GetRetrievalEvaluationResultServiceDep
from app.api.v1.mappers.retrieval_evaluation import retrieval_evaluation_result_to_response
from app.api.v1.schemas.retrieval_evaluation import RetrievalEvaluationResultResponse

router = APIRouter(tags=["retrieval-evaluation"])


@router.get(
    "/retrieval-evaluation/runs/{run_id}/results",
    response_model=list[RetrievalEvaluationResultResponse],
    status_code=status.HTTP_200_OK,
)
async def list_retrieval_evaluation_results(
    run_id: UUID, service: GetRetrievalEvaluationResultServiceDep
) -> list[RetrievalEvaluationResultResponse]:
    results = await service.execute(run_id)
    # Deterministic order per plan section N's pagination/ordering decision:
    # already the repository's own documented (scenario_id, metric_name)
    # order -- resorted here too, explicitly, so the guarantee holds
    # regardless of which repository adapter is wired in.
    ordered = sorted(results, key=lambda result: (str(result.scenario_id), result.metric_name))
    return [retrieval_evaluation_result_to_response(result) for result in ordered]
