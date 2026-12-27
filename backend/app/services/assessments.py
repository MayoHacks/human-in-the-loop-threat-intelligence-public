"""Assessment-creation and read use cases (Phase 3A; ADR-0009).

``CreateAssessmentFromEvent`` composes the existing repositories and the
Phase 2 pipeline (``app.orchestration.pipeline.create_assessment``) --
it never recomputes a risk score or reconstructs the domain rules that
``compute_assessment``/``RuleBasedRiskModel`` already own.
"""

from uuid import UUID

from app.clock import Clock
from app.orchestration.pipeline import create_assessment
from app.orchestration.results import AssessmentCreationResult
from app.repositories.interfaces import (
    AssessmentRepository,
    AuditRepository,
    EntityRepository,
    EvidenceRepository,
    ObservedEventRepository,
)
from app.schemas.assessment import Assessment
from app.schemas.records import ObservedEvent
from app.scoring.interfaces import RiskModel
from app.services.commands import CreateAssessmentFromEventCommand


class CreateAssessmentFromEvent:
    """Loads a previously ingested event (and its linked evidence/entities),
    scores it via the injected ``RiskModel``, stores the resulting
    ``Assessment``, and appends the CREATED audit event.

    Never auto-submits the new assessment for review -- that is the
    separate ``SubmitAssessmentForReview`` use case's responsibility, per
    ``create_assessment``'s own docstring in ``app.orchestration.pipeline``.

    Entity resolution deliberately does not raise if some of
    ``event.entity_ids`` are unresolvable: ``EntityRepository.list_by_ids``
    silently skips them (see that Protocol's docstring), and
    ``compute_assessment`` reports each unresolved id as an information gap
    on the resulting ``Assessment`` rather than failing the request. This
    use case must not "fix" that by adding a not-found check of its own.
    """

    def __init__(
        self,
        observed_events: ObservedEventRepository,
        evidence: EvidenceRepository,
        entities: EntityRepository,
        assessments: AssessmentRepository,
        audit: AuditRepository,
        risk_model: RiskModel,
        clock: Clock,
    ) -> None:
        self._observed_events = observed_events
        self._evidence = evidence
        self._entities = entities
        self._assessments = assessments
        self._audit = audit
        self._risk_model = risk_model
        self._clock = clock

    async def execute(
        self, command: CreateAssessmentFromEventCommand
    ) -> AssessmentCreationResult:
        event = await self._observed_events.get(command.source_event_id)
        linked_evidence = await self._evidence.list_for_event(event.event_id)
        # Deliberately not filtered/validated further here -- an
        # unresolvable id is silently skipped by list_by_ids and surfaces as
        # an information gap inside compute_assessment, not an error.
        resolved_entities = await self._entities.list_by_ids(event.entity_ids)

        result = create_assessment(
            event,
            linked_evidence,
            resolved_entities,
            self._risk_model,
            actor=command.actor,
            generated_at=self._clock.now(),
        )

        # Sequential, not gathered: Phase 3B must be able to wrap this call
        # sequence in a single transaction without restructuring it.
        await self._assessments.add(result.assessment)
        await self._audit.append(result.audit_event)

        return result


class GetAssessment:
    """Loads a single ``Assessment`` by id via ``AssessmentRepository``."""

    def __init__(self, assessments: AssessmentRepository) -> None:
        self._assessments = assessments

    async def execute(self, assessment_id: UUID) -> Assessment:
        return await self._assessments.get(assessment_id)


class ListAssessments:
    """Lists every stored ``Assessment`` via ``AssessmentRepository``, in
    that repository's documented total order."""

    def __init__(self, assessments: AssessmentRepository) -> None:
        self._assessments = assessments

    async def execute(self) -> list[Assessment]:
        return await self._assessments.list()


class GetObservedEvent:
    """Loads a single ``ObservedEvent`` by id via ``ObservedEventRepository``.

    Mirrors ``GetAssessment``'s shape so routes depend on an application
    service, not a repository, when reading a single ingested event."""

    def __init__(self, observed_events: ObservedEventRepository) -> None:
        self._observed_events = observed_events

    async def execute(self, event_id: UUID) -> ObservedEvent:
        return await self._observed_events.get(event_id)
