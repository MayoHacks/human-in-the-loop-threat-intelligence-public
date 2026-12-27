"""Pure domain-record <-> row conversions for the six Phase 4B training/
model-governance tables (ADR-0012).

Sibling to ``app.adapters.postgres.evaluation_mappers``, same style, same
rules: no I/O here, every function is a plain synchronous transformation.
``*_to_row`` builds the ``dict[str, Any]`` passed to
``sqlalchemy.insert(...).values(...)``; ``row_to_*`` rebuilds the frozen
Pydantic record from a ``sqlalchemy.RowMapping``.

``ModelLifecycleState``-valued fields (``current_status``, ``new_state``,
``previous_state``) are stored as plain ``String`` columns holding the
enum's ``.value`` -- read back via ``ModelLifecycleState(...)`` -- matching
every other ``StrEnum``-valued column in this codebase.
"""

from typing import Any

from sqlalchemy import RowMapping

from app.evaluation.metrics import CalibrationBin
from app.evaluation.warnings import EvaluationWarning
from app.repositories.training_records import (
    CalibrationResultRecord,
    HyperparameterTrialRecord,
    ModelArtifactRecord,
    ModelCard,
    ModelLifecycleEventRecord,
    ModelLifecycleProjection,
    ModelLifecycleState,
    ModelManifestRecord,
    TrainingRunRecord,
)


def training_run_record_to_row(record: TrainingRunRecord) -> dict[str, Any]:
    return {
        "training_run_id": record.training_run_id,
        "dataset_manifest_id": record.dataset_manifest_id,
        "feature_set_version": record.feature_set_version,
        "label_definition_version": record.label_definition_version,
        "algorithm_id": record.algorithm_id,
        "algorithm_version": record.algorithm_version,
        "training_config_version": record.training_config_version,
        "training_config": dict(record.training_config),
        "seed": record.seed,
        "validation_subsplit_counts": dict(record.validation_subsplit_counts),
        "preprocessing_spec": dict(record.preprocessing_spec),
        "selected_hyperparameters": dict(record.selected_hyperparameters),
        "coef": list(record.coef),
        "intercept": record.intercept,
        "warnings": [warning.model_dump(mode="json") for warning in record.warnings],
        "environment": dict(record.environment),
        "disclosure": record.disclosure,
        "created_at": record.created_at,
    }


def row_to_training_run_record(row: RowMapping) -> TrainingRunRecord:
    return TrainingRunRecord(
        training_run_id=row["training_run_id"],
        dataset_manifest_id=row["dataset_manifest_id"],
        feature_set_version=row["feature_set_version"],
        label_definition_version=row["label_definition_version"],
        algorithm_id=row["algorithm_id"],
        algorithm_version=row["algorithm_version"],
        training_config_version=row["training_config_version"],
        training_config=dict(row["training_config"]),
        seed=row["seed"],
        validation_subsplit_counts=dict(row["validation_subsplit_counts"]),
        preprocessing_spec=dict(row["preprocessing_spec"]),
        selected_hyperparameters=dict(row["selected_hyperparameters"]),
        coef=list(row["coef"]),
        intercept=row["intercept"],
        warnings=[EvaluationWarning.model_validate(warning) for warning in row["warnings"]],
        environment=dict(row["environment"]),
        disclosure=row["disclosure"],
        created_at=row["created_at"],
    )


def hyperparameter_trial_record_to_row(record: HyperparameterTrialRecord) -> dict[str, Any]:
    return {
        "trial_id": record.trial_id,
        "training_run_id": record.training_run_id,
        "candidate_index": record.candidate_index,
        "hyperparameters": dict(record.hyperparameters),
        "pr_auc": record.pr_auc,
        "pr_auc_undefined_reason": record.pr_auc_undefined_reason,
        "is_selected": record.is_selected,
        "created_at": record.created_at,
    }


def row_to_hyperparameter_trial_record(row: RowMapping) -> HyperparameterTrialRecord:
    return HyperparameterTrialRecord(
        trial_id=row["trial_id"],
        training_run_id=row["training_run_id"],
        candidate_index=row["candidate_index"],
        hyperparameters=dict(row["hyperparameters"]),
        pr_auc=row["pr_auc"],
        pr_auc_undefined_reason=row["pr_auc_undefined_reason"],
        is_selected=row["is_selected"],
        created_at=row["created_at"],
    )


def calibration_result_record_to_row(record: CalibrationResultRecord) -> dict[str, Any]:
    return {
        "calibration_result_id": record.calibration_result_id,
        "model_id": record.model_id,
        "method": record.method,
        "subsplit": record.subsplit,
        "sample_count": record.sample_count,
        "positive_count": record.positive_count,
        "negative_count": record.negative_count,
        "scenario_count": record.scenario_count,
        "gate_passed": record.gate_passed,
        "brier_before": record.brier_before,
        "brier_after": record.brier_after,
        "ece_before": record.ece_before,
        "ece_after": record.ece_after,
        "calibration_bins_before": [
            calibration_bin.model_dump(mode="json")
            for calibration_bin in record.calibration_bins_before
        ],
        "calibration_bins_after": (
            [
                calibration_bin.model_dump(mode="json")
                for calibration_bin in record.calibration_bins_after
            ]
            if record.calibration_bins_after is not None
            else None
        ),
        "warnings": [warning.model_dump(mode="json") for warning in record.warnings],
        "created_at": record.created_at,
    }


