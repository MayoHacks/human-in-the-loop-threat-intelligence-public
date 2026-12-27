from app.errors import DomainError


class ReviewError(DomainError):
    """Base class for review-workflow domain errors."""


class AssessmentAlreadyFinalizedError(ReviewError):
    """The assessment's latest disposition is already terminal (APPROVED,
    MODIFIED, or REJECTED); no further review is permitted. ESCALATED is
    the only disposition that opens a new review round."""


class NonMonotonicReviewTimestampError(ReviewError):
    """A new review's ``reviewed_at`` is not strictly after the latest
    existing review's ``reviewed_at`` for the same assessment, so the
    review history would no longer have an unambiguous chronological order."""


class InvalidAssessmentRevisionError(ReviewError):
    """A MODIFIED disposition's ``revised_assessment`` changes the evidence
    or subject-entity linkage of the original assessment, or reuses the
    original's ``assessment_id`` -- either would fabricate new evidence
    linkage with no traceable provenance trail."""
