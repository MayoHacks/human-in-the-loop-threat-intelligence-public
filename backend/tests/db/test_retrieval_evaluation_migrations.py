"""Schema-shape verification for the Task 5A-5 retrieval-evaluation tables
(ADR-0013): ``retrieval_evaluation_results``, ``retrieval_ground_truth_labels``.

``tests/db/test_migrations.py`` already exercises the
``c4a8e1f6b0d3_retrieval_evaluation_tables`` migration transitively (Alembic
head includes it; downgrade to base drops it) -- this module does not
duplicate that generic upgrade/downgrade regression test. Instead it verifies,
against a real migrated database, the *specific* column/foreign-key/index
shape ``app.db.retrieval_evaluation_models`` documents: both tables exist,
the one real foreign key (``retrieval_ground_truth_labels.evidence_chunk_id``)
lands on the right parent table/column and is genuinely rejected by Postgres
at INSERT time, the documented no-FK columns genuinely have none, and
(Decision 5, point 1) **no ``checksum`` column exists on either table** -- a
structural, not behavioral, assertion. Mirrors
``tests/db/test_retrieval_run_migrations.py``'s exact pattern.
"""

from uuid import uuid4

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.adapters.postgres.retrieval_mappers import (
    evidence_chunk_to_row,
    evidence_corpus_manifest_to_row,
    evidence_document_to_row,
    recompute_content_checksum,
    retrieval_evaluation_result_to_row,
    retrieval_ground_truth_label_to_row,
)
from app.db.evidence_corpus_models import (
    evidence_chunks,
    evidence_corpus_manifests,
    evidence_documents,
)
from app.db.retrieval_evaluation_models import (
    retrieval_evaluation_results,
    retrieval_ground_truth_labels,
)
from app.schemas.evidence_corpus import EvidenceChunk, EvidenceCorpusManifest
from tests.db.conftest import MigratedDatabase
from tests.unit.schemas.factories import (
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_retrieval_evaluation_result,
    make_retrieval_ground_truth_label,
)

_EXPECTED_TABLES = {"retrieval_evaluation_results", "retrieval_ground_truth_labels"}

_DOCUMENT_CONTENT = "Fixture evidence-document content for retrieval-evaluation migration tests."
_CHUNK_CONTENT = "Fixture chunk content for retrieval-evaluation migration tests."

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

_COLUMN_NAMES_QUERY = text(
    "SELECT column_name FROM information_schema.columns "
    "WHERE table_schema = 'public' AND table_name = :table_name"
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


async def _column_names(connection: AsyncConnection, table_name: str) -> set[str]:
    rows = (
        await connection.execute(_COLUMN_NAMES_QUERY, {"table_name": table_name})
    ).all()
    return {row.column_name for row in rows}


async def _seed_corpus_chunk(
    connection: AsyncConnection,
) -> tuple[EvidenceCorpusManifest, EvidenceChunk]:
    manifest = make_evidence_corpus_manifest()
    await connection.execute(
        insert(evidence_corpus_manifests).values(**evidence_corpus_manifest_to_row(manifest))
    )
    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        content=_DOCUMENT_CONTENT,
        content_checksum=recompute_content_checksum(_DOCUMENT_CONTENT),
    )
    await connection.execute(
        insert(evidence_documents).values(**evidence_document_to_row(document))
    )
    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        content=_CHUNK_CONTENT,
        content_checksum=recompute_content_checksum(_CHUNK_CONTENT),
    )
    await connection.execute(insert(evidence_chunks).values(**evidence_chunk_to_row(chunk)))
    return manifest, chunk


# --- table existence ---------------------------------------------------------


async def test_both_retrieval_evaluation_tables_exist(migrated_database: MigratedDatabase) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            (
                await connection.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public' AND table_name = ANY(:names)"
                    ),
                    {"names": list(_EXPECTED_TABLES)},
                )
            )
            .scalars()
            .all()
        )
    assert set(rows) == _EXPECTED_TABLES


