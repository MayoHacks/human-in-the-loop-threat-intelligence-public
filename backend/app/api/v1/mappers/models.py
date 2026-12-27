"""Mappers from stored Phase 4B model-governance records to their response
DTOs (ADR-0012; Task #6).

Mirrors ``app.api.v1.mappers.evaluation``'s conventions exactly.
"""

from app.api.v1.schemas.models import (
    ModelCardResponse,
    ModelLifecycleEventResponse,
    ModelLifecycleHistoryResponse,
    ModelManifestDetailResponse,
    ModelManifestSummaryResponse,
)
from app.repositories.training_records import (
    ModelLifecycleEventRecord,
    ModelLifecycleProjection,
    ModelManifestRecord,
)


def model_manifest_record_to_summary_response(
    record: ModelManifestRecord,
) -> ModelManifestSummaryResponse:
    return ModelManifestSummaryResponse(
        model_id=record.model_id,
        training_run_id=record.training_run_id,
        dataset_manifest_id=record.dataset_manifest_id,
        feature_set_version=record.feature_set_version,
        label_definition_version=record.label_definition_version,
        algorithm_id=record.algorithm_id,
        algorithm_version=record.algorithm_version,
        decision_policy_version=record.decision_policy_version,
        calibration_method=record.calibration_method,
        threshold=record.threshold,
        created_at=record.created_at,
        created_by=record.created_by,
        disclosure=record.disclosure,
    )


def model_manifest_record_to_detail_response(
    record: ModelManifestRecord, projection: ModelLifecycleProjection
) -> ModelManifestDetailResponse:
    return ModelManifestDetailResponse(
        model_id=record.model_id,
        training_run_id=record.training_run_id,
        dataset_manifest_id=record.dataset_manifest_id,
        dataset_checksum=record.dataset_checksum,
        feature_set_version=record.feature_set_version,
        label_definition_version=record.label_definition_version,
        algorithm_id=record.algorithm_id,
        algorithm_version=record.algorithm_version,
        decision_policy_version=record.decision_policy_version,
        hyperparameters=dict(record.hyperparameters),
        calibration_method=record.calibration_method,
        threshold=record.threshold,
        threshold_objective=record.threshold_objective,
        threshold_candidate_sweep=list(record.threshold_candidate_sweep),
        abstention_config=dict(record.abstention_config),
        artifact_id=record.artifact_id,
        artifact_format=record.artifact_format,
        artifact_checksum=record.artifact_checksum,
        evaluation_linkage=record.evaluation_linkage,
        created_at=record.created_at,
        created_by=record.created_by,
        disclosure=record.disclosure,
        current_status=projection.current_status.value,
        state_version=projection.state_version,
        updated_at=projection.updated_at,
    )


def model_manifest_record_to_card_response(record: ModelManifestRecord) -> ModelCardResponse:
    return ModelCardResponse(
        model_id=record.model_id,
        algorithm_id=record.algorithm_id,
        algorithm_version=record.algorithm_version,
        decision_policy_version=record.decision_policy_version,
        feature_set_version=record.feature_set_version,
        label_definition_version=record.label_definition_version,
        calibration_method=record.calibration_method,
        threshold=record.threshold,
        intended_use=record.model_card.intended_use,
        limitations=record.model_card.limitations,
        synthetic_only_statement=record.model_card.synthetic_only_statement,
        no_real_world_validity_statement=record.model_card.no_real_world_validity_statement,
        disclosure=record.disclosure,
    )


def model_lifecycle_event_record_to_response(
    record: ModelLifecycleEventRecord,
) -> ModelLifecycleEventResponse:
    return ModelLifecycleEventResponse(
        event_id=record.event_id,
        model_id=record.model_id,
        previous_state=record.previous_state.value if record.previous_state is not None else None,
        new_state=record.new_state.value,
        occurred_at=record.occurred_at,
        actor=record.actor,
        actor_type=record.actor_type,
        rationale=record.rationale,
        state_version=record.state_version,
        lifecycle_schema_version=record.lifecycle_schema_version,
    )


def lifecycle_projection_and_history_to_response(
    projection: ModelLifecycleProjection, history: list[ModelLifecycleEventRecord]
) -> ModelLifecycleHistoryResponse:
    return ModelLifecycleHistoryResponse(
        model_id=projection.model_id,
        current_status=projection.current_status.value,
        state_version=projection.state_version,
        updated_at=projection.updated_at,
        events=[model_lifecycle_event_record_to_response(event) for event in history],
    )
