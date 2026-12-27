"""Application-service layer (Phase 3A; ADR-0009).

Composes the existing Phase 1/2 pure functions
(``app.scoring``/``app.review``/``app.audit``/``app.orchestration``) behind
async, repository-injected use cases. See each submodule for the use cases
it owns:

- ``app.services.ingestion`` -- ``IngestObservedEvent``, ``IngestEvidenceItem``,
  ``IngestSyntheticEntity``
- ``app.services.assessments`` -- ``CreateAssessmentFromEvent``,
  ``GetAssessment``, ``ListAssessments``, ``GetObservedEvent``
- ``app.services.reviews`` -- ``SubmitAssessmentForReview``,
  ``StartAssessmentReview``, ``CompleteAssessmentReview``,
  ``ListAssessmentReviews``
- ``app.services.audit`` -- ``GetAssessmentAuditHistory``
"""

from app.services.assessments import (
    CreateAssessmentFromEvent,
    GetAssessment,
    GetObservedEvent,
    ListAssessments,
)
from app.services.audit import GetAssessmentAuditHistory
from app.services.ingestion import IngestEvidenceItem, IngestObservedEvent, IngestSyntheticEntity
from app.services.reviews import (
    CompleteAssessmentReview,
    ListAssessmentReviews,
    StartAssessmentReview,
    SubmitAssessmentForReview,
)

__all__ = [
    "CompleteAssessmentReview",
    "CreateAssessmentFromEvent",
    "GetAssessment",
    "GetAssessmentAuditHistory",
    "GetObservedEvent",
    "IngestEvidenceItem",
    "IngestObservedEvent",
    "IngestSyntheticEntity",
    "ListAssessmentReviews",
    "ListAssessments",
    "StartAssessmentReview",
    "SubmitAssessmentForReview",
]
