"""Mapper from a stored ``RetrievalEvaluationResult`` to its response DTO
(ADR-0013, Task 5A-5)."""

from app.api.v1.schemas.retrieval_evaluation import RetrievalEvaluationResultResponse
from app.schemas.retrieval_evaluation import RetrievalEvaluationResult


def retrieval_evaluation_result_to_response(
    result: RetrievalEvaluationResult,
) -> RetrievalEvaluationResultResponse:
    return RetrievalEvaluationResultResponse(
        result_id=result.result_id,
        run_id=result.run_id,
        scenario_id=result.scenario_id,
        metric_name=result.metric_name,
        metric_value=result.metric_value,
        undefined_reason=result.undefined_reason,
        is_synthetic=result.is_synthetic,
        created_at=result.created_at,
        disclosure=result.disclosure,
        provenance=result.provenance.model_dump(mode="json"),
    )
