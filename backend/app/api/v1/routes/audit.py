"""Audit-history read route (Phase 3A; ADR-0009).

Read-only: no route in this module (or anywhere in Phase 3A) creates an
``AuditEvent`` directly -- every audit append is a side effect of an
ingestion, assessment-creation, or review use case in ``app.services``.
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import GetAssessmentAuditHistoryServiceDep
from app.api.v1.mappers.audit import audit_event_to_response
from app.api.v1.schemas.audit import AuditEventResponse

router = APIRouter(tags=["audit"])


@router.get(
    "/assessments/{assessment_id}/audit-events",
    response_model=list[AuditEventResponse],
    status_code=status.HTTP_200_OK,
)
async def get_assessment_audit_history(
    assessment_id: UUID,
    service: GetAssessmentAuditHistoryServiceDep,
) -> list[AuditEventResponse]:
    events = await service.execute(assessment_id)
    return [audit_event_to_response(event) for event in events]
