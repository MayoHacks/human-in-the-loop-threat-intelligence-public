from typing import Literal, Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import ReviewStatus, RiskTier, UncertaintyLevel
from app.schemas.provenance import Provenance
from app.schemas.validators import SafeText, UtcDatetime

# Risk-tier band cut points: an arbitrary-but-defensible academic choice,
# not derived from any real scoring methodology. Both the validator below
# and the synthetic-data generator import these same constants so the
# numeric score and categorical tier can never disagree by construction.
RISK_TIER_LOW_MAX = 0.25
RISK_TIER_MODERATE_MAX = 0.5
RISK_TIER_HIGH_MAX = 0.75


def risk_tier_for_score(risk_score: float) -> RiskTier:
    if risk_score < RISK_TIER_LOW_MAX:
        return RiskTier.LOW
    if risk_score < RISK_TIER_MODERATE_MAX:
        return RiskTier.MODERATE
    if risk_score < RISK_TIER_HIGH_MAX:
        return RiskTier.HIGH
    return RiskTier.CRITICAL


class RiskFactor(BaseModel):
    """A single contributing factor cited within an Assessment's rationale."""

    model_config = ConfigDict(frozen=True)

    description: SafeText
    weight: float = Field(ge=0.0, le=1.0)
    supporting_evidence_ids: list[UUID] = Field(default_factory=list)


class ConfidenceStatement(BaseModel):
    """The model's self-assessed certainty in its own risk score. Kept
    separate from UncertaintyStatement -- confidence and uncertainty are
    distinct concepts and must never be collapsed into one number."""

    model_config = ConfigDict(frozen=True)

    score: float = Field(ge=0.0, le=1.0)
    basis: SafeText


class UncertaintyStatement(BaseModel):
    """The irreducible ambiguity in an Assessment, independent of the
    model's confidence in its own score."""

    model_config = ConfigDict(frozen=True)

    level: UncertaintyLevel
    lower_bound: float | None = Field(default=None, ge=0.0, le=1.0)
    upper_bound: float | None = Field(default=None, ge=0.0, le=1.0)
    rationale: SafeText

    @model_validator(mode="after")
    def _check_bounds_order(self) -> Self:
        if (
            self.lower_bound is not None
            and self.upper_bound is not None
            and self.lower_bound > self.upper_bound
        ):
            raise ValueError("lower_bound must not exceed upper_bound")
        return self


class Assessment(BaseModel):
    """An AI-generated, provider-independent threat assessment. This is
    decision support for a human analyst, never a determination of fact,
    and it can never represent itself as human-approved -- human_approved
    is a fixed False; actual approval only ever comes from a separately
    created HumanReview record."""

    model_config = ConfigDict(frozen=True)

    assessment_id: UUID = Field(default_factory=uuid4)
    subject_entity_ids: list[UUID]
    evidence_ids: list[UUID]
    risk_score: float = Field(ge=0.0, le=1.0)
    risk_tier: RiskTier
    risk_factors: list[RiskFactor] = Field(default_factory=list)
    confidence: ConfidenceStatement
    uncertainty: UncertaintyStatement
    narrative: SafeText
    information_gaps: list[SafeText] = Field(default_factory=list)
    generated_at: UtcDatetime
    model_version: str
    review_status: Literal[ReviewStatus.PENDING] = ReviewStatus.PENDING
    human_approved: Literal[False] = False
    is_synthetic: Literal[True] = True
    provenance: Provenance

    @model_validator(mode="after")
    def _check_risk_tier_matches_score(self) -> Self:
        expected = risk_tier_for_score(self.risk_score)
        if self.risk_tier != expected:
            raise ValueError(
                f"risk_tier {self.risk_tier!r} does not match risk_score "
                f"{self.risk_score!r} (expected {expected!r})"
            )
        return self