# --- Decision 5: no checksum column on either table (structural) ------------


async def test_retrieval_evaluation_results_has_no_checksum_column(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        columns = await _column_names(connection, "retrieval_evaluation_results")
    assert "checksum" not in columns


async def test_retrieval_ground_truth_labels_has_no_checksum_column(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        columns = await _column_names(connection, "retrieval_ground_truth_labels")
    assert "checksum" not in columns


# --- real foreign key ---------------------------------------------------------


async def test_retrieval_ground_truth_labels_evidence_chunk_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(
            connection, "retrieval_ground_truth_labels", "evidence_chunk_id"
        )
    assert fks == [("evidence_chunks", "evidence_chunk_id")]


# --- documented no-FK columns --------------------------------------------------


@pytest.mark.parametrize(
    ("table_name", "column_name"),
    [
        ("retrieval_evaluation_results", "run_id"),
        ("retrieval_evaluation_results", "scenario_id"),
        ("retrieval_ground_truth_labels", "scenario_id"),
    ],
)
async def test_documented_no_fk_columns_have_no_foreign_key(
    migrated_database: MigratedDatabase, table_name: str, column_name: str
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, table_name, column_name)
    assert fks == []


# --- live-Postgres rejection: foreign key --------------------------------------


async def test_inserting_ground_truth_label_with_unknown_evidence_chunk_id_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    label = make_retrieval_ground_truth_label(evidence_chunk_id=uuid4())  # never seeded
    async with migrated_database.engine.connect() as connection:
        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(retrieval_ground_truth_labels).values(
                    **retrieval_ground_truth_label_to_row(label)
                )
            )


async def test_inserting_ground_truth_label_with_real_evidence_chunk_id_succeeds(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        _manifest, chunk = await _seed_corpus_chunk(connection)
        label = make_retrieval_ground_truth_label(
            scenario_id=chunk.scenario_id, evidence_chunk_id=chunk.evidence_chunk_id
        )
        await connection.execute(
            insert(retrieval_ground_truth_labels).values(
                **retrieval_ground_truth_label_to_row(label)
            )
        )


async def test_inserting_retrieval_evaluation_result_succeeds(
    migrated_database: MigratedDatabase,
) -> None:
    result = make_retrieval_evaluation_result()
    async with migrated_database.engine.connect() as connection:
        await connection.execute(
            insert(retrieval_evaluation_results).values(
                **retrieval_evaluation_result_to_row(result)
            )
        )


# --- live-Postgres rejection: unique constraint --------------------------------


async def test_inserting_duplicate_run_scenario_metric_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    run_id = uuid4()
    scenario_id = uuid4()
    first = make_retrieval_evaluation_result(
        run_id=run_id, scenario_id=scenario_id, metric_name="mrr"
    )
    duplicate = make_retrieval_evaluation_result(
        run_id=run_id, scenario_id=scenario_id, metric_name="mrr"
    )
    async with migrated_database.engine.connect() as connection:
        await connection.execute(
            insert(retrieval_evaluation_results).values(
                **retrieval_evaluation_result_to_row(first)
            )
        )
        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(retrieval_evaluation_results).values(
                    **retrieval_evaluation_result_to_row(duplicate)
                )
            )


# --- named index / unique / check constraints ---------------------------------


async def test_ix_retrieval_evaluation_results_run_scenario_exists_on_expected_columns(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' AND indexname = :name"
                ),
                {"name": "ix_retrieval_evaluation_results_run_scenario"},
            )
        ).all()
    assert len(rows) == 1
    assert "(run_id, scenario_id)" in rows[0].indexdef


async def test_ix_retrieval_ground_truth_labels_scenario_exists_on_expected_columns(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' AND indexname = :name"
                ),
                {"name": "ix_retrieval_ground_truth_labels_scenario"},
            )
        ).all()
    assert len(rows) == 1
    assert "(scenario_id)" in rows[0].indexdef
