"""Assessment-related API v1 DTOs.

``CreateAssessmentRequest`` deliberately carries only ``source_event_id``
(plus the approved ``actor`` override) -- never an inline source-event
payload. This mirrors ``app.services.commands.
CreateAssessmentFromEventCommand`` exactly: the use case always loads the
already-ingested event from the repository, so a caller cannot smuggle in
an event, evidence, or entity the repository never actually stored. This is
an explicit Phase 3A constraint, not an oversight.

``RevisedAssessmentRequest`` (plus its nested ``RiskFactorRequest``/
``ConfidenceRequest``/``UncertaintyRequest``) exists because
``CompleteAssessmentReviewCommand.revised_assessment`` needs a full,
already-scored domain ``Assessment`` -- which, per the hard separation
rule, can never appear directly in a request DTO. The mapper
(``app.api.v1.mappers.assessments.revised_assessment_request_to_domain``)
builds the real ``Assessment`` from this DTO's fields, and the domain
model's own validators (risk_tier/risk_score consistency, bounds ordering,
etc.) run at that point.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.schemas.common import ProvenanceRequest, ProvenanceResponse
from app.schemas.enums import ReviewStatus, RiskTier, UncertaintyLevel


class CreateAssessmentRequest(BaseModel):
    """Input to create an assessment from an already-ingested event."""

    model_config = ConfigDict(frozen=True)

    source_event_id: UUID
    actor: str = "rule-based-risk-model"


class RiskFactorRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    description: str
    weight: float = Field(ge=0.0, le=1.0)
    supporting_evidence_ids: list[UUID] = Field(default_factory=list)


class ConfidenceRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    score: float = Field(ge=0.0, le=1.0)
    basis: str


class UncertaintyRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    level: UncertaintyLevel
    lower_bound: float | None = Field(default=None, ge=0.0, le=1.0)
    upper_bound: float | None = Field(default=None, ge=0.0, le=1.0)
    rationale: str


class RevisedAssessmentRequest(BaseModel):
    """A caller-computed, full replacement ``Assessment`` submitted as part
    of a MODIFIED review disposition. ``assessment_id`` is optional -- when
    omitted, the domain ``Assessment`` default (a fresh ``uuid4``) applies."""

    model_config = ConfigDict(frozen=True)

    assessment_id: UUID | None = None
    subject_entity_ids: list[UUID] = Field(default_factory=list)
    evidence_ids: list[UUID] = Field(default_factory=list)
    risk_score: float = Field(ge=0.0, le=1.0)
    risk_tier: RiskTier
    risk_factors: list[RiskFactorRequest] = Field(default_factory=list)
    confidence: ConfidenceRequest
    uncertainty: UncertaintyRequest
    narrative: str
    information_gaps: list[str] = Field(default_factory=list)
    generated_at: datetime
    model_version: str
    provenance: ProvenanceRequest


class RiskFactorResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    description: str
    weight: float
    supporting_evidence_ids: list[UUID]


class ConfidenceResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    score: float
    basis: str


class UncertaintyResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    level: UncertaintyLevel
    lower_bound: float | None
    upper_bound: float | None
    rationale: str


class AssessmentSummaryResponse(BaseModel):
    """Fields needed to list assessments without fetching each one's full
    detail. ``human_approved`` and ``review_status`` are always present so a
    client can never mistake a pending assessment for an approved one, and
    ``is_synthetic`` is exposed as a safety-relevant signal for the human
    reviewer."""

    model_config = ConfigDict(frozen=True)

    assessment_id: UUID
    risk_score: float
    risk_tier: RiskTier
    review_status: ReviewStatus
    human_approved: bool
    is_synthetic: bool
    generated_at: datetime
    model_version: str


class AssessmentDetailResponse(BaseModel):
    """The full assessment: every ``AssessmentSummaryResponse`` field plus
    the supporting rationale, evidence/entity references, and provenance."""

    model_config = ConfigDict(frozen=True)

    assessment_id: UUID
    risk_score: float
    risk_tier: RiskTier
    review_status: ReviewStatus
    human_approved: bool
    is_synthetic: bool
    generated_at: datetime
    model_version: str
    risk_factors: list[RiskFactorResponse]
    confidence: ConfidenceResponse
    uncertainty: UncertaintyResponse
    narrative: str
    information_gaps: list[str]
    evidence_ids: list[UUID]
    subject_entity_ids: list[UUID]
    provenance: ProvenanceResponse
