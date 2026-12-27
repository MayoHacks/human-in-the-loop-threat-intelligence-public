from pydantic import BaseModel, ConfigDict

from app.schemas.assessment import Assessment
from app.schemas.audit import AuditEvent
from app.schemas.review import HumanReview


class AssessmentCreationResult(BaseModel):
    """Result of scoring a new assessment: the Assessment plus the single
    audit event recording its creation."""

    model_config = ConfigDict(frozen=True)

    assessment: Assessment
    audit_event: AuditEvent


class AuditOnlyResult(BaseModel):
    """Result of a lifecycle step that emits an audit event but produces no
    new domain record (submitting for review, starting a review)."""

    model_config = ConfigDict(frozen=True)

    audit_event: AuditEvent


class ReviewDispositionResult(BaseModel):
    """Result of a reviewer submitting a disposition: the HumanReview plus
    the matching audit event."""

    model_config = ConfigDict(frozen=True)

    review: HumanReview
    audit_event: AuditEvent
