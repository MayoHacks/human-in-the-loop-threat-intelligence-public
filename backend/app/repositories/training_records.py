"""Row-shaped Pydantic types for Phase 4B training/model-governance
persistence (ADR-0012).

Sibling to ``app.repositories.evaluation_records``, same rules: every type
here is frozen, addressed only by domain/plain-JSON-safe types -- no
SQLAlchemy type appears here. These types are the persistence-layer's own
vocabulary, distinct from ``app.training``'s pure in-memory types
(``PreprocessingSpec``, ``CalibrationReport``, ``ThresholdSelectionResult``,
etc.) -- a training run's/model's *persisted row* is not the same object as
the pure value that produced it, exactly how ``BenchmarkRunRecord`` is not
``BenchmarkRunResult``.

``ModelLifecycleState`` and ``ModelCard`` are defined here (not in
``app.training``) because they describe a *persisted model's* governance
state, not a training computation -- there is no pure-domain equivalent to
mirror, unlike every other type in this module.
"""

from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.evaluation.metrics import CalibrationBin
from app.evaluation.warnings import EvaluationWarning
from app.schemas.validators import UtcDatetime


class ModelLifecycleState(StrEnum):
    """The finite set of states a persisted model can hold (ADR-0012).

    No production/deployment status exists -- ``APPROVED_FOR_SYNTHETIC_
    EVALUATION`` is the most privileged state a model can reach, and it
    authorizes only synthetic-environment inference (see
    ``docs/safety-and-scope.md``), never a deployment claim.
    """

    TRAINED = "trained"
    EVALUATED = "evaluated"
    CANDIDATE = "candidate"
    APPROVED_FOR_SYNTHETIC_EVALUATION = "approved_for_synthetic_evaluation"
    REJECTED = "rejected"
    RETIRED = "retired"


class ModelCard(BaseModel):
    """Fixed, mandatory narrative fields every model manifest carries."""

    model_config = ConfigDict(frozen=True)

    intended_use: str = Field(min_length=1)
    limitations: str = Field(min_length=1)
    synthetic_only_statement: str = Field(min_length=1)
    no_real_world_validity_statement: str = Field(min_length=1)


class TrainingRunRecord(BaseModel):
    """The ``training_runs`` row for one completed training run.

    Carries the full reproducibility record -- the resolved training
    config, fitted preprocessing spec, selected hyperparameters, and final
    ``(coef, intercept)`` -- but not the per-candidate trial sweep, which
    is persisted separately as ``HyperparameterTrialRecord`` rows addressed
    by the same ``training_run_id``.
    """

    model_config = ConfigDict(frozen=True)

    training_run_id: UUID
    dataset_manifest_id: UUID
    feature_set_version: str
    label_definition_version: str
    algorithm_id: str
    algorithm_version: str
    training_config_version: str
    training_config: dict[str, Any]
    seed: int
    validation_subsplit_counts: dict[str, int]
    preprocessing_spec: dict[str, Any]
    selected_hyperparameters: dict[str, float | int | str | None]
    coef: list[float]
    intercept: float
    warnings: list[EvaluationWarning]
    environment: dict[str, str]
    disclosure: str = Field(min_length=1)
    created_at: UtcDatetime


class HyperparameterTrialRecord(BaseModel):
    """One ``hyperparameter_trials`` row: one evaluated grid candidate's
    PR-AUC on ``validation_tune`` for one training run.

    Mirrors ``app.training.hyperparameters.HyperparameterTrialResult``
    field-for-field, plus ``is_selected`` (persistence-only bookkeeping --
    the pure domain type identifies the winner via
    ``HyperparameterSelectionResult.chosen_index`` instead).
    """

    model_config = ConfigDict(frozen=True)

    trial_id: UUID
    training_run_id: UUID
    candidate_index: int = Field(ge=0)
    hyperparameters: dict[str, float | int | str | None]
    pr_auc: float = Field(ge=0.0, le=1.0)
    pr_auc_undefined_reason: str | None = None
    is_selected: bool
    created_at: UtcDatetime


