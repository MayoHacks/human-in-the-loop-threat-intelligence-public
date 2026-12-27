"""Phase 4B training-run API v1 DTOs (ADR-0012; Task #6).

Read-only: there is no request DTO here because no route in
``app.api.v1.routes.training_runs`` ever creates or mutates a training run --
training is triggered out-of-band (CLI only, per ADR-0012 Section T), never
via HTTP. Every response type below carries a non-empty ``disclosure`` field,
mirroring ``app.api.v1.schemas.evaluation``'s own mandatory-disclosure rule:
every training result surfaced through this API must be accompanied by a
plain synthetic-only statement.

This interface has no authentication (ADR-0009's documented residual risk,
unchanged by ADR-0012) and is local-development/synthetic-only, exactly like
every other Phase 3A/4A route.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TrainingRunSummaryResponse(BaseModel):
    """Response-side summary of a stored ``TrainingRunRecord``, for the list
    endpoint."""

    model_config = ConfigDict(frozen=True)

    training_run_id: UUID
    dataset_manifest_id: UUID
    feature_set_version: str
    label_definition_version: str
    algorithm_id: str
    algorithm_version: str
    training_config_version: str
    created_at: datetime
    disclosure: str = Field(min_length=1)


class TrainingRunDetailResponse(BaseModel):
    """Response-side detail of a stored ``TrainingRunRecord``, for the
    single-run endpoint.

    ``training_config``/``preprocessing_spec``/``warnings`` are already
    plain-JSON-safe ``dict``/``list[dict]`` shapes on the stored record
    itself (built via ``.model_dump(mode="json")`` at training time) -- this
    DTO passes them through unchanged rather than redeclaring their internal
    fields, the same documented exception
    ``app.api.v1.mappers.evaluation`` takes for ``MetricResultResponse``.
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
    warnings: list[dict[str, object]]
    environment: dict[str, str]
    created_at: datetime
    disclosure: str = Field(min_length=1)
