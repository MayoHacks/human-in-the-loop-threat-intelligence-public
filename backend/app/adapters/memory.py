"""Async in-memory repository adapters (Phase 3A; ADR-0009).

Each class implements one Protocol from ``app.repositories.interfaces``
using plain in-process dictionaries -- there is no I/O, so every ``async
def`` here simply returns; no sleep, no simulated latency. Storage is
process-lifetime only and is discarded when the adapter is garbage
collected; Phase 3B replaces these with PostgreSQL-backed adapters behind
the same Protocols.

Two invariants every class here must preserve:

- **Returned-object isolation.** Domain models are frozen (no attribute
  reassignment), but several carry mutable nested containers (a ``dict``,
  a ``list``). A caller must never be able to mutate stored state by
  mutating an object handed back from ``add``/``get``/``list_*``. Every
  write stores a ``model_copy(deep=True)``, and every read returns a fresh
  ``model_copy(deep=True)`` (or a new list of them) -- never an internal
  reference.
- **Sequential-only.** No operation here runs concurrently with another;
  each method fully completes its dict/log mutation before returning, so
  Phase 3B can wrap the same call sequence in a transaction or
  unit-of-work without this layer's semantics changing.
"""

from dataclasses import dataclass, field
from uuid import UUID

from app.audit.log import AuditLog
from app.repositories.errors import DuplicateIdentifierError, RecordNotFoundError
from app.repositories.interfaces import (
    AssessmentRepository,
    AuditRepository,
    EntityRepository,
    EvidenceRepository,
    ObservedEventRepository,
    ReviewRepository,
)
from app.schemas.assessment import Assessment
from app.schemas.audit import AuditEvent
from app.schemas.entities import SyntheticEntity
from app.schemas.evidence import EvidenceItem
from app.schemas.records import ObservedEvent
from app.schemas.review import HumanReview


class InMemoryObservedEventRepository:
    """In-memory ``ObservedEventRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour)."""

    def __init__(self) -> None:
        self._events: dict[UUID, ObservedEvent] = {}

    async def add(self, event: ObservedEvent) -> None:
        if event.event_id in self._events:
            raise DuplicateIdentifierError(f"ObservedEvent {event.event_id} already exists.")
        self._events[event.event_id] = event.model_copy(deep=True)

    async def get(self, event_id: UUID) -> ObservedEvent:
        try:
            stored = self._events[event_id]
        except KeyError:
            raise RecordNotFoundError(f"ObservedEvent {event_id} not found.") from None
        return stored.model_copy(deep=True)


class InMemoryEvidenceRepository:
    """In-memory ``EvidenceRepository`` (see that Protocol's docstring for
    the behaviour contract this must honour)."""

    def __init__(self) -> None:
        self._items: dict[UUID, EvidenceItem] = {}

    async def add(self, item: EvidenceItem) -> None:
        if item.evidence_id in self._items:
            raise DuplicateIdentifierError(f"EvidenceItem {item.evidence_id} already exists.")
        self._items[item.evidence_id] = item.model_copy(deep=True)

    async def list_for_event(self, event_id: UUID) -> list[EvidenceItem]:
        matches = [item for item in self._items.values() if item.observed_event_id == event_id]
        matches.sort(key=lambda item: (item.collected_at, item.evidence_id))
        return [item.model_copy(deep=True) for item in matches]


class InMemoryEntityRepository:
    """In-memory ``EntityRepository`` (see that Protocol's docstring for
    the behaviour contract this must honour)."""

    def __init__(self) -> None:
        self._entities: dict[UUID, SyntheticEntity] = {}

    async def add(self, entity: SyntheticEntity) -> None:
        if entity.entity_id in self._entities:
            raise DuplicateIdentifierError(f"SyntheticEntity {entity.entity_id} already exists.")
        self._entities[entity.entity_id] = entity.model_copy(deep=True)

    async def get(self, entity_id: UUID) -> SyntheticEntity:
        try:
            stored = self._entities[entity_id]
        except KeyError:
            raise RecordNotFoundError(f"SyntheticEntity {entity_id} not found.") from None
        return stored.model_copy(deep=True)

    async def list_by_ids(self, entity_ids: list[UUID]) -> list[SyntheticEntity]:
        # Unresolvable ids are skipped, not raised on -- see the Protocol
        # docstring: the domain reports them as information gaps.
        return [
            self._entities[entity_id].model_copy(deep=True)
            for entity_id in entity_ids
            if entity_id in self._entities
        ]


