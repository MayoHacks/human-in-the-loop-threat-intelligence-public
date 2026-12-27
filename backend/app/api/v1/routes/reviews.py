"""Review-lifecycle routes (Phase 3A; ADR-0009).

Each request DTO in ``app.api.v1.schemas.reviews`` carries ``assessment_id``
as one of its own fields (see that module's docstring), so each route below
takes ``assessment_id`` from the URL path -- the REST-conventional,
authoritative source -- and folds it into the request body via
``model_copy`` before handing the body to the matching mapper. This is
plain request assembly, not a domain rule: no route here decides whether a
transition is valid, computes a score, or constructs an audit event --
every one of those decisions still happens inside the injected service
(``app.services.reviews``) via ``app.orchestration.pipeline``.
"""

from uuid import UUID

from fastapi import APIRouter, status

from app.api.v1.deps import (
    CompleteAssessmentReviewServiceDep,
    ListAssessmentReviewsServiceDep,
    StartAssessmentReviewServiceDep,
    SubmitAssessmentForReviewServiceDep,
)
from app.api.v1.mappers.audit import audit_event_to_response
from app.api.v1.mappers.reviews import (
    complete_review_request_to_command,
    human_review_to_response,
    start_review_request_to_command,
    submit_for_review_request_to_command,
)
from app.api.v1.schemas.audit import AuditEventResponse
from app.api.v1.schemas.reviews import (
    CompleteReviewRequest,
    HumanReviewResponse,
    StartReviewRequest,
    SubmitForReviewRequest,
)

router = APIRouter(tags=["reviews"])


@router.post(
    "/assessments/{assessment_id}/submit",
    response_model=AuditEventResponse,
    status_code=status.HTTP_201_CREATED,
)
async def submit_assessment_for_review(
    assessment_id: UUID,
    request: SubmitForReviewRequest,
    service: SubmitAssessmentForReviewServiceDep,
) -> AuditEventResponse:
    body = request.model_copy(update={"assessment_id": assessment_id})
    command = submit_for_review_request_to_command(body)
    result = await service.execute(command)
    return audit_event_to_response(result.audit_event)


@router.post(
    "/assessments/{assessment_id}/reviews/start",
    response_model=AuditEventResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_assessment_review(
    assessment_id: UUID,
    request: StartReviewRequest,
    service: StartAssessmentReviewServiceDep,
) -> AuditEventResponse:
    body = request.model_copy(update={"assessment_id": assessment_id})
    command = start_review_request_to_command(body)
    result = await service.execute(command)
    return audit_event_to_response(result.audit_event)


@router.post(
    "/assessments/{assessment_id}/reviews",
    response_model=HumanReviewResponse,
    status_code=status.HTTP_201_CREATED,
)
async def complete_assessment_review(
    assessment_id: UUID,
    request: CompleteReviewRequest,
    service: CompleteAssessmentReviewServiceDep,
) -> HumanReviewResponse:
    body = request.model_copy(update={"assessment_id": assessment_id})
    command = complete_review_request_to_command(body)
    result = await service.execute(command)
    return human_review_to_response(result.review)


@router.get(
    "/assessments/{assessment_id}/reviews",
    response_model=list[HumanReviewResponse],
    status_code=status.HTTP_200_OK,
)
async def list_assessment_reviews(
    assessment_id: UUID,
    service: ListAssessmentReviewsServiceDep,
) -> list[HumanReviewResponse]:
    reviews = await service.execute(assessment_id)
    return [human_review_to_response(review) for review in reviews]
