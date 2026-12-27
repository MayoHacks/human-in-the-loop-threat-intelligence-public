"""Non-finite-value load-boundary guard, PostgreSQL raw-statement-bypass
test (ADR-0013, Task 5A-4A, plan section L's updated Decision 3, item C).

Simulates a non-finite numeric value reaching the database by writing
directly via a raw ``INSERT`` statement -- bypassing the ORM's Python-side
``FiniteFloat`` construction-time guard entirely, the same way a Postgres
raw-statement bypass is used elsewhere in this codebase's test suite to
simulate corrupted persisted state. Verifies the load-boundary guard
(``app.adapters.postgres.retrieval_mappers._check_row_floats_finite``)
detects and rejects it via ``ChecksumIntegrityError``, never silently
returning a trusted, NaN-carrying object.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import insert, select

from app.adapters.postgres.retrieval_repositories import PostgresExplanationRepository
from app.adapters.postgres.retrieval_unit_of_work import RetrievalPostgresUnitOfWork
from app.db.explanation_models import explanation_runs, feature_contribution_records
from app.db.training_models import model_manifests
from app.repositories.errors import ChecksumIntegrityError
from tests.db.conftest import MigratedDatabase, seed_model_manifest_chain

FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _raw_explanation_run_row(
    explanation_id: object, *, raw_probability: float
) -> dict[str, object]:
    return {
        "explanation_id": explanation_id,
        "schema_version": "explanation-packet-v1",
        "explanation_kind": "logistic_regression",
        "explanation_generator_id": "test-generator",
        "explanation_generator_version": "1.0.0",
        "dataset_snapshot_id": uuid4(),
        "scenario_id": uuid4(),
        "assessment_id": None,
        "model_id": uuid4(),
        "model_version": "v1",
        "training_run_id": uuid4(),
        "ruleset_id": None,
        "ruleset_version": None,
        "retrieval_run_id": None,
        "evidence_bundle_id": None,
        "raw_probability": raw_probability,
        "calibrated_probability": 0.5,
        "threshold": 0.5,
        "calibration_present": True,
        "uncertainty_lower": None,
        "uncertainty_upper": None,
        "should_abstain": False,
        "abstention_reason_codes": [],
        "abstention_rationale": None,
        "warnings": [],
        "provenance": {
            "source_system": "test",
            "source_id": "test-1",
            "retrieved_or_ingested_at": FIXED_TIME.isoformat(),
            "transformation_chain": [],
            "is_synthetic": True,
            "origin_type": "ingested_source",
            "generation_metadata": None,
        },
        "created_at": FIXED_TIME,
        "disclosure": "Fixture disclosure.",
        # A syntactically valid-looking checksum -- irrelevant here, since
        # the non-finite-value guard runs BEFORE checksum recomputation
        # (plan section L's documented ordering).
        "checksum": "0" * 64,
    }


async def test_load_rejects_a_nan_raw_probability_written_via_raw_statement_bypass(
    migrated_database: MigratedDatabase,
) -> None:
    explanation_id = uuid4()
    # explanation_runs.model_id/training_run_id are real foreign keys, and
    # the kind-pairing CHECK constraint requires them populated for
    # explanation_kind='logistic_regression' -- so this raw-statement
    # bypass first seeds a real model/training-run chain to satisfy both,
    # isolating the non-finite-value guard as the only thing under test.
    async with migrated_database.engine.connect() as connection:
        model_id = await seed_model_manifest_chain(connection)
        manifest_row = (
            await connection.execute(
                select(model_manifests.c.training_run_id).where(
                    model_manifests.c.model_id == model_id
                )
            )
        ).one()
        await connection.commit()

    async with migrated_database.engine.connect() as connection:
        row = _raw_explanation_run_row(explanation_id, raw_probability=float("nan"))
        row["model_id"] = model_id
        row["training_run_id"] = manifest_row.training_run_id
        await connection.execute(insert(explanation_runs).values(**row))
        await connection.execute(
            insert(feature_contribution_records).values(
                feature_contribution_id=uuid4(),
                explanation_id=explanation_id,
                feature_position=0,
                feature_name="feature_a",
                feature_set_version="v1",
                raw_value=1.0,
                preprocessed_value=1.0,
                coefficient=0.5,
                contribution=0.5,
            )
        )
        await connection.commit()

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        repo = bundle.explanations
        assert isinstance(repo, PostgresExplanationRepository)
        with pytest.raises(ChecksumIntegrityError, match="non-finite"):
            await repo.get(explanation_id)
