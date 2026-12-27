"""Transaction-boundary atomicity for ``PostgresUnitOfWork`` (Phase 3B;
ADR-0009).

Mirrors the real shape of ``CreateAssessmentFromEvent.execute``
(``app.services.assessments``): two sequential repository writes -- add an
assessment, then append its audit event -- that a single
``PostgresUnitOfWork`` context must commit together, or not at all if an
exception is raised partway through. The in-memory adapter has no
transaction concept to test this against; this is Postgres-only.
"""

import pytest

from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.repositories.errors import RecordNotFoundError
from tests.db.conftest import MigratedDatabase
from tests.unit.schemas.factories import make_assessment, make_audit_event


class _DeliberateFailure(Exception):
    """Raised mid-use-case to simulate a failure between two sequential
    repository writes that must share one transaction."""


async def test_exception_partway_through_a_use_case_commits_nothing(
    migrated_database: MigratedDatabase,
) -> None:
    assessment = make_assessment()

    with pytest.raises(_DeliberateFailure):
        async with PostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.assessments.add(assessment)
            # In the real use case (CreateAssessmentFromEvent.execute) the
            # next call would be `await bundle.audit.append(...)` -- raising
            # here simulates a failure before that second write ever happens.
            raise _DeliberateFailure("simulated failure before the audit append")

    async with PostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(RecordNotFoundError):
            await bundle.assessments.get(assessment.assessment_id)
        assert await bundle.audit.list_all() == []


async def test_clean_exit_commits_every_write_in_the_use_case(
    migrated_database: MigratedDatabase,
) -> None:
    assessment = make_assessment()
    audit_event = make_audit_event(subject_id=assessment.assessment_id)

    async with PostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.assessments.add(assessment)
        await bundle.audit.append(audit_event)

    async with PostgresUnitOfWork(migrated_database.session_factory) as bundle:
        stored = await bundle.assessments.get(assessment.assessment_id)
        assert stored == assessment
        stored_audit = await bundle.audit.list_all()
        assert [event.event_id for event in stored_audit] == [audit_event.event_id]
