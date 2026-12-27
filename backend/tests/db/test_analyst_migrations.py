"""Schema-shape verification for the Phase 6 Task 6D
``generation_attempts``/``analyst_outputs``/``analyst_narrative_segments``/
``verification_results``/``verification_checks`` tables (ADR-0014 D11).

``tests/db/test_migrations.py`` already exercises the ``e5a9c2d7f104``
migration transitively (Alembic head includes it; downgrade to base drops
it) -- this module does not duplicate that generic upgrade/downgrade
regression test. Instead it verifies, against a real migrated database, the
*specific* column/foreign-key/index/unique-constraint/check-constraint
shape ``app.db.analyst_models`` documents (including every deliberately
*absent* foreign key), that a foreign-key violation is genuinely rejected
by Postgres at INSERT time for every declared foreign key, and that both of
Task 6D's own added unique constraints (plus ``verification_checks``'
``(verification_id, check_id)`` uniqueness) are genuinely enforced.

Each FK/unique-violation test uses a nested SAVEPOINT
(``session.begin_nested()``) so an expected, caught ``IntegrityError`` rolls
back only that one failing statement -- the shared valid parent chain seeded
once per test (via ``tests.fixtures.analyst.db_seed.seed_human_review_packet``,
which itself uses real repository ``add``/``add_many``/
``add_complete_aggregate`` calls, mirroring
``tests/db/test_claims_migrations.py``'s established seeding convention)
stays intact for the rest of that same test.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.analyst_models import (
    analyst_narrative_segments,
    analyst_outputs,
    generation_attempts,
    verification_checks,
    verification_results,
)
from app.schemas.provenance import Provenance
from tests.db.conftest import MigratedDatabase
from tests.fixtures.analyst.db_seed import seed_human_review_packet

_EXPECTED_TABLES = {
    "generation_attempts",
    "analyst_outputs",
    "analyst_narrative_segments",
    "verification_results",
    "verification_checks",
}

_FOREIGN_KEY_QUERY = text(
    """
    SELECT ccu.table_name AS foreign_table_name, ccu.column_name AS foreign_column_name
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
      ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
    JOIN information_schema.constraint_column_usage ccu
      ON ccu.constraint_name = tc.constraint_name AND ccu.table_schema = tc.table_schema
    WHERE tc.constraint_type = 'FOREIGN KEY'
      AND tc.table_schema = 'public'
      AND tc.table_name = :table_name
      AND kcu.column_name = :column_name
    """
)

_TIME = datetime(2026, 1, 1, tzinfo=UTC)


async def _foreign_keys(
    connection: AsyncConnection, table_name: str, column_name: str
) -> list[tuple[str, str]]:
    rows = (
        await connection.execute(
            _FOREIGN_KEY_QUERY, {"table_name": table_name, "column_name": column_name}
        )
    ).all()
    return [(row.foreign_table_name, row.foreign_column_name) for row in rows]


def _provenance() -> Provenance:
    return Provenance(source_system="test", source_id="test-1", retrieved_or_ingested_at=_TIME)


def _attempt_row(packet_id: object, **overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "attempt_id": uuid4(),
        "human_review_packet_id": packet_id,
        "provider_id": "deterministic",
        "provider_adapter_version": "v1",
        "provider_model_id": "deterministic-template-v1",
        "prompt_id": "analyst_v1",
        "prompt_version": "1.0",
        "context_builder_version": "context-builder-v1",
        "input_context_hash": "fixture-hash",
        "status": "succeeded",
        "failure_category": None,
        "failure_detail": None,
        "provider_request_id": None,
        "token_usage_prompt": None,
        "token_usage_completion": None,
        "latency_ms": None,
        "analyst_output_id": None,
        "verification_id": None,
        "is_synthetic": True,
        "provenance": _provenance().model_dump(mode="json"),
        "created_at": _TIME,
        "disclosure": "Fixture disclosure.",
        "checksum": "0" * 64,
    }
    row.update(overrides)
    return row


def _output_row(packet_id: object, attempt_id: object, **overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "output_id": uuid4(),
        "schema_version": "1.0",
        "human_review_packet_id": packet_id,
        "attempt_id": attempt_id,
        "should_abstain": False,
        "abstention_reason_codes": [],
        "uncertainty_lower": None,
        "uncertainty_upper": None,
        "provider_id": "deterministic",
        "provider_adapter_version": "v1",
        "provider_model_id": "deterministic-template-v1",
        "prompt_id": "analyst_v1",
        "prompt_version": "1.0",
        "context_builder_version": "context-builder-v1",
        "generator_id": "analyst_agent",
        "generator_version": "v1",
        "input_context_hash": "fixture-hash",
        "normalized_output_hash": "fixture-normalized-hash",
        "finish_reason": None,
        "provider_request_id": None,
        "token_usage_prompt": None,
        "token_usage_completion": None,
        "token_usage_total": None,
        "latency_ms": None,
        "diagnostic_excerpt": None,
        "is_synthetic": True,
        "provenance": _provenance().model_dump(mode="json"),
        "created_at": _TIME,
        "disclosure": "Fixture disclosure.",
        "checksum": "0" * 64,
    }
    row.update(overrides)
    return row


def _segment_row(output_id: object, **overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "segment_id": uuid4(),
        "output_id": output_id,
        "sequence_index": 0,
        "segment_kind": "supporting_synthesis",
        "text": "Fixture segment text.",
        "cited_citation_ids": [],
    }
    row.update(overrides)
    return row


def _verification_result_row(analyst_output_id: object, **overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "verification_id": uuid4(),
        "analyst_output_id": analyst_output_id,
        "verifier_id": "grounding_verifier",
        "verifier_version": "grounding-verifier-v1",
        "overall_status": "passed",
        "is_synthetic": True,
        "provenance": _provenance().model_dump(mode="json"),
        "created_at": _TIME,
        "disclosure": "Fixture disclosure.",
        "checksum": "0" * 64,
    }
    row.update(overrides)
    return row


def _verification_check_row(verification_id: object, **overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "verification_check_id": uuid4(),
        "verification_id": verification_id,
        "sequence_index": 0,
        "check_id": "schema_version_supported",
        "passed": True,
        "is_deterministically_checkable": True,
        "detail": "Fixture detail.",
    }
    row.update(overrides)
    return row


async def test_all_five_analyst_tables_exist(migrated_database: MigratedDatabase) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = ANY(:names)"
                ),
                {"names": list(_EXPECTED_TABLES)},
            )
        ).scalars().all()
    assert set(rows) == _EXPECTED_TABLES


async def test_named_indexes_exist(migrated_database: MigratedDatabase) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' "
                    "AND tablename = ANY(:tables)"
                ),
                {
                    "tables": [
                        "generation_attempts",
                        "analyst_outputs",
                        "analyst_narrative_segments",
                        "verification_checks",
                    ]
                },
            )
        ).scalars().all()
    assert "ix_generation_attempts_packet_created" in rows
    assert "ix_analyst_outputs_packet_created" in rows
    assert "ix_analyst_narrative_segments_output_order" in rows
    assert "ix_verification_checks_verification_order" in rows


@pytest.mark.parametrize(
    ("table", "checksum_column"),
    [
        (generation_attempts, "checksum"),
        (analyst_outputs, "checksum"),
        (verification_results, "checksum"),
    ],
)
async def test_checksum_check_constraint_rejects_short_checksum(
    migrated_database: MigratedDatabase, table: object, checksum_column: str
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)
        if table is generation_attempts:
            row = _attempt_row(packet_id, checksum="short")
        elif table is analyst_outputs:
            attempt_row = _attempt_row(packet_id)
            await session.execute(insert(generation_attempts).values(**attempt_row))
            row = _output_row(packet_id, attempt_row["attempt_id"], checksum="short")
        else:
            attempt_row = _attempt_row(packet_id)
            await session.execute(insert(generation_attempts).values(**attempt_row))
            output_row = _output_row(packet_id, attempt_row["attempt_id"])
            await session.execute(insert(analyst_outputs).values(**output_row))
            row = _verification_result_row(output_row["output_id"], checksum="short")
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(table).values(**row))  # type: ignore[arg-type]
    finally:
        await session.close()


async def test_generation_attempts_analyst_output_id_has_no_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "generation_attempts", "analyst_output_id")
    assert fks == []


async def test_generation_attempts_verification_id_has_no_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "generation_attempts", "verification_id")
    assert fks == []


async def test_analyst_outputs_human_review_packet_id_has_no_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "analyst_outputs", "human_review_packet_id")
    assert fks == []


@pytest.mark.parametrize(
    ("table", "column", "expected_target"),
    [
        (
            generation_attempts,
            "human_review_packet_id",
            ("human_review_packets", "packet_id"),
        ),
        (analyst_outputs, "attempt_id", ("generation_attempts", "attempt_id")),
        (analyst_narrative_segments, "output_id", ("analyst_outputs", "output_id")),
        (verification_results, "analyst_output_id", ("analyst_outputs", "output_id")),
        (
            verification_checks,
            "verification_id",
            ("verification_results", "verification_id"),
        ),
    ],
)
async def test_expected_foreign_key_target(
    migrated_database: MigratedDatabase,
    table: object,
    column: str,
    expected_target: tuple[str, str],
) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                _FOREIGN_KEY_QUERY,
                {"table_name": table.name, "column_name": column},  # type: ignore[attr-defined]
            )
        ).all()
    assert [(row.foreign_table_name, row.foreign_column_name) for row in rows] == [expected_target]


async def test_live_fk_violation_generation_attempts_human_review_packet_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        row = _attempt_row(uuid4())
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(generation_attempts).values(**row))
    finally:
        await session.close()


async def test_live_fk_violation_analyst_outputs_attempt_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)
        row = _output_row(packet_id, uuid4())
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(analyst_outputs).values(**row))
    finally:
        await session.close()


async def test_live_fk_violation_analyst_narrative_segments_output_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        row = _segment_row(uuid4())
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(analyst_narrative_segments).values(**row))
    finally:
        await session.close()


async def test_live_fk_violation_verification_results_analyst_output_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        row = _verification_result_row(uuid4())
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(verification_results).values(**row))
    finally:
        await session.close()


async def test_live_fk_violation_verification_checks_verification_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        row = _verification_check_row(uuid4())
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(verification_checks).values(**row))
    finally:
        await session.close()


async def test_unique_violation_analyst_outputs_attempt_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)
        attempt_row = _attempt_row(packet_id)
        await session.execute(insert(generation_attempts).values(**attempt_row))
        first = _output_row(packet_id, attempt_row["attempt_id"])
        await session.execute(insert(analyst_outputs).values(**first))
        second = _output_row(packet_id, attempt_row["attempt_id"])
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(analyst_outputs).values(**second))
    finally:
        await session.close()


async def test_unique_violation_verification_results_analyst_output_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)
        attempt_row = _attempt_row(packet_id)
        await session.execute(insert(generation_attempts).values(**attempt_row))
        output_row = _output_row(packet_id, attempt_row["attempt_id"])
        await session.execute(insert(analyst_outputs).values(**output_row))
        first = _verification_result_row(output_row["output_id"])
        await session.execute(insert(verification_results).values(**first))
        second = _verification_result_row(output_row["output_id"])
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(verification_results).values(**second))
    finally:
        await session.close()


async def test_unique_violation_verification_checks_verification_id_check_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        packet_id = await seed_human_review_packet(session)
        attempt_row = _attempt_row(packet_id)
        await session.execute(insert(generation_attempts).values(**attempt_row))
        output_row = _output_row(packet_id, attempt_row["attempt_id"])
        await session.execute(insert(analyst_outputs).values(**output_row))
        result_row = _verification_result_row(output_row["output_id"])
        await session.execute(insert(verification_results).values(**result_row))
        first = _verification_check_row(result_row["verification_id"], sequence_index=0)
        await session.execute(insert(verification_checks).values(**first))
        second = _verification_check_row(result_row["verification_id"], sequence_index=1)
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(verification_checks).values(**second))
    finally:
        await session.close()
