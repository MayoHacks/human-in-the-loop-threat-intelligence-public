"""Bounded trusted-model inference API v1 DTOs (ADR-0012 Section T; Task #7).

``TrustedInferenceRequest`` accepts only two identifiers -- a
``dataset_snapshot_id`` (an already-registered ``DatasetManifest``) and a
``scenario_id`` within that snapshot -- both pre-existing, trusted
synthetic identifiers. It never accepts a raw feature dictionary, an
artifact path, an algorithm choice, or any executable content. ``model_id``
is a path parameter on the route, not a request-body field (see
``app.api.v1.routes.models``).

``TrustedInferenceResponse`` always carries the mandatory synthetic-only
``disclosure`` field and never a lifecycle-mutation side effect -- this
endpoint performs no approval, promotion, or external action of any kind.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TrustedInferenceRequest(BaseModel):
    """Request body for ``POST /api/v1/models/{model_id}/inference``.

    Both fields reference already-registered, trusted synthetic data --
    never a raw feature payload, a file, or caller-supplied code."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dataset_snapshot_id: UUID
    scenario_id: UUID


class TrustedInferenceResponse(BaseModel):
    """Response body for a completed (non-erroring) trusted-inference call.

    ``probability``/``abstention_rationale`` are mutually exclusive with
    each other only insofar as the underlying ``PredictionResult`` already
    enforces (``score`` is ``None`` iff ``outcome`` is ``abstain``) --
    this DTO does not re-validate that invariant, only mirrors it.
    """

    model_config = ConfigDict(frozen=True)

    model_id: UUID
    training_run_id: UUID
    model_version: str
    decision_policy_version: str
    feature_set_version: str
    label_definition_version: str
    dataset_snapshot_id: UUID
    scenario_id: UUID
    predicted_outcome: str
    probability: float | None
    abstained: bool
    abstention_rationale: str | None
    computed_at: datetime
    disclosure: str = Field(min_length=1)
