"""CreateAssessmentFromEvent, GetAssessment, ListAssessments: the service
path from a stored ObservedEvent to a stored, scored Assessment."""

from collections.abc import Awaitable, Callable
from datetime import timedelta
from uuid import uuid4

import pytest

from app.repositories.errors import RecordNotFoundError
from app.schemas.enums import AuditAction
from app.schemas.scenario import Scenario
from app.scoring.ruleset import DEFAULT_RULESET
from app.services.commands import CreateAssessmentFromEventCommand, IngestObservedEventCommand
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.api.conftest import Services
from tests.unit.schemas.factories import make_generator_provenance, make_observed_event

IngestScenario = Callable[[Services, Scenario], Awaitable[None]]


async def test_create_assessment_from_event_requires_prior_ingestion(services: Services) -> None:
    with pytest.raises(RecordNotFoundError):
        await services.create_assessment.execute(
            CreateAssessmentFromEventCommand(source_event_id=uuid4())
        )


async def test_create_assessment_from_event_stores_assessment_and_audit_event(
    services: Services, ingest_scenario: IngestScenario
) -> None:
    scenario = generate_dataset(seed=1, count=1)[0]
    await ingest_scenario(services, scenario)
    event = scenario.observed_events[0]

    result = await services.create_assessment.execute(
        CreateAssessmentFromEventCommand(source_event_id=event.event_id)
    )

    stored = await services.bundle.assessments.get(result.assessment.assessment_id)
    assert stored == result.assessment
    assert stored.generated_at == services.clock.now()

    audit_events = await services.bundle.audit.list_for_subject(result.assessment.assessment_id)
    assert [e.action for e in audit_events] == [AuditAction.CREATED]
    assert audit_events[0].event_id == result.audit_event.event_id


async def test_create_assessment_from_event_never_auto_submits_for_review(
    services: Services, ingest_scenario: IngestScenario
) -> None:
    scenario = generate_dataset(seed=2, count=1)[0]
    await ingest_scenario(services, scenario)
    event = scenario.observed_events[0]

    result = await services.create_assessment.execute(
        CreateAssessmentFromEventCommand(source_event_id=event.event_id)
    )

    audit_events = await services.bundle.audit.list_for_subject(result.assessment.assessment_id)
    assert AuditAction.SUBMITTED_FOR_REVIEW not in [e.action for e in audit_events]


async def test_scoring_is_deterministic_through_the_service_layer(
    services_factory: Callable[[], Services],
    ingest_scenario: IngestScenario,
) -> None:
    """Two independent Services instances (separate repository bundles),
    fed the same event/evidence/entities, must score identically -- the
    only field that legitimately differs is assessment_id, which is
    freshly generated per call like every other Phase 1 model."""
    scenario = generate_dataset(seed=7, count=1)[0]
    event = scenario.observed_events[0]

    first, second = services_factory(), services_factory()
    for services in (first, second):
        await ingest_scenario(services, scenario)

    first_result = await first.create_assessment.execute(
        CreateAssessmentFromEventCommand(source_event_id=event.event_id)
    )
    second_result = await second.create_assessment.execute(
        CreateAssessmentFromEventCommand(source_event_id=event.event_id)
    )

    a, b = first_result.assessment, second_result.assessment
    assert a.assessment_id != b.assessment_id
    assert a.risk_score == b.risk_score
    assert a.risk_tier == b.risk_tier
    assert a.risk_factors == b.risk_factors
    assert a.confidence == b.confidence
    assert a.uncertainty == b.uncertainty
    assert a.information_gaps == b.information_gaps
    assert a.model_version == b.model_version


async def test_ruleset_version_and_provenance_preserved_through_service_path(
    services: Services, ingest_scenario: IngestScenario
) -> None:
    scenario = generate_dataset(seed=3, count=1)[0]
    await ingest_scenario(services, scenario)
    event = scenario.observed_events[0]

    result = await services.create_assessment.execute(
        CreateAssessmentFromEventCommand(source_event_id=event.event_id)
    )

    assert result.assessment.model_version == DEFAULT_RULESET.version
    assert result.assessment.provenance.source_system == event.provenance.source_system
    assert (
        result.assessment.provenance.generation_metadata == event.provenance.generation_metadata
    )
    assert result.assessment.provenance.transformation_chain[-1] == (
        f"scored-by:{DEFAULT_RULESET.version}"
    )


async def test_unresolvable_entity_reference_becomes_an_information_gap(
    services: Services,
) -> None:
    """A stored ObservedEvent that references an entity id never ingested
    must not fail CreateAssessmentFromEvent -- EntityRepository.list_by_ids
    silently skips it, and compute_assessment reports it as an information
    gap. This preserves the Phase 2 behaviour documented in
    tests/unit/scoring/test_rules_information_gaps.py."""
    missing_entity_id = uuid4()
    event = make_observed_event(
        entity_ids=[missing_entity_id], provenance=make_generator_provenance()
    )
    await services.ingest_event.execute(IngestObservedEventCommand(event=event))

    result = await services.create_assessment.execute(
        CreateAssessmentFromEventCommand(source_event_id=event.event_id)
    )

    assert any(f"Entity {missing_entity_id}" in gap for gap in result.assessment.information_gaps)


async def test_list_assessments_orders_by_generated_at_then_id(
    services: Services, ingest_scenario: IngestScenario
) -> None:
    scenario = generate_dataset(seed=4, count=1)[0]
    await ingest_scenario(services, scenario)
    event = scenario.observed_events[0]

    first = await services.create_assessment.execute(
        CreateAssessmentFromEventCommand(source_event_id=event.event_id, actor="engine-a")
    )
    services.clock.advance(timedelta(minutes=1))
    second = await services.create_assessment.execute(
        CreateAssessmentFromEventCommand(source_event_id=event.event_id, actor="engine-b")
    )

    listed = await services.list_assessments.execute()

    assert [a.assessment_id for a in listed] == [
        first.assessment.assessment_id,
        second.assessment.assessment_id,
    ]


async def test_get_assessment_missing_raises_record_not_found(services: Services) -> None:
    with pytest.raises(RecordNotFoundError):
        await services.get_assessment.execute(uuid4())
