"""Schema-shape verification for the Task 5A-4A explanation tables
(ADR-0013).

``tests/db/test_migrations.py`` already exercises the
``a1c2e4f5b6d7_explanation_tables`` migration transitively (Alembic head
includes it; downgrade to base drops it) -- this module does not duplicate
that generic upgrade/downgrade regression test. Instead it verifies,
against a real migrated database, the *specific* column/foreign-key/index/
check-constraint shape ``app.db.explanation_models`` documents, and that a
foreign-key/check-constraint violation is genuinely rejected by Postgres at
INSERT time (not just present in the schema's metadata).
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import insert, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.explanation_models import explanation_runs, feature_contribution_records
from app.db.training_models import model_manifests
from tests.db.conftest import MigratedDatabase, seed_model_manifest_chain

_EXPECTED_TABLES = {
    "explanation_runs",
    "feature_contribution_records",
    "rule_explanation_components",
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

_OCCURRED_AT = datetime(2026, 1, 1, tzinfo=UTC)


async def _foreign_keys(
    connection: AsyncConnection, table_name: str, column_name: str
) -> list[tuple[str, str]]:
    rows = (
        await connection.execute(
            _FOREIGN_KEY_QUERY, {"table_name": table_name, "column_name": column_name}
        )
    ).all()
    return [(row.foreign_table_name, row.foreign_column_name) for row in rows]


def _explanation_run_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "explanation_id": uuid4(),
        "schema_version": "explanation-packet-v1",
        "explanation_kind": "deterministic_rules",
        "explanation_generator_id": "test-generator",
        "explanation_generator_version": "1.0.0",
        "dataset_snapshot_id": None,
        "scenario_id": None,
        "assessment_id": None,
        "model_id": None,
        "model_version": None,
        "training_run_id": None,
        "ruleset_id": "deterministic-rules-baseline",
        "ruleset_version": "v1",
        "retrieval_run_id": None,
        "evidence_bundle_id": None,
        "raw_probability": None,
        "calibrated_probability": None,
        "threshold": None,
        "calibration_present": None,
        "uncertainty_lower": None,
        "uncertainty_upper": None,
        "should_abstain": False,
        "abstention_reason_codes": [],
        "abstention_rationale": None,
        "warnings": [],
        "provenance": {
            "source_system": "test",
            "source_id": "test-1",
            "retrieved_or_ingested_at": _OCCURRED_AT.isoformat(),
            "transformation_chain": [],
            "is_synthetic": True,
            "origin_type": "ingested_source",
            "generation_metadata": None,
        },
        "created_at": _OCCURRED_AT,
        "disclosure": "Fixture disclosure.",
        "checksum": "0" * 64,
    }
    row.update(overrides)
    return row


async def test_all_three_explanation_tables_exist(migrated_database: MigratedDatabase) -> None:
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


async def test_explanation_runs_assessment_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "explanation_runs", "assessment_id")
    assert fks == [("assessments", "assessment_id")]


async def test_explanation_runs_model_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "explanation_runs", "model_id")
    assert fks == [("model_manifests", "model_id")]


async def test_explanation_runs_training_run_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "explanation_runs", "training_run_id")
    assert fks == [("training_runs", "training_run_id")]


async def test_explanation_runs_dataset_snapshot_id_has_no_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "explanation_runs", "dataset_snapshot_id")
    assert fks == []


async def test_explanation_runs_retrieval_run_id_has_no_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "explanation_runs", "retrieval_run_id")
    assert fks == []


async def test_feature_contribution_records_explanation_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "feature_contribution_records", "explanation_id")
    assert fks == [("explanation_runs", "explanation_id")]


async def test_rule_explanation_components_explanation_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "rule_explanation_components", "explanation_id")
    assert fks == [("explanation_runs", "explanation_id")]


async def test_named_indexes_exist(migrated_database: MigratedDatabase) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' "
                    "AND tablename = ANY(:tables)"
                ),
                {"tables": ["feature_contribution_records", "rule_explanation_components"]},
            )
        ).scalars().all()
    assert "ix_feature_contribution_records_explanation_position" in rows
    assert "ix_rule_explanation_components_explanation_order" in rows


async def test_foreign_key_violation_on_unknown_assessment_id_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        row = _explanation_run_row(assessment_id=uuid4())
        with pytest.raises(IntegrityError):
            await connection.execute(insert(explanation_runs).values(**row))
        await connection.rollback()


async def test_foreign_key_violation_on_unknown_explanation_id_for_feature_contribution_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(feature_contribution_records).values(
                    feature_contribution_id=uuid4(),
                    explanation_id=uuid4(),
                    feature_position=0,
                    feature_name="feature_a",
                    feature_set_version="v1",
                    raw_value=1.0,
                    preprocessed_value=1.0,
                    coefficient=0.5,
                    contribution=0.5,
                )
            )
        await connection.rollback()


async def test_check_constraint_rejects_neither_pair_populated(
    migrated_database: MigratedDatabase,
) -> None:
    """Live PostgreSQL ``CHECK``-violation test proving the database-level
    backstop independently rejects the pairing invariant at INSERT time
    (``IntegrityError``, not just schema-metadata presence)."""
    async with migrated_database.engine.connect() as connection:
        row = _explanation_run_row(
            explanation_kind="deterministic_rules",
            assessment_id=None,
            ruleset_id=None,
            ruleset_version=None,
        )
        with pytest.raises(IntegrityError):
            await connection.execute(insert(explanation_runs).values(**row))
        await connection.rollback()


async def test_check_constraint_rejects_both_pairs_populated(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        model_id = await seed_model_manifest_chain(connection)
        manifest_row = (
            await connection.execute(
                select(model_manifests.c.training_run_id).where(
                    model_manifests.c.model_id == model_id
                )
            )
        ).one()
        row = _explanation_run_row(
            explanation_kind="logistic_regression",
            assessment_id=uuid4(),
            model_id=model_id,
            model_version="v1",
            training_run_id=manifest_row.training_run_id,
            ruleset_id="deterministic-rules-baseline",
            ruleset_version="v1",
        )
        with pytest.raises(IntegrityError):
            await connection.execute(insert(explanation_runs).values(**row))
        await connection.rollback()


async def test_check_constraint_accepts_logistic_pairing(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        model_id = await seed_model_manifest_chain(connection)
        manifest_row = (
            await connection.execute(
                select(model_manifests.c.training_run_id).where(
                    model_manifests.c.model_id == model_id
                )
            )
        ).one()
        row = _explanation_run_row(
            explanation_kind="logistic_regression",
            assessment_id=None,
            model_id=model_id,
            model_version="v1",
            training_run_id=manifest_row.training_run_id,
            ruleset_id=None,
            ruleset_version=None,
        )
        await connection.execute(insert(explanation_runs).values(**row))
        await connection.commit()
