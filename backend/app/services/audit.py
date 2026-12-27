"""Audit-history read use case (Phase 3A; ADR-0009).

Read-only: this module never constructs or appends an ``AuditEvent`` --
every audit-append side effect lives in the use case that caused it
(``app.services.assessments``, ``app.services.reviews``), so there is
exactly one call site per lifecycle step that writes to the audit trail.
"""

from uuid import UUID

from app.repositories.interfaces import AuditRepository
from app.schemas.audit import AuditEvent


class GetAssessmentAuditHistory:
    """Lists every ``AuditEvent`` recorded against one assessment via
    ``AuditRepository``, in that repository's documented total order."""

    def __init__(self, audit: AuditRepository) -> None:
        self._audit = audit

    async def execute(self, assessment_id: UUID) -> list[AuditEvent]:
        return await self._audit.list_for_subject(assessment_id)
