from typing import Literal, Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.assessment import Assessment
from app.schemas.enums import ReviewStatus
from app.schemas.validators import SafeText, UtcDatetime


class HumanReview(BaseModel):
    """A human analyst's disposition of an Assessment: approve, reject,
    modify, or escalate. Never overwrites the Assessment it reviews -- it
    is a new, separately queryable record, keeping model output and
    human-approved conclusion permanently distinct. Human-authored, not
    generator-authored, so it carries no Provenance (which identifies a
    generator/source, not a person) and the synthetic-data generator never
    creates one.

    ``revised_assessment`` and ``escalation_reason`` are only ever set for
    their matching ``decision`` -- see the validators below. A MODIFIED
    disposition never mutates the original Assessment; it carries a whole
    new Assessment instance representing the human-reviewed version, so the
    original stays permanently intact and queryable."""

    model_config = ConfigDict(frozen=True)

    review_id: UUID = Field(default_factory=uuid4)
    assessment_id: UUID
    reviewer_id: str
    decision: ReviewStatus
    rationale: SafeText
    reviewed_at: UtcDatetime
    revised_assessment: Assessment | None = None
    escalation_reason: SafeText | None = None
    reviewed_packet_id: UUID | None = None
    is_synthetic: Literal[True] = True

    @model_validator(mode="after")
    def _check_decision_is_terminal(self) -> Self:
        if self.decision == ReviewStatus.PENDING:
            raise ValueError("decision must not be pending -- a review is a completed disposition")
        return self

    @model_validator(mode="after")
    def _check_revised_assessment_matches_decision(self) -> Self:
        if self.decision == ReviewStatus.MODIFIED and self.revised_assessment is None:
            raise ValueError("revised_assessment is required when decision is modified")
        if self.decision != ReviewStatus.MODIFIED and self.revised_assessment is not None:
            raise ValueError("revised_assessment must be omitted unless decision is modified")
        return self

    @model_validator(mode="after")
    def _check_escalation_reason_matches_decision(self) -> Self:
        if self.decision == ReviewStatus.ESCALATED and self.escalation_reason is None:
            raise ValueError("escalation_reason is required when decision is escalated")
        if self.decision != ReviewStatus.ESCALATED and self.escalation_reason is not None:
            raise ValueError("escalation_reason must be omitted unless decision is escalated")
        return self
