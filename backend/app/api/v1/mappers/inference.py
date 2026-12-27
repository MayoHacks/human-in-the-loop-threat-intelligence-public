"""Mapper from ``TrustedInferenceResult`` to its response DTO (ADR-0012
Section T; Task #7)."""

from app.api.v1.schemas.inference import TrustedInferenceResponse
from app.services.inference import TrustedInferenceResult


def trusted_inference_result_to_response(
    result: TrustedInferenceResult,
) -> TrustedInferenceResponse:
    return TrustedInferenceResponse(
        model_id=result.model_id,
        training_run_id=result.training_run_id,
        model_version=result.model_version,
        decision_policy_version=result.decision_policy_version,
        feature_set_version=result.feature_set_version,
        label_definition_version=result.label_definition_version,
        dataset_snapshot_id=result.dataset_snapshot_id,
        scenario_id=result.scenario_id,
        predicted_outcome=result.predicted_outcome.value,
        probability=result.probability,
        abstained=result.abstained,
        abstention_rationale=result.abstention_rationale,
        computed_at=result.computed_at,
        disclosure=result.disclosure,
    )
