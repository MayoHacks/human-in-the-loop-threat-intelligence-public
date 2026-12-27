"""Mappers from stored Phase 4B ``TrainingRunRecord``s to their response
DTOs (ADR-0012; Task #6).

Mirrors ``app.api.v1.mappers.evaluation``'s conventions exactly.
"""

from app.api.v1.schemas.training_runs import (
    TrainingRunDetailResponse,
    TrainingRunSummaryResponse,
)
from app.repositories.training_records import TrainingRunRecord


def training_run_record_to_summary_response(
    record: TrainingRunRecord,
) -> TrainingRunSummaryResponse:
    return TrainingRunSummaryResponse(
        training_run_id=record.training_run_id,
        dataset_manifest_id=record.dataset_manifest_id,
        feature_set_version=record.feature_set_version,
        label_definition_version=record.label_definition_version,
        algorithm_id=record.algorithm_id,
        algorithm_version=record.algorithm_version,
        training_config_version=record.training_config_version,
        created_at=record.created_at,
        disclosure=record.disclosure,
    )


def training_run_record_to_detail_response(
    record: TrainingRunRecord,
) -> TrainingRunDetailResponse:
    return TrainingRunDetailResponse(
        training_run_id=record.training_run_id,
        dataset_manifest_id=record.dataset_manifest_id,
        feature_set_version=record.feature_set_version,
        label_definition_version=record.label_definition_version,
        algorithm_id=record.algorithm_id,
        algorithm_version=record.algorithm_version,
        training_config_version=record.training_config_version,
        training_config=dict(record.training_config),
        seed=record.seed,
        validation_subsplit_counts=dict(record.validation_subsplit_counts),
        preprocessing_spec=dict(record.preprocessing_spec),
        selected_hyperparameters=dict(record.selected_hyperparameters),
        coef=list(record.coef),
        intercept=record.intercept,
        warnings=[warning.model_dump(mode="json") for warning in record.warnings],
        environment=dict(record.environment),
        created_at=record.created_at,
        disclosure=record.disclosure,
    )