class CalibrationResultRecord(BaseModel):
    """The ``calibration_results`` row for one model: the full
    ``app.training.calibration.CalibrationReport`` plus the structured
    warnings ``fit_calibration`` returned alongside it (e.g.
    ``calibration_insufficient_support``)."""

    model_config = ConfigDict(frozen=True)

    calibration_result_id: UUID
    model_id: UUID
    method: Literal["sigmoid", "none"]
    subsplit: Literal["validation_calibration"] = "validation_calibration"
    sample_count: int = Field(ge=0)
    positive_count: int = Field(ge=0)
    negative_count: int = Field(ge=0)
    scenario_count: int = Field(ge=0)
    gate_passed: bool
    brier_before: float | None
    brier_after: float | None
    ece_before: float | None
    ece_after: float | None
    calibration_bins_before: list[CalibrationBin]
    calibration_bins_after: list[CalibrationBin] | None
    warnings: list[EvaluationWarning]
    created_at: UtcDatetime


class ModelManifestRecord(BaseModel):
    """The immutable portion of one ``model_manifests`` row.

    Deliberately excludes ``current_status``/``state_version``/
    ``updated_at`` -- those are the mutable lifecycle projection, read via
    ``ModelLifecycleProjection`` and written only through
    ``ModelManifestRepository.add``/``.apply_lifecycle_transition``, never
    through this type.
    """

    model_config = ConfigDict(frozen=True)

    model_id: UUID
    training_run_id: UUID
    dataset_manifest_id: UUID
    dataset_checksum: str = Field(min_length=1)
    feature_set_version: str
    label_definition_version: str
    algorithm_id: str
    algorithm_version: str
    decision_policy_version: str
    hyperparameters: dict[str, float | int | str | None]
    calibration_method: Literal["sigmoid", "none"]
    threshold: float = Field(ge=0.0, le=1.0)
    threshold_objective: str
    threshold_candidate_sweep: list[dict[str, Any]]
    abstention_config: dict[str, Any]
    artifact_id: UUID
    artifact_format: str
    artifact_checksum: str = Field(min_length=1)
    evaluation_linkage: UUID | None
    model_card: ModelCard
    created_at: UtcDatetime
    created_by: str = Field(min_length=1)
    disclosure: str = Field(min_length=1)


class ModelLifecycleProjection(BaseModel):
    """A read-only snapshot of one model's current lifecycle state --
    query-efficient, not authoritative. ``app.repositories.
    training_interfaces.ModelLifecycleEventRepository.list_for_model``
    ordered by ``state_version`` is the authoritative history this
    projection must always reconstruct exactly (see that Protocol's
    docstring)."""

    model_config = ConfigDict(frozen=True)

    model_id: UUID
    current_status: ModelLifecycleState
    state_version: int = Field(ge=0)
    updated_at: UtcDatetime


class ModelLifecycleEventRecord(BaseModel):
    """One immutable ``model_lifecycle_events`` row.

    ``state_version`` is the resulting version *after* this event (``0``
    for the initial ``TRAINED`` event, whose ``previous_state`` is
    ``None``). ``lifecycle_schema_version`` pins which legal-transition
    table validated this event at the time it was appended (application-
    service concern, not enforced by this type or by persistence)."""

    model_config = ConfigDict(frozen=True)

    event_id: UUID
    model_id: UUID
    previous_state: ModelLifecycleState | None
    new_state: ModelLifecycleState
    occurred_at: UtcDatetime
    actor: str = Field(min_length=1)
    actor_type: Literal["human", "service"]
    rationale: str = Field(min_length=1)
    state_version: int = Field(ge=0)
    lifecycle_schema_version: str


class ModelArtifactRecord(BaseModel):
    """One ``model_artifacts`` row: trusted-artifact *metadata* only
    (format, path, checksum, size) -- writing or reading the artifact's
    actual bytes is a separate, later task's responsibility (ADR-0012
    Section L); this type only ever round-trips through persistence."""

    model_config = ConfigDict(frozen=True)

    artifact_id: UUID
    model_id: UUID
    format: str
    relative_path: str = Field(min_length=1)
    checksum: str = Field(min_length=1)
    size_bytes: int = Field(ge=0)
    created_at: UtcDatetime
