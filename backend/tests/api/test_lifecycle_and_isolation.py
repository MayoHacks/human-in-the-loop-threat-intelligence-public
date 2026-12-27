"""End-to-end lifecycle through the service layer (ingest -> create ->
submit -> start review -> complete review), audit-history ordering, and
isolation between independently constructed service instances."""

from collections.abc import Awaitable, Callable
from datetime import timedelta
from uuid import uuid4

import pytest

from app.repositories.errors import RecordNotFoundError
from app.schemas.enums import AuditAction, ReviewStatus
from app.schemas.scenario import Scenario
from app.services.commands import (
    CompleteAssessmentReviewCommand,
    CreateAssessmentFromEventCommand,
    StartAssessmentReviewCommand,
    SubmitAssessmentForReviewCommand,
)
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.api.conftest import Services

IngestScenario = Callable[[Services, Scenario], Awaitable[None]]


async def test_full_lifecycle_through_services_emits_audit_events_in_order(
    services: Services, ingest_scenario: IngestScenario
) -> None:
    scenario = generate_dataset(seed=11, count=1)[0]
    await ingest_scenario(services, scenario)
    event = scenario.observed_events[0]

    creation = await services.create_assessment.execute(
        CreateAssessmentFromEventCommand(source_event_id=event.event_id)
    )
    assessment_id = creation.assessment.assessment_id

    services.clock.advance(timedelta(minutes=1))
    await services.submit_for_review.execute(
        SubmitAssessmentForReviewCommand(assessment_id=assessment_id, submitted_by="system")
    )

    services.clock.advance(timedelta(minutes=1))
    await services.start_review.execute(
        StartAssessmentReviewCommand(assessment_id=assessment_id, reviewer_id="analyst-1")
    )

    services.clock.advance(timedelta(minutes=1))
    disposition = await services.complete_review.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=assessment_id,
            reviewer_id="analyst-1",
            decision=ReviewStatus.APPROVED,
            rationale="Consistent with the available evidence.",
        )
    )

    audit_events = await services.get_audit_history.execute(assessment_id)
    assert [e.action for e in audit_events] == [
        AuditAction.CREATED,
        AuditAction.SUBMITTED_FOR_REVIEW,
        AuditAction.REVIEW_STARTED,
        AuditAction.APPROVED,
    ]
    timestamps = [e.occurred_at for e in audit_events]
    assert timestamps == sorted(timestamps)
    assert len(set(timestamps)) == len(timestamps)
    assert {e.subject_id for e in audit_events} == {assessment_id}

    stored_reviews = await services.list_reviews.execute(assessment_id)
    assert stored_reviews == [disposition.review]

    stored_assessments = await services.list_assessments.execute()
    assert [a.assessment_id for a in stored_assessments] == [assessment_id]


async def test_get_assessment_audit_history_for_unknown_assessment_is_empty(
    services: Services,
) -> None:
    # A foreign-key style query, not a lookup by primary identifier -- an
    # assessment_id with no audit events returns an empty list rather than
    # raising, per AuditRepository.list_for_subject's contract.
    assert await services.get_audit_history.execute(uuid4()) == []


async def test_two_independently_constructed_services_do_not_share_storage(
    services_factory: Callable[[], Services],
    ingest_scenario: IngestScenario,
) -> None:
    scenario = generate_dataset(seed=12, count=1)[0]
    event = scenario.observed_events[0]

    first, second = services_factory(), services_factory()
    await ingest_scenario(first, scenario)

    creation = await first.create_assessment.execute(
        CreateAssessmentFromEventCommand(source_event_id=event.event_id)
    )

    # The second service instance never saw the ingested event or the
    # resulting assessment -- independent bundles share nothing.
    with pytest.raises(RecordNotFoundError):
        await second.create_assessment.execute(
            CreateAssessmentFromEventCommand(source_event_id=event.event_id)
        )
    with pytest.raises(RecordNotFoundError):
        await second.get_assessment.execute(creation.assessment.assessment_id)
    assert await second.list_assessments.execute() == []
    assert await first.list_assessments.execute() == [creation.assessment]
