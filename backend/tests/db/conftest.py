"""Per-test fixtures for the Postgres-only test package (Phase 3B; ADR-0009).

Unlike ``backend/tests/contract/conftest.py``'s pooled ``postgres``
parametrization (which pre-provisions several databases up front so one
test can call ``bundle_factory()`` more than once), every test in this
package needs exactly one freshly created, freshly migrated database of
its own -- so there is no pool here, just one ``provision_test_database``
call per test via the shared ``postgres_admin_url`` fixture in
``backend/tests/conftest.py``.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession, async_sessionmaker

from app.adapters.postgres.evaluation_mappers import dataset_manifest_to_row
from app.db.engine import build_async_engine, build_session_factory
from app.db.evaluation_models import dataset_manifests
from app.db.training_models import model_manifests, training_runs
from tests.conftest import ProvisionedDatabase, drop_test_database, provision_test_database
from tests.unit.evaluation.factories import make_manifest


@dataclass(frozen=True)
class MigratedDatabase:
    """One freshly created, Alembic-migrated per-test database, plus a
    ready-to-use engine/session factory pointed at it."""

    database: ProvisionedDatabase
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]


@pytest.fixture
async def migrated_database(postgres_admin_url: str) -> AsyncIterator[MigratedDatabase]:
    """Provisions one uniquely-named database, migrated to Alembic head, for
    exactly one test -- dropped in teardown regardless of test outcome."""
    database = await provision_test_database(postgres_admin_url)
    engine = build_async_engine(database.url)
    try:
        yield MigratedDatabase(
            database=database,
            engine=engine,
            session_factory=build_session_factory(engine),
        )
    finally:
        await engine.dispose()
        await drop_test_database(postgres_admin_url, database.name)


async def seed_training_run_chain(connection: AsyncConnection) -> tuple[UUID, UUID]:
    """Inserts a valid ``dataset_manifests`` row and a valid ``training_runs``
    row referencing it via ``connection`` (not committed here -- the caller
    commits), for tests that need real foreign-key parents to insert a raw
    ``model_manifests`` row against (``model_manifests.training_run_id``/
    ``.dataset_manifest_id`` are real, NOT NULL foreign keys).

    Returns ``(dataset_manifest_id, training_run_id)``.
    """
    manifest = make_manifest(scenario_count=20)
    await connection.execute(insert(dataset_manifests).values(**dataset_manifest_to_row(manifest)))

    training_run_id = uuid4()
    created_at = datetime(2026, 1, 1, tzinfo=UTC)
    await connection.execute(
        insert(training_runs).values(
            training_run_id=training_run_id,
            dataset_manifest_id=manifest.dataset_id,
            feature_set_version="fv",
            label_definition_version="lv",
            algorithm_id="logistic_regression",
            algorithm_version="v1",
            training_config_version="v1",
            training_config={},
            seed=0,
            validation_subsplit_counts={},
            preprocessing_spec={},
            selected_hyperparameters={},
            coef=[],
            intercept=0.0,
            warnings=[],
            environment={},
            disclosure="disclosure",
            created_at=created_at,
        )
    )
    return manifest.dataset_id, training_run_id


async def seed_model_manifest_chain(connection: AsyncConnection) -> UUID:
    """Inserts a full valid FK chain (``dataset_manifests`` ->
    ``training_runs`` -> ``model_manifests``) via ``connection`` (not
    committed here -- the caller commits), for tests that need a real
    ``model_manifests`` parent to insert a raw ``model_lifecycle_events``/
    ``model_artifacts``/``calibration_results`` row against.

    Returns the new ``model_id``.
    """
    dataset_manifest_id, training_run_id = await seed_training_run_chain(connection)
    model_id = uuid4()
    created_at = datetime(2026, 1, 1, tzinfo=UTC)
    await connection.execute(
        insert(model_manifests).values(
            model_id=model_id,
            training_run_id=training_run_id,
            dataset_manifest_id=dataset_manifest_id,
            dataset_checksum="checksum",
            feature_set_version="fv",
            label_definition_version="lv",
            algorithm_id="logistic_regression",
            algorithm_version="v1",
            decision_policy_version="v1",
            hyperparameters={},
            calibration_method="none",
            threshold=0.5,
            threshold_objective="max_f1",
            threshold_candidate_sweep=[],
            abstention_config={},
            artifact_id=uuid4(),
            artifact_format="logreg_json_v1",
            artifact_checksum="checksum",
            evaluation_linkage=None,
            model_card={},
            created_at=created_at,
            created_by="tester",
            disclosure="disclosure",
            current_status="trained",
            state_version=0,
            updated_at=created_at,
        )
    )
    return model_id
