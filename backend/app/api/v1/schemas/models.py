"""Phase 4B model-manifest/model-governance API v1 DTOs (ADR-0012; Task #6).

Read-only: there is no request DTO here because no route in
``app.api.v1.routes.models`` ever creates, evaluates, promotes, approves,
rejects, or retires a model -- every state-changing model-governance
operation stays CLI/internal-service-only (ADR-0012 Section T), because this
interface has no authentication, exactly like the rest of Phase 3A/4A. Every
response type below carries a non-empty ``disclosure`` field.

``ModelManifestDetailResponse.current_status``/``state_version``/
``updated_at`` are the *current* lifecycle projection, not part of the
underlying frozen ``ModelManifestRecord`` -- see
``app.repositories.training_records.ModelManifestRecord``'s own docstring
for why the two are deliberately separate types. There is no production or
deployment status here: ``approved_for_synthetic_evaluation`` is the most
privileged state a model can reach, and it authorizes only bounded synthetic
inference, never a deployment claim.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ModelManifestSummaryResponse(BaseModel):
    """Response-side summary of a stored ``ModelManifestRecord``, for the
    list endpoint. Carries no lifecycle-status field -- listing every
    manifest's current projection would require one extra read per manifest,
    which ``ListModelManifests`` (Task #5) does not provide; fetch
    ``GET /models/{model_id}`` for one model's current status."""

    model_config = ConfigDict(frozen=True)

    model_id: UUID
    training_run_id: UUID
    dataset_manifest_id: UUID
    feature_set_version: str
    label_definition_version: str
    algorithm_id: str
    algorithm_version: str
    decision_policy_version: str
    calibration_method: str
    threshold: float
    created_at: datetime
    created_by: str
    disclosure: str = Field(min_length=1)


class ModelManifestDetailResponse(BaseModel):
    """Response-side detail of a stored ``ModelManifestRecord`` plus its
    current lifecycle projection, for the single-model endpoint."""

    model_config = ConfigDict(frozen=True)

    model_id: UUID
    training_run_id: UUID
    dataset_manifest_id: UUID
    dataset_checksum: str
    feature_set_version: str
    label_definition_version: str
    algorithm_id: str
    algorithm_version: str
    decision_policy_version: str
    hyperparameters: dict[str, float | int | str | None]
    calibration_method: str
    threshold: float
    threshold_objective: str
    threshold_candidate_sweep: list[dict[str, Any]]
    abstention_config: dict[str, Any]
    artifact_id: UUID
    artifact_format: str
    artifact_checksum: str
    evaluation_linkage: UUID | None
    created_at: datetime
    created_by: str
    disclosure: str = Field(min_length=1)
    current_status: str
    state_version: int
    updated_at: datetime


class ModelCardResponse(BaseModel):
    """Response-side model card -- the fixed narrative fields every model
    manifest carries, plus enough identity/version context to be read on its
    own without a separate manifest fetch. This is the already-persisted
    ``ModelManifestRecord.model_card`` (written once at training time), not a
    freshly computed report -- ADR-0012 Section O's fuller model-card vision
    (dataset/metrics/comparison narrative) is a later task, not implemented
    here; see the Task #6 report's deviations section."""

    model_config = ConfigDict(frozen=True)

    model_id: UUID
    algorithm_id: str
    algorithm_version: str
    decision_policy_version: str
    feature_set_version: str
    label_definition_version: str
    calibration_method: str
    threshold: float
    intended_use: str = Field(min_length=1)
    limitations: str = Field(min_length=1)
    synthetic_only_statement: str = Field(min_length=1)
    no_real_world_validity_statement: str = Field(min_length=1)
    disclosure: str = Field(min_length=1)


class ModelLifecycleEventResponse(BaseModel):
    """Response-side mirror of one immutable ``ModelLifecycleEventRecord``."""

    model_config = ConfigDict(frozen=True)

    event_id: UUID
    model_id: UUID
    previous_state: str | None
    new_state: str
    occurred_at: datetime
    actor: str
    actor_type: str
    rationale: str
    state_version: int
    lifecycle_schema_version: str


class ModelLifecycleHistoryResponse(BaseModel):
    """The current lifecycle projection plus the full ordered event history
    for one model -- replaying ``events`` in order must reconstruct
    ``current_status``/``state_version`` exactly (ADR-0012 Section N's
    authoritative-record guarantee)."""

    model_config = ConfigDict(frozen=True)

    model_id: UUID
    current_status: str
    state_version: int
    updated_at: datetime
    events: list[ModelLifecycleEventResponse]
