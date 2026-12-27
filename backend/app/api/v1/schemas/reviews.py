"""Review-lifecycle API v1 DTOs.

Each request carries ``assessment_id`` explicitly (rather than assuming a
future URL path parameter supplies it) so that the matching mapper in
``app.api.v1.mappers.reviews`` is a total, self-contained request-to-command
function; a later task's route wiring may still take the id from the path
and construct the request body from the remaining fields.

Every ``reviewer_id`` field below is caller-asserted and is NOT verified
against any authenticated identity -- authentication is deferred beyond
Phase 3A (ADR-0009's "Authentication" section records this as an accepted
residual risk, bounded by the Phase 3A API being local-development only).
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.schemas.assessments import AssessmentDetailResponse, RevisedAssessmentRequest
from app.schemas.enums import ReviewStatus

_REVIEWER_ID_DESCRIPTION = (
    "Caller-asserted reviewer identifier. NOT verified against any "
    "authenticated identity -- authentication is deferred beyond Phase 3A "
    "(ADR-0009). A value recorded here is not evidence that a specific "
    "human made this decision."
)


class SubmitForReviewRequest(BaseModel):
    """Marks a stored, draft assessment as submitted for human review."""

    model_config = ConfigDict(frozen=True)

    assessment_id: UUID
    submitted_by: str
    actor_type: str = "system"


class StartReviewRequest(BaseModel):
    """Records that a reviewer has begun reviewing a stored assessment."""

    model_config = ConfigDict(frozen=True)

    assessment_id: UUID
    reviewer_id: str = Field(description=_REVIEWER_ID_DESCRIPTION)


class CompleteReviewRequest(BaseModel):
    """Submits a reviewer's disposition for a stored assessment.

    ``revised_assessment`` is required exactly when ``decision`` is
    ``ReviewStatus.MODIFIED``, and ``escalation_reason`` exactly when
    ``decision`` is ``ReviewStatus.ESCALATED`` -- both invariants are
    enforced by ``HumanReview``'s own model validators when the mapper
    constructs it, not re-declared here."""

    model_config = ConfigDict(frozen=True)

    assessment_id: UUID
    reviewer_id: str = Field(description=_REVIEWER_ID_DESCRIPTION)
    decision: ReviewStatus
    rationale: str
    escalation_reason: str | None = None
    revised_assessment: RevisedAssessmentRequest | None = None
    reviewed_packet_id: UUID | None = None


class HumanReviewResponse(BaseModel):
    """Response-side mirror of a stored ``HumanReview``."""

    model_config = ConfigDict(frozen=True)

    review_id: UUID
    assessment_id: UUID
    reviewer_id: str
    decision: ReviewStatus
    rationale: str
    reviewed_at: datetime
    revised_assessment: AssessmentDetailResponse | None = None
    escalation_reason: str | None = None
    is_synthetic: bool
    reviewed_packet_id: UUID | None = None
