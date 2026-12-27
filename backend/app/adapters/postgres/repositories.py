"""PostgreSQL-backed repository adapters (Phase 3B; ADR-0009).

Each class implements one Protocol from ``app.repositories.interfaces`` --
see that module's docstrings for the full behaviour contract (ordering
rules, which methods raise ``RecordNotFoundError``/``DuplicateIdentifierError``
versus return an empty list, ``EntityRepository.list_by_ids``'s
skip-unresolvable-ids behaviour) -- this module only supplies the Postgres
mechanics for that already-documented contract, never re-deriving it.

Every instance is constructed around one shared ``AsyncSession``. No method
here ever calls ``session.commit()`` or ``session.rollback()``: that is
exclusively ``app.adapters.postgres.unit_of_work.PostgresUnitOfWork``'s
responsibility, so a request-scoped transaction can span the multiple
sequential repository calls each application service in
``app.services.assessments``/``app.services.reviews`` already makes,
without those services changing shape.

Postgres Core statements execute (and, for a unique-constraint violation,
raise) immediately at ``session.execute(...)`` time -- there is no ORM
unit-of-work-style deferred flush to trigger separately.
"""

from uuid import UUID

from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.postgres.errors import translate_unique_violation
from app.adapters.postgres.mappers import (
    assessment_to_row,
    audit_event_to_row,
    entity_to_row,
    evidence_item_to_row,
    human_review_to_row,
    observed_event_to_row,
    row_to_assessment,
    row_to_audit_event,
    row_to_entity,
    row_to_evidence_item,
    row_to_human_review,
    row_to_observed_event,
)
from app.db.models import (
    assessments,
    audit_events,
    entities,
    evidence_items,
    human_reviews,
    observed_events,
)
from app.repositories.errors import (
    DuplicateIdentifierError,
    RecordNotFoundError,
    TerminalReviewConflictError,
)
from app.schemas.assessment import Assessment
from app.schemas.audit import AuditEvent
from app.schemas.entities import SyntheticEntity
from app.schemas.evidence import EvidenceItem
from app.schemas.records import ObservedEvent
from app.schemas.review import HumanReview

# Task 9C (ADR-0017 D2): PostgresReviewRepository.add needs to distinguish
# two different unique-violation sources on the same INSERT (the primary-key
# collision vs. the new terminal-uniqueness partial index), which
# translate_unique_violation itself cannot do -- it is constraint-blind by
# design (see its own module docstring) and unconditionally raises
# DuplicateIdentifierError for any SQLSTATE 23505. Mirrors the same inline
# try/except IntegrityError shape already used by
# app.adapters.postgres.training_repositories's ModelManifestRepository for
# an identical reason.
_UNIQUE_VIOLATION_SQLSTATE = "23505"
_TERMINAL_REVIEW_UNIQUENESS_INDEX_NAME = "uq_human_reviews_one_terminal_per_assessment"


def _unique_violation_constraint_name(exc: IntegrityError) -> str | None:
    """Resolves the violated constraint/index name from a SQLAlchemy
    ``IntegrityError`` wrapping an asyncpg unique-violation.

    ``exc.orig`` is SQLAlchemy's asyncpg-dialect DBAPI-compatibility shim
    (``AsyncAdapt_asyncpg_dbapi.IntegrityError``), not the raw asyncpg
    exception -- confirmed by reading
    ``sqlalchemy.dialects.postgresql.asyncpg``'s ``_handle_exception``,
    which copies only ``sqlstate``/``pgcode`` onto that shim and raises it
    ``from`` the original ``asyncpg.exceptions.UniqueViolationError``, so
    the real ``constraint_name`` diagnostic field lives on
    ``exc.orig.__cause__``, not ``exc.orig`` directly (verified against a
    real Postgres unique-violation, not merely asyncpg's own documented
    attribute shape for a raw, unwrapped exception). Checks ``exc.orig``
    directly first, for forward-compatibility with any future SQLAlchemy
    version that starts copying this field onto the shim itself; falls
    back to ``exc.orig.__cause__``. Returns ``None`` if neither location
    has it -- callers must treat that the same as an unrecognized name,
    never assume a specific violation occurred.
    """
    name = getattr(exc.orig, "constraint_name", None)
    if name is not None:
        return str(name)
    cause = getattr(exc.orig, "__cause__", None)
    cause_name = getattr(cause, "constraint_name", None)
    return str(cause_name) if cause_name is not None else None


