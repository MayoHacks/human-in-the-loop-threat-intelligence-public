"""Field-completeness and evaluation-truth-isolation (layer 5/5) test for
the Phase 5A retrieval-evaluation-result mapper (ADR-0013, Task 5A-5).

Layer 5/5 is the sharpest test here: a ``RetrievalEvaluationResult`` is
itself the DERIVED metric, not the ground truth -- this test confirms the
response DTO never accidentally grows a ``relevance_label``/``rationale``/
``label_id`` field (the fields ``RetrievalGroundTruthLabel`` itself carries).
"""

from app.api.v1.mappers.retrieval_evaluation import retrieval_evaluation_result_to_response
from app.api.v1.schemas.retrieval_evaluation import RetrievalEvaluationResultResponse
from app.schemas.metadata_visibility import assert_no_evaluation_only_fields
from tests.unit.schemas.factories import make_retrieval_evaluation_result


def test_retrieval_evaluation_result_to_response_field_completeness_and_values() -> None:
    result = make_retrieval_evaluation_result()

    response = retrieval_evaluation_result_to_response(result)

    assert set(type(response).model_fields) == {
        "result_id",
        "run_id",
        "scenario_id",
        "metric_name",
        "metric_value",
        "undefined_reason",
        "is_synthetic",
        "created_at",
        "disclosure",
        "provenance",
    }
    assert response.result_id == result.result_id
    assert response.run_id == result.run_id
    assert response.scenario_id == result.scenario_id
    assert response.metric_name == result.metric_name
    assert response.metric_value == result.metric_value
    assert response.undefined_reason == result.undefined_reason
    assert response.is_synthetic == result.is_synthetic
    assert response.disclosure == result.disclosure


def test_retrieval_evaluation_result_response_never_leaks_an_evaluation_only_field() -> None:
    assert_no_evaluation_only_fields(set(RetrievalEvaluationResultResponse.model_fields))
