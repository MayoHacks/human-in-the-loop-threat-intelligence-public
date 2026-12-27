"""Schema-shape verification for the six Phase 4B training/model-governance
tables (ADR-0012).

``tests/db/test_migrations.py`` already exercises both new migrations
(``efc8366b9b4b``, ``d692b4727a28``) transitively (Alembic head includes
them; downgrade to base drops everything) -- this module does not
duplicate that generic upgrade/downgrade regression test. Instead it
verifies, against a real migrated database, the *specific* column/foreign-
key/index/check-constraint shape ``app.db.training_models`` documents, plus
a targeted upgrade starting from the Phase 4A revision (``9fbf1973b63c``)
rather than from an empty database.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from alembic import command
from app.db.training_models import model_artifacts, model_lifecycle_events
from tests.conftest import (
    build_test_database_url,
    create_test_database,
    drop_test_database,
    run_alembic_command,
)
from tests.db.conftest import MigratedDatabase, seed_model_manifest_chain, seed_training_run_chain

_EXPECTED_TABLES = {
    "training_runs",
    "hyperparameter_trials",
    "calibration_results",
    "model_manifests",
    "model_artifacts",
    "model_lifecycle_events",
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


async def _foreign_keys(
    connection: AsyncConnection, table_name: str, column_name: str
) -> list[tuple[str, str]]:
    rows = (
        await connection.execute(
            _FOREIGN_KEY_QUERY, {"table_name": table_name, "column_name": column_name}
        )
    ).all()
    return [(row.foreign_table_name, row.foreign_column_name) for row in rows]


async def test_all_six_training_tables_exist(migrated_database: MigratedDatabase) -> None:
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


@pytest.mark.parametrize(
    ("table_name", "column_name", "expected"),
    [
        ("training_runs", "dataset_manifest_id", ("dataset_manifests", "dataset_id")),
        ("model_manifests", "training_run_id", ("training_runs", "training_run_id")),
        ("model_manifests", "dataset_manifest_id", ("dataset_manifests", "dataset_id")),
        ("model_manifests", "evaluation_linkage", ("benchmark_runs", "benchmark_run_id")),
        ("hyperparameter_trials", "training_run_id", ("training_runs", "training_run_id")),
        ("model_artifacts", "model_id", ("model_manifests", "model_id")),
        ("calibration_results", "model_id", ("model_manifests", "model_id")),
        ("model_lifecycle_events", "model_id", ("model_manifests", "model_id")),
    ],
)
async def test_expected_foreign_key(
    migrated_database: MigratedDatabase,
    table_name: str,
    column_name: str,
    expected: tuple[str, str],
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, table_name, column_name)
    assert fks == [expected]


async def test_model_manifests_artifact_id_has_no_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "model_manifests", "artifact_id")
    assert fks == []


async def test_expected_indexes_exist(migrated_database: MigratedDatabase) -> None:
    expected_index_names = {
        "ix_training_runs_list",
        "ix_hyperparameter_trials_list_for_run",
        "ix_model_manifests_list",
        "ix_model_lifecycle_events_for_model",
        "uq_model_manifests_one_approved_per_contract",
    }
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE schemaname = 'public' AND indexname = ANY(:names)"
                ),
                {"names": list(expected_index_names)},
            )
        ).scalars().all()
    assert set(rows) == expected_index_names


async def test_one_approved_per_contract_index_is_partial_and_unique(
    migrated_database: MigratedDatabase,
) -> None:
    """Verifies the index's exact shape (partial, unique, on the right two
    columns) rather than just its name -- the behavioural guarantee tested
    via ``ApprovedModelConflictError`` in the contract/atomicity suites
    depends on this specific shape, not merely on an index existing."""
    async with migrated_database.engine.connect() as connection:
        row = (
            await connection.execute(
                text(
                    "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' "
                    "AND indexname = 'uq_model_manifests_one_approved_per_contract'"
                )
            )
        ).mappings().one()
    indexdef = row["indexdef"]
    assert "UNIQUE INDEX" in indexdef
    assert "(feature_set_version, label_definition_version)" in indexdef
    assert "approved_for_synthetic_evaluation" in indexdef


async def test_model_manifests_current_status_check_constraint_rejects_unknown_value(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        dataset_manifest_id, training_run_id = await seed_training_run_chain(connection)
        with pytest.raises(IntegrityError):
            await connection.execute(
                text(
                    """
                    INSERT INTO model_manifests (
                        model_id, training_run_id, dataset_manifest_id, dataset_checksum,
                        feature_set_version, label_definition_version, algorithm_id,
                        algorithm_version, decision_policy_version, hyperparameters,
                        calibration_method, threshold, threshold_objective,
                        threshold_candidate_sweep, abstention_config, artifact_id,
                        artifact_format, artifact_checksum, evaluation_linkage, model_card,
                        created_at, created_by, disclosure, current_status, state_version,
                        updated_at
                    ) VALUES (
                        :model_id, :training_run_id, :dataset_manifest_id, 'checksum',
                        'fv', 'lv', 'logistic_regression', 'v1', 'v1', '{}', 'none', 0.5,
                        'max_f1', '[]', '{}', :artifact_id, 'logreg_json_v1', 'checksum',
                        NULL, '{}', :created_at, 'tester', 'disclosure',
                        'deployed_to_production', 0, :created_at
                    )
                    """
                ),
                {
                    "model_id": uuid4(),
                    "training_run_id": training_run_id,
                    "dataset_manifest_id": dataset_manifest_id,
                    "artifact_id": uuid4(),
                    "created_at": datetime(2026, 1, 1, tzinfo=UTC),
                },
            )


async def test_model_lifecycle_events_new_state_check_constraint_rejects_unknown_value(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        model_id = await seed_model_manifest_chain(connection)
        with pytest.raises(IntegrityError):
            await connection.execute(
                text(
                    """
                    INSERT INTO model_lifecycle_events (
                        event_id, model_id, previous_state, new_state, occurred_at, actor,
                        actor_type, rationale, state_version, lifecycle_schema_version
                    ) VALUES (
                        :event_id, :model_id, NULL, 'deployed_to_production', :occurred_at,
                        'tester', 'service', 'bad', 0, 'lifecycle-v1'
                    )
                    """
                ),
                {
                    "event_id": uuid4(),
                    "model_id": model_id,
                    "occurred_at": datetime(2026, 1, 1, tzinfo=UTC),
                },
            )


async def test_model_lifecycle_events_duplicate_state_version_for_model_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    """Belt-and-suspenders DB-level guard against a lifecycle version gap
    or conflicting transition, beyond the application-level optimistic-
    concurrency check exercised in ``test_training_repositories.py``."""
    created_at = datetime(2026, 1, 1, tzinfo=UTC)
    async with migrated_database.engine.connect() as connection:
        model_id = await seed_model_manifest_chain(connection)
        await connection.execute(
            insert(model_lifecycle_events).values(
                event_id=uuid4(),
                model_id=model_id,
                previous_state=None,
                new_state="trained",
                occurred_at=created_at,
                actor="tester",
                actor_type="service",
                rationale="initial",
                state_version=0,
                lifecycle_schema_version="lifecycle-v1",
            )
        )

        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(model_lifecycle_events).values(
                    event_id=uuid4(),
                    model_id=model_id,
                    previous_state="trained",
                    new_state="evaluated",
                    occurred_at=created_at,
                    actor="tester",
                    actor_type="service",
                    rationale="duplicate version",
                    state_version=0,  # already used for this model_id
                    lifecycle_schema_version="lifecycle-v1",
                )
            )


async def test_model_artifacts_duplicate_model_id_rejected_at_db_level(
    migrated_database: MigratedDatabase,
) -> None:
    created_at = datetime(2026, 1, 1, tzinfo=UTC)
    async with migrated_database.engine.connect() as connection:
        model_id = await seed_model_manifest_chain(connection)
        await connection.execute(
            insert(model_artifacts).values(
                artifact_id=uuid4(),
                model_id=model_id,
                format="logreg_json_v1",
                relative_path="a/model.json",
                checksum="checksum",
                size_bytes=1,
                created_at=created_at,
            )
        )
        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(model_artifacts).values(
                    artifact_id=uuid4(),
                    model_id=model_id,
                    format="logreg_json_v1",
                    relative_path="b/model.json",
                    checksum="checksum",
                    size_bytes=1,
                    created_at=created_at,
                )
            )


async def test_upgrade_from_phase_4a_revision_to_head(postgres_admin_url: str) -> None:
    """Starts a fresh database at exactly the Phase 4A revision
    (``9fbf1973b63c``), then upgrades to head -- verifying the two new
    Phase 4B migrations apply cleanly on top of that specific prior state,
    not just on top of an empty database."""
    db_name = await create_test_database(postgres_admin_url)
    db_url = build_test_database_url(postgres_admin_url, db_name)
    try:
        await run_alembic_command(db_url, lambda cfg: command.upgrade(cfg, "9fbf1973b63c"))
        await run_alembic_command(db_url, lambda cfg: command.upgrade(cfg, "head"))

        engine = create_async_engine(db_url)
        try:
            async with engine.connect() as connection:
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
        finally:
            await engine.dispose()
    finally:
        await drop_test_database(postgres_admin_url, db_name)