class PostgresObservedEventRepository:
    """Postgres ``ObservedEventRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, event: ObservedEvent) -> None:
        async with translate_unique_violation(f"ObservedEvent {event.event_id} already exists."):
            await self._session.execute(
                insert(observed_events).values(**observed_event_to_row(event))
            )

    async def get(self, event_id: UUID) -> ObservedEvent:
        stmt = select(observed_events).where(observed_events.c.event_id == event_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"ObservedEvent {event_id} not found.")
        return row_to_observed_event(row)


class PostgresEvidenceRepository:
    """Postgres ``EvidenceRepository`` (see that Protocol's docstring for
    the behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, item: EvidenceItem) -> None:
        async with translate_unique_violation(f"EvidenceItem {item.evidence_id} already exists."):
            await self._session.execute(insert(evidence_items).values(**evidence_item_to_row(item)))

    async def list_for_event(self, event_id: UUID) -> list[EvidenceItem]:
        stmt = (
            select(evidence_items)
            .where(evidence_items.c.observed_event_id == event_id)
            .order_by(evidence_items.c.collected_at, evidence_items.c.evidence_id)
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_evidence_item(row) for row in rows]


class PostgresEntityRepository:
    """Postgres ``EntityRepository`` (see that Protocol's docstring for the
    behaviour contract this must honour, including ``list_by_ids``'s
    skip-unresolvable-ids behaviour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, entity: SyntheticEntity) -> None:
        message = f"SyntheticEntity {entity.entity_id} already exists."
        async with translate_unique_violation(message):
            await self._session.execute(insert(entities).values(**entity_to_row(entity)))

    async def get(self, entity_id: UUID) -> SyntheticEntity:
        stmt = select(entities).where(entities.c.entity_id == entity_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"SyntheticEntity {entity_id} not found.")
        return row_to_entity(row)

    async def list_by_ids(self, entity_ids: list[UUID]) -> list[SyntheticEntity]:
        if not entity_ids:
            return []
        stmt = select(entities).where(entities.c.entity_id.in_(entity_ids))
        rows = (await self._session.execute(stmt)).mappings().all()
        found = {row["entity_id"]: row_to_entity(row) for row in rows}
        # Unresolvable ids are skipped, not raised on -- see the Protocol
        # docstring: the domain reports them as information gaps. Requested
        # order (and duplicates within it) is preserved by iterating
        # `entity_ids` rather than the DB's own row order.
        return [found[entity_id] for entity_id in entity_ids if entity_id in found]


class PostgresAssessmentRepository:
    """Postgres ``AssessmentRepository`` (see that Protocol's docstring for
    the behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, assessment: Assessment) -> None:
        async with translate_unique_violation(
            f"Assessment {assessment.assessment_id} already exists."
        ):
            await self._session.execute(insert(assessments).values(**assessment_to_row(assessment)))

    async def get(self, assessment_id: UUID) -> Assessment:
        stmt = select(assessments).where(assessments.c.assessment_id == assessment_id)
        row = (await self._session.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise RecordNotFoundError(f"Assessment {assessment_id} not found.")
        return row_to_assessment(row)

    async def list(self) -> list[Assessment]:
        stmt = select(assessments).order_by(
            assessments.c.generated_at, assessments.c.assessment_id
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_assessment(row) for row in rows]


class PostgresReviewRepository:
    """Postgres ``ReviewRepository`` (see that Protocol's docstring for the
    behaviour contract this must honour)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, review: HumanReview) -> None:
        try:
            await self._session.execute(
                insert(human_reviews).values(**human_review_to_row(review))
            )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) != _UNIQUE_VIOLATION_SQLSTATE:
                raise
            if _unique_violation_constraint_name(exc) == _TERMINAL_REVIEW_UNIQUENESS_INDEX_NAME:
                raise TerminalReviewConflictError(
                    f"assessment {review.assessment_id} already has a terminal "
                    "HumanReview (a concurrent completion committed first)."
                ) from exc
            raise DuplicateIdentifierError(
                f"HumanReview {review.review_id} already exists."
            ) from exc

    async def list_for_assessment(self, assessment_id: UUID) -> list[HumanReview]:
        stmt = (
            select(human_reviews)
            .where(human_reviews.c.assessment_id == assessment_id)
            .order_by(human_reviews.c.reviewed_at, human_reviews.c.review_id)
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_human_review(row) for row in rows]


class PostgresAuditRepository:
    """Postgres ``AuditRepository`` (see that Protocol's docstring for the
    behaviour contract this must honour). There is deliberately no update,
    delete, or replace method here -- only ``append`` and the two read
    paths the Protocol defines."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append(self, event: AuditEvent) -> None:
        async with translate_unique_violation(f"AuditEvent {event.event_id} already exists."):
            await self._session.execute(insert(audit_events).values(**audit_event_to_row(event)))

    async def list_for_subject(self, subject_id: UUID) -> list[AuditEvent]:
        stmt = (
            select(audit_events)
            .where(audit_events.c.subject_id == subject_id)
            .order_by(audit_events.c.occurred_at, audit_events.c.event_id)
        )
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_audit_event(row) for row in rows]

    async def list_all(self) -> list[AuditEvent]:
        stmt = select(audit_events).order_by(audit_events.c.occurred_at, audit_events.c.event_id)
        rows = (await self._session.execute(stmt)).mappings().all()
        return [row_to_audit_event(row) for row in rows]
