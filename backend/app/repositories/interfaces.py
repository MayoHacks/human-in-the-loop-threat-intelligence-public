"""Async repository Protocols (ADR-0003 precedent, ADR-0009).

Defined before any concrete adapter exists, following the same
interfaces-before-providers pattern ADR-0003 established for
``app.scoring.interfaces.RiskModel``. Phase 3A's in-memory adapters
(``app.adapters.memory``) and Phase 3B's PostgreSQL adapters implement the
identical Protocols defined here, so callers (application services) never
depend on a specific adapter.

Every method here speaks only in the frozen domain models from
``app.schemas`` and raises only ``app.errors.DomainError`` subclasses (via
``app.repositories.errors``). No adapter-specific type -- a SQLAlchemy
``Session``, a raw dict handle -- may ever appear in one of these
signatures; doing so would dissolve the 3A/3B boundary this module exists
to enforce.

Methods are ``async def`` even though the Phase 3A in-memory adapter has no
actual I/O to await, so that adding a real database in Phase 3B never
requires changing a caller from a sync to an async call site.
"""

from typing import Protocol
from uuid import UUID

from app.schemas.assessment import Assessment
from app.schemas.audit import AuditEvent
from app.schemas.entities import SyntheticEntity
from app.schemas.evidence import EvidenceItem
from app.schemas.records import ObservedEvent
from app.schemas.review import HumanReview


class ObservedEventRepository(Protocol):
    """Stores validated ObservedEvent records, addressed by ``event_id``.

    ``add`` raises ``DuplicateIdentifierError`` if ``event.event_id`` is
    already present. ``get`` raises ``RecordNotFoundError`` if no event
    with the given id exists.
    """

    async def add(self, event: ObservedEvent) -> None: ...

    async def get(self, event_id: UUID) -> ObservedEvent: ...


class EvidenceRepository(Protocol):
    """Stores EvidenceItem records, queried by the event they support.

    ``add`` raises ``DuplicateIdentifierError`` if
    ``item.evidence_id`` is already present. ``list_for_event`` returns
    every item whose ``observed_event_id`` matches ``event_id``, ordered
    by ``(collected_at, evidence_id)`` -- the explicit total order every
    adapter must produce, never insertion or adapter-native order. An
    ``event_id`` with no matching evidence returns an empty list; this is
    a query by foreign key, not a lookup by primary identifier, so it
    never raises ``RecordNotFoundError``.
    """

    async def add(self, item: EvidenceItem) -> None: ...

    async def list_for_event(self, event_id: UUID) -> list[EvidenceItem]: ...


class EntityRepository(Protocol):
    """Stores SyntheticEntity records, addressed by ``entity_id``.

    ``add`` raises ``DuplicateIdentifierError`` if ``entity.entity_id`` is
    already present. ``get`` raises ``RecordNotFoundError`` if no entity
    with the given id exists.

    ``list_by_ids`` returns the entities that exist, in the same order as
    the requested ``entity_ids``, and silently SKIPS ids with no matching
    entity -- it never raises ``RecordNotFoundError``. This deliberately
    mirrors ``app.scoring.rules._resolve_entities``, which drops
    unresolvable ids so that ``_information_gaps`` can report each one as
    "Entity <id> referenced by the event could not be resolved."
    Raising here instead would fail the whole request and destroy that
    Phase 2 behaviour (see
    ``tests/unit/scoring/test_rules_information_gaps.py``): an
    unresolvable entity reference is a documented information gap in an
    otherwise valid assessment, not an error.
    """

    async def add(self, entity: SyntheticEntity) -> None: ...

    async def get(self, entity_id: UUID) -> SyntheticEntity: ...

    async def list_by_ids(self, entity_ids: list[UUID]) -> list[SyntheticEntity]: ...


class AssessmentRepository(Protocol):
    """Stores Assessment records, addressed by ``assessment_id``.

    ``add`` raises ``DuplicateIdentifierError`` if
    ``assessment.assessment_id`` is already present. ``get`` raises
    ``RecordNotFoundError`` if no assessment with the given id exists.
    ``list`` returns every stored assessment ordered by
    ``(generated_at, assessment_id)`` -- the explicit total order every
    adapter must produce, never insertion or adapter-native order.
    """

    async def add(self, assessment: Assessment) -> None: ...

    async def get(self, assessment_id: UUID) -> Assessment: ...

    async def list(self) -> list[Assessment]: ...


class ReviewRepository(Protocol):
    """Stores HumanReview records, queried by the assessment they review.

    ``add`` raises ``DuplicateIdentifierError`` if ``review.review_id`` is
    already present. ``list_for_assessment`` returns every review whose
    ``assessment_id`` matches, ordered by ``(reviewed_at, review_id)`` --
    the explicit total order every adapter must produce, never insertion
    or adapter-native order. An ``assessment_id`` with no matching reviews
    returns an empty list; this is a query by foreign key, not a lookup by
    primary identifier, so it never raises ``RecordNotFoundError``. The
    PostgreSQL backend may additionally raise ``TerminalReviewConflictError``
    (ADR-0017 D2) if a concurrent caller already committed a terminal
    (APPROVED/MODIFIED/REJECTED) review for the same ``assessment_id``
    first -- the in-memory backend has no real concurrency and cannot
    raise this.
    """

    async def add(self, review: HumanReview) -> None: ...

    async def list_for_assessment(self, assessment_id: UUID) -> list[HumanReview]: ...


class AuditRepository(Protocol):
    """Append-only store of AuditEvent records (ADR-0004).

    Exposes an append path and two read paths only. There is deliberately
    no update, delete, or replace method on this interface -- corrections
    to the record are made by appending a new AuditEvent, never by
    mutating or removing an existing one. Do not add such a method to any
    implementation of this Protocol.

    ``append`` raises ``DuplicateIdentifierError`` if ``event.event_id``
    is already present. ``list_for_subject`` and ``list_all`` are ordered
    by ``(occurred_at, event_id)`` -- the explicit total order every
    adapter must produce, never insertion or adapter-native order. A
    ``subject_id`` with no matching events returns an empty list from
    ``list_for_subject``; this is a query by foreign key, not a lookup by
    primary identifier, so it never raises ``RecordNotFoundError``.
    """

    async def append(self, event: AuditEvent) -> None: ...

    async def list_for_subject(self, subject_id: UUID) -> list[AuditEvent]: ...

    async def list_all(self) -> list[AuditEvent]: ...