def row_to_calibration_result_record(row: RowMapping) -> CalibrationResultRecord:
    bins_after = row["calibration_bins_after"]
    return CalibrationResultRecord(
        calibration_result_id=row["calibration_result_id"],
        model_id=row["model_id"],
        method=row["method"],
        subsplit=row["subsplit"],
        sample_count=row["sample_count"],
        positive_count=row["positive_count"],
        negative_count=row["negative_count"],
        scenario_count=row["scenario_count"],
        gate_passed=row["gate_passed"],
        brier_before=row["brier_before"],
        brier_after=row["brier_after"],
        ece_before=row["ece_before"],
        ece_after=row["ece_after"],
        calibration_bins_before=[
            CalibrationBin.model_validate(item) for item in row["calibration_bins_before"]
        ],
        calibration_bins_after=(
            [CalibrationBin.model_validate(item) for item in bins_after]
            if bins_after is not None
            else None
        ),
        warnings=[EvaluationWarning.model_validate(warning) for warning in row["warnings"]],
        created_at=row["created_at"],
    )


def model_manifest_record_to_row(record: ModelManifestRecord) -> dict[str, Any]:
    return {
        "model_id": record.model_id,
        "training_run_id": record.training_run_id,
        "dataset_manifest_id": record.dataset_manifest_id,
        "dataset_checksum": record.dataset_checksum,
        "feature_set_version": record.feature_set_version,
        "label_definition_version": record.label_definition_version,
        "algorithm_id": record.algorithm_id,
        "algorithm_version": record.algorithm_version,
        "decision_policy_version": record.decision_policy_version,
        "hyperparameters": dict(record.hyperparameters),
        "calibration_method": record.calibration_method,
        "threshold": record.threshold,
        "threshold_objective": record.threshold_objective,
        "threshold_candidate_sweep": list(record.threshold_candidate_sweep),
        "abstention_config": dict(record.abstention_config),
        "artifact_id": record.artifact_id,
        "artifact_format": record.artifact_format,
        "artifact_checksum": record.artifact_checksum,
        "evaluation_linkage": record.evaluation_linkage,
        "model_card": record.model_card.model_dump(mode="json"),
        "created_at": record.created_at,
        "created_by": record.created_by,
        "disclosure": record.disclosure,
    }


def row_to_model_manifest_record(row: RowMapping) -> ModelManifestRecord:
    return ModelManifestRecord(
        model_id=row["model_id"],
        training_run_id=row["training_run_id"],
        dataset_manifest_id=row["dataset_manifest_id"],
        dataset_checksum=row["dataset_checksum"],
        feature_set_version=row["feature_set_version"],
        label_definition_version=row["label_definition_version"],
        algorithm_id=row["algorithm_id"],
        algorithm_version=row["algorithm_version"],
        decision_policy_version=row["decision_policy_version"],
        hyperparameters=dict(row["hyperparameters"]),
        calibration_method=row["calibration_method"],
        threshold=row["threshold"],
        threshold_objective=row["threshold_objective"],
        threshold_candidate_sweep=list(row["threshold_candidate_sweep"]),
        abstention_config=dict(row["abstention_config"]),
        artifact_id=row["artifact_id"],
        artifact_format=row["artifact_format"],
        artifact_checksum=row["artifact_checksum"],
        evaluation_linkage=row["evaluation_linkage"],
        model_card=ModelCard.model_validate(row["model_card"]),
        created_at=row["created_at"],
        created_by=row["created_by"],
        disclosure=row["disclosure"],
    )


def row_to_model_lifecycle_projection(row: RowMapping) -> ModelLifecycleProjection:
    return ModelLifecycleProjection(
        model_id=row["model_id"],
        current_status=ModelLifecycleState(row["current_status"]),
        state_version=row["state_version"],
        updated_at=row["updated_at"],
    )


def model_lifecycle_event_record_to_row(record: ModelLifecycleEventRecord) -> dict[str, Any]:
    previous_state = record.previous_state
    return {
        "event_id": record.event_id,
        "model_id": record.model_id,
        "previous_state": previous_state.value if previous_state is not None else None,
        "new_state": record.new_state.value,
        "occurred_at": record.occurred_at,
        "actor": record.actor,
        "actor_type": record.actor_type,
        "rationale": record.rationale,
        "state_version": record.state_version,
        "lifecycle_schema_version": record.lifecycle_schema_version,
    }


def row_to_model_lifecycle_event_record(row: RowMapping) -> ModelLifecycleEventRecord:
    previous_state = row["previous_state"]
    return ModelLifecycleEventRecord(
        event_id=row["event_id"],
        model_id=row["model_id"],
        previous_state=ModelLifecycleState(previous_state) if previous_state is not None else None,
        new_state=ModelLifecycleState(row["new_state"]),
        occurred_at=row["occurred_at"],
        actor=row["actor"],
        actor_type=row["actor_type"],
        rationale=row["rationale"],
        state_version=row["state_version"],
        lifecycle_schema_version=row["lifecycle_schema_version"],
    )


def model_artifact_record_to_row(record: ModelArtifactRecord) -> dict[str, Any]:
    return {
        "artifact_id": record.artifact_id,
        "model_id": record.model_id,
        "format": record.format,
        "relative_path": record.relative_path,
        "checksum": record.checksum,
        "size_bytes": record.size_bytes,
        "created_at": record.created_at,
    }


def row_to_model_artifact_record(row: RowMapping) -> ModelArtifactRecord:
    return ModelArtifactRecord(
        artifact_id=row["artifact_id"],
        model_id=row["model_id"],
        format=row["format"],
        relative_path=row["relative_path"],
        checksum=row["checksum"],
        size_bytes=row["size_bytes"],
        created_at=row["created_at"],
    )