class InMemoryAssessmentRepository:
    """In-memory ``AssessmentRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour)."""

    def __init__(self) -> None:
        self._assessments: dict[UUID, Assessment] = {}

    async def add(self, assessment: Assessment) -> None:
        if assessment.assessment_id in self._assessments:
            raise DuplicateIdentifierError(
                f"Assessment {assessment.assessment_id} already exists."
            )
        self._assessments[assessment.assessment_id] = assessment.model_copy(deep=True)

    async def get(self, assessment_id: UUID) -> Assessment:
        try:
            stored = self._assessments[assessment_id]
        except KeyError:
            raise RecordNotFoundError(f"Assessment {assessment_id} not found.") from None
        return stored.model_copy(deep=True)

    async def list(self) -> list[Assessment]:
        ordered = sorted(
            self._assessments.values(), key=lambda item: (item.generated_at, item.assessment_id)
        )
        return [item.model_copy(deep=True) for item in ordered]


class InMemoryReviewRepository:
    """In-memory ``ReviewRepository`` (see that Protocol's docstring for
    the behaviour contract this must honour)."""

    def __init__(self) -> None:
        self._reviews: dict[UUID, HumanReview] = {}

    async def add(self, review: HumanReview) -> None:
        if review.review_id in self._reviews:
            raise DuplicateIdentifierError(f"HumanReview {review.review_id} already exists.")
        self._reviews[review.review_id] = review.model_copy(deep=True)

    async def list_for_assessment(self, assessment_id: UUID) -> list[HumanReview]:
        matches = [
            review for review in self._reviews.values() if review.assessment_id == assessment_id
        ]
        matches.sort(key=lambda review: (review.reviewed_at, review.review_id))
        return [review.model_copy(deep=True) for review in matches]


class InMemoryAuditRepository:
    """In-memory ``AuditRepository`` (see that Protocol's docstring for the
    behaviour contract this must honour).

    Backed by ``app.audit.log.AuditLog``, which is itself append-only by
    construction (tuple-backed, ``appended`` always returns a new
    ``AuditLog``). This adapter never holds a raw mutable list of events,
    so append-only-ness comes from the domain type, not from adapter
    discipline alone -- there is no ``update``/``delete`` method here to
    accidentally add.
    """

    def __init__(self) -> None:
        self._log = AuditLog()

    async def append(self, event: AuditEvent) -> None:
        if any(existing.event_id == event.event_id for existing in self._log.events):
            raise DuplicateIdentifierError(f"AuditEvent {event.event_id} already exists.")
        self._log = self._log.appended(event.model_copy(deep=True))

    async def list_for_subject(self, subject_id: UUID) -> list[AuditEvent]:
        matches = [event for event in self._log.events if event.subject_id == subject_id]
        matches.sort(key=lambda event: (event.occurred_at, event.event_id))
        return [event.model_copy(deep=True) for event in matches]

    async def list_all(self) -> list[AuditEvent]:
        ordered = sorted(self._log.events, key=lambda event: (event.occurred_at, event.event_id))
        return [event.model_copy(deep=True) for event in ordered]


@dataclass(frozen=True)
class InMemoryRepositoryBundle:
    """One instance of each in-memory repository.

    Deliberately not a module-level singleton -- construct a fresh bundle
    via ``build_in_memory_repository_bundle`` per isolated unit of work
    (e.g. once per test), so no two callers can observe each other's
    writes through shared storage.
    """

    observed_events: ObservedEventRepository = field(
        default_factory=InMemoryObservedEventRepository
    )
    evidence: EvidenceRepository = field(default_factory=InMemoryEvidenceRepository)
    entities: EntityRepository = field(default_factory=InMemoryEntityRepository)
    assessments: AssessmentRepository = field(default_factory=InMemoryAssessmentRepository)
    reviews: ReviewRepository = field(default_factory=InMemoryReviewRepository)
    audit: AuditRepository = field(default_factory=InMemoryAuditRepository)


def build_in_memory_repository_bundle() -> InMemoryRepositoryBundle:
    """Construct a fresh ``InMemoryRepositoryBundle`` with independent,
    empty storage in every repository. Call this once per isolated unit of
    work rather than sharing one bundle across callers that must not see
    each other's writes."""
    return InMemoryRepositoryBundle()
