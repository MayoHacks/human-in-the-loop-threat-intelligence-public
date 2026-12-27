"""Schema-shape verification for the Phase 4A evaluation-record tables
(ADR-0011).

``tests/db/test_migrations.py`` already exercises the
``9fbf1973b63c_evaluation_dataset_and_benchmark_tables`` migration
transitively (Alembic head includes it; downgrade to base drops it) -- this
module does not duplicate that generic upgrade/downgrade regression test.
Instead it verifies, against a real migrated database, the *specific*
column/foreign-key/index shape ``app.db.evaluation_models`` documents: all
four tables exist, the three real foreign keys land on the right parent
table/column, ``predictions.scenario_id`` deliberately has none, the two
named indexes exist on their documented columns, and a foreign-key
violation is genuinely rejected by Postgres at INSERT time (not just
present in the schema's metadata).
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.evaluation_models import benchmark_runs
from tests.db.conftest import MigratedDatabase

_EXPECTED_TABLES = {"dataset_manifests", "benchmark_runs", "metric_results", "predictions"}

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


async def _foreign_keys(
    connection: AsyncConnection, table_name: str, column_name: str
) -> list[tuple[str, str]]:
    rows = (
        await connection.execute(
            _FOREIGN_KEY_QUERY, {"table_name": table_name, "column_name": column_name}
        )
    ).all()
    return [(row.foreign_table_name, row.foreign_column_name) for row in rows]


async def test_all_four_evaluation_tables_exist(migrated_database: MigratedDatabase) -> None:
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


async def test_benchmark_runs_dataset_manifest_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "benchmark_runs", "dataset_manifest_id")
    assert fks == [("dataset_manifests", "dataset_id")]


async def test_metric_results_benchmark_run_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "metric_results", "benchmark_run_id")
    assert fks == [("benchmark_runs", "benchmark_run_id")]


async def test_predictions_benchmark_run_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "predictions", "benchmark_run_id")
    assert fks == [("benchmark_runs", "benchmark_run_id")]


async def test_predictions_scenario_id_has_no_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "predictions", "scenario_id")
    assert fks == []


async def test_expected_indexes_exist_on_expected_columns(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' AND indexname = ANY(:names)"
                ),
                {"names": ["ix_metric_results_list_for_run", "ix_predictions_list_for_run"]},
            )
        ).all()
    by_name = {row.indexname: row.indexdef for row in rows}
    assert set(by_name) == {"ix_metric_results_list_for_run", "ix_predictions_list_for_run"}
    assert "(benchmark_run_id, subgroup)" in by_name["ix_metric_results_list_for_run"]
    assert "(benchmark_run_id, scenario_id)" in by_name["ix_predictions_list_for_run"]


async def test_benchmark_run_with_unknown_dataset_manifest_id_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(benchmark_runs).values(
                    benchmark_run_id=uuid4(),
                    dataset_manifest_id=uuid4(),  # does not exist in dataset_manifests
                    predictor_name="test-predictor",
                    predictor_version="test-1",
                    status="completed",
                    config={},
                    environment={},
                    warnings=[],
                    disclosure="disclosure",
                    created_at=datetime(2025, 6, 1, tzinfo=UTC),
                )
            )
