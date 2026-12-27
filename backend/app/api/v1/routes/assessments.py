"""Assessment creation and read routes (Phase 3A; ADR-0009).

``POST /assessments`` carries only ``source_event_id`` (via
``CreateAssessmentRequest``) -- never an inline event payload -- and no
route here ever combines assessment creation with approval or
finalization; those are the separate review-lifecycle routes in
``app.api.v1.routes.reviews``.
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import (
    CreateAssessmentFromEventServiceDep,
    GetAssessmentServiceDep,
    ListAssessmentsServiceDep,
)
from app.api.v1.mappers.assessments import (
    assessment_to_detail_response,
    assessment_to_summary_response,
    create_assessment_request_to_command,
)
from app.api.v1.schemas.assessments import (
    AssessmentDetailResponse,
    AssessmentSummaryResponse,
    CreateAssessmentRequest,
)

router = APIRouter(tags=["assessments"])


@router.post(
    "/assessments",
    response_model=AssessmentDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_assessment(
    request: CreateAssessmentRequest,
    service: CreateAssessmentFromEventServiceDep,
) -> AssessmentDetailResponse:
    command = create_assessment_request_to_command(request)
    result = await service.execute(command)
    return assessment_to_detail_response(result.assessment)


@router.get(
    "/assessments",
    response_model=list[AssessmentSummaryResponse],
    status_code=status.HTTP_200_OK,
)
async def list_assessments(
    service: ListAssessmentsServiceDep,
) -> list[AssessmentSummaryResponse]:
    assessments = await service.execute()
    return [assessment_to_summary_response(assessment) for assessment in assessments]


@router.get(
    "/assessments/{assessment_id}",
    response_model=AssessmentDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def get_assessment(
    assessment_id: UUID,
    service: GetAssessmentServiceDep,
) -> AssessmentDetailResponse:
    assessment = await service.execute(assessment_id)
    return assessment_to_detail_response(assessment)
