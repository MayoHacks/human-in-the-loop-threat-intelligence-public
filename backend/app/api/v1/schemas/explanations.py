"""Phase 5A explanation-packet API v1 DTOs (ADR-0013, Task 5A-5).

Read-only: no request DTO -- explanation packets are produced out-of-band
via ``build_explanation_packet.py``/``ExplainTrustedPrediction``/
``ExplainDeterministicAssessment``, never via HTTP (decision W.5).
``disclosure`` is mandatory and non-empty.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class FeatureContributionResponse(BaseModel):
    """Response-side mirror of one stored ``FeatureContribution``."""

    model_config = ConfigDict(frozen=True)

    feature_contribution_id: UUID
    explanation_id: UUID
    feature_position: int
    feature_name: str
    feature_set_version: str
    raw_value: float
    preprocessed_value: float
    coefficient: float
    contribution: float


class RuleExplanationComponentResponse(BaseModel):
    """Response-side mirror of one stored ``RuleExplanationComponent``."""

    model_config = ConfigDict(frozen=True)

    rule_component_id: UUID
    explanation_id: UUID
    rule_id: str
    rule_version: str
    stable_order: int
    triggered: bool
    contribution: float
    supporting_evidence_ids: list[UUID]
    description: str
    warning: str | None


class ExplanationPacketResponse(BaseModel):
    """Response-side mirror of a stored ``ExplanationPacket`` aggregate,
    including its one present child family (the other is always an empty
    list, never omitted -- mirrors ``ExplanationRepository.get``'s own
    return-shape convention). Never carries a ``RetrievalGroundTruthLabel``
    field (layer 5/5 of the evaluation-truth isolation guarantee, plan
    section K)."""

    model_config = ConfigDict(frozen=True)

    explanation_id: UUID
    schema_version: str
    explanation_kind: str
    explanation_generator_id: str
    explanation_generator_version: str
    dataset_snapshot_id: UUID | None
    scenario_id: UUID | None
    assessment_id: UUID | None
    model_id: UUID | None
    model_version: str | None
    training_run_id: UUID | None
    ruleset_id: str | None
    ruleset_version: str | None
    retrieval_run_id: UUID | None
    evidence_bundle_id: UUID | None
    raw_probability: float | None
    calibrated_probability: float | None
    threshold: float | None
    calibration_present: bool | None
    uncertainty_lower: float | None
    uncertainty_upper: float | None
    should_abstain: bool
    abstention_reason_codes: list[str]
    abstention_rationale: str | None
    warnings: list[str]
    is_synthetic: bool
    created_at: datetime
    disclosure: str = Field(min_length=1)
    checksum: str
    provenance: dict[str, object]
    feature_contributions: list[FeatureContributionResponse]
    rule_components: list[RuleExplanationComponentResponse]
