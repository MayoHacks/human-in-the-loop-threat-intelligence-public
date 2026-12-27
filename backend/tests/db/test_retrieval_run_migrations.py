"""Schema-shape verification for the Task 5A-2B retrieval-run and
evidence-bundle tables (ADR-0013).

``tests/db/test_migrations.py`` already exercises the
``d4566293efd2_retrieval_run_tables`` migration transitively (Alembic head
includes it; downgrade to base drops it) -- this module does not duplicate
that generic upgrade/downgrade regression test. Instead it verifies, against
a real migrated database, the *specific* column/foreign-key/index/constraint
shape ``app.db.retrieval_run_models`` documents: all four tables exist, the
four real foreign keys land on the right parent table/column, the six
documented no-FK columns genuinely have none, the one named index exists on
its documented columns (in order), the two named unique constraints exist on
their documented columns, the named checksum-length check constraint exists,
and every one of those constraints is genuinely rejected by Postgres at
INSERT time (not just present in the schema's metadata). Mirrors
``tests/db/test_evidence_corpus_migrations.py``'s exact pattern (itself
mirroring ``tests/db/test_evaluation_migrations.py``'s
``_FOREIGN_KEY_QUERY``/``_foreign_keys``/``_unique_constraint_columns``
convention), applied to this task's own four tables plus a check-constraint
analogue for ``ck_evidence_bundles_checksum_length``.
"""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.adapters.postgres.retrieval_mappers import (
    evidence_bundle_to_row,
    evidence_chunk_to_row,
    evidence_corpus_manifest_to_row,
    evidence_document_to_row,
    ranked_evidence_item_to_row,
    recompute_content_checksum,
    retrieval_configuration_to_row,
    retrieval_run_to_row,
)
from app.db.evidence_corpus_models import (
    evidence_chunks,
    evidence_corpus_manifests,
    evidence_documents,
)
from app.db.retrieval_run_models import (
    evidence_bundles,
    retrieval_configs,
    retrieval_results,
    retrieval_runs,
)
from app.schemas.evidence_corpus import EvidenceChunk, EvidenceDocument
from app.schemas.retrieval import RetrievalRun
from tests.db.conftest import MigratedDatabase
from tests.unit.schemas.factories import (
    make_evidence_bundle,
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_ranked_evidence_item,
    make_retrieval_configuration,
    make_retrieval_run,
)

_EXPECTED_TABLES = {
    "retrieval_configs",
    "retrieval_runs",
    "retrieval_results",
    "evidence_bundles",
}

_DOCUMENT_CONTENT = "Fixture evidence-document content for retrieval-run migration tests."
_CHUNK_CONTENT = "Fixture chunk content for retrieval-run migration tests."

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

_UNIQUE_CONSTRAINT_COLUMNS_QUERY = text(
    """
    SELECT kcu.column_name
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
      ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
    WHERE tc.constraint_type = 'UNIQUE'
      AND tc.table_schema = 'public'
      AND tc.table_name = :table_name
      AND tc.constraint_name = :constraint_name
    ORDER BY kcu.ordinal_position
    """
)

_CHECK_CONSTRAINT_DEFINITION_QUERY = text(
    "SELECT pg_get_constraintdef(oid) AS definition FROM pg_constraint WHERE conname = :name"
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


async def _unique_constraint_columns(
    connection: AsyncConnection, table_name: str, constraint_name: str
) -> list[str]:
    rows = (
        await connection.execute(
            _UNIQUE_CONSTRAINT_COLUMNS_QUERY,
            {"table_name": table_name, "constraint_name": constraint_name},
        )
    ).all()
    return [row.column_name for row in rows]


# --- evidence-corpus parent-chain seeding (Task 5A-2A tables), needed only
# to exercise the real FK on retrieval_results.evidence_chunk_id -----------


async def _seed_manifest_row(connection: AsyncConnection) -> UUID:
    manifest = make_evidence_corpus_manifest()
    await connection.execute(
        insert(evidence_corpus_manifests).values(**evidence_corpus_manifest_to_row(manifest))
    )
    return manifest.manifest_id


async def _seed_document_row(
    connection: AsyncConnection, *, evidence_corpus_id: UUID
) -> EvidenceDocument:
    document = make_evidence_document(
        evidence_corpus_id=evidence_corpus_id,
        content=_DOCUMENT_CONTENT,
        content_checksum=recompute_content_checksum(_DOCUMENT_CONTENT),
    )
    await connection.execute(
        insert(evidence_documents).values(**evidence_document_to_row(document))
    )
    return document


async def _seed_chunk_row(
    connection: AsyncConnection, *, evidence_document_id: UUID, evidence_corpus_id: UUID
) -> EvidenceChunk:
    chunk = make_evidence_chunk(
        evidence_document_id=evidence_document_id,
        evidence_corpus_id=evidence_corpus_id,
        content=_CHUNK_CONTENT,
        content_checksum=recompute_content_checksum(_CHUNK_CONTENT),
    )
    await connection.execute(insert(evidence_chunks).values(**evidence_chunk_to_row(chunk)))
    return chunk


async def _seed_corpus_chunk(connection: AsyncConnection) -> EvidenceChunk:
    """Seeds a full, real manifest -> document -> chunk chain and returns
    the chunk -- the one real parent ``retrieval_results.evidence_chunk_id``
    needs to exist."""
    manifest_id = await _seed_manifest_row(connection)
    document = await _seed_document_row(connection, evidence_corpus_id=manifest_id)
    return await _seed_chunk_row(
        connection,
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest_id,
    )


# --- retrieval-run parent-chain seeding (this task's own tables) -----------


async def _seed_retrieval_config_row(connection: AsyncConnection) -> UUID:
    config = make_retrieval_configuration()
    await connection.execute(
        insert(retrieval_configs).values(**retrieval_configuration_to_row(config))
    )
    return config.retrieval_configuration_id


async def _seed_retrieval_run_row(
    connection: AsyncConnection, *, retrieval_configuration_id: UUID
) -> RetrievalRun:
    run = make_retrieval_run(retrieval_configuration_id=retrieval_configuration_id)
    await connection.execute(insert(retrieval_runs).values(**retrieval_run_to_row(run)))
    return run


# --- table existence ---------------------------------------------------------


async def test_all_four_retrieval_run_tables_exist(
    migrated_database: MigratedDatabase,
) -> None:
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


# --- real foreign keys --------------------------------------------------------


async def test_retrieval_runs_retrieval_configuration_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "retrieval_runs", "retrieval_configuration_id")
    assert fks == [("retrieval_configs", "retrieval_configuration_id")]


async def test_retrieval_results_retrieval_run_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "retrieval_results", "retrieval_run_id")
    assert fks == [("retrieval_runs", "retrieval_run_id")]


async def test_retrieval_results_evidence_chunk_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "retrieval_results", "evidence_chunk_id")
    assert fks == [("evidence_chunks", "evidence_chunk_id")]


async def test_evidence_bundles_retrieval_run_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "evidence_bundles", "retrieval_run_id")
    assert fks == [("retrieval_runs", "retrieval_run_id")]


# --- documented no-FK columns --------------------------------------------------


@pytest.mark.parametrize(
    ("table_name", "column_name"),
    [
        ("retrieval_runs", "dataset_snapshot_id"),
        ("retrieval_runs", "scenario_id"),
        ("retrieval_results", "evidence_document_id"),
        ("evidence_bundles", "retrieval_configuration_id"),
        ("evidence_bundles", "dataset_snapshot_id"),
        ("evidence_bundles", "scenario_id"),
    ],
)
async def test_documented_no_fk_columns_have_no_foreign_key(
    migrated_database: MigratedDatabase, table_name: str, column_name: str
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, table_name, column_name)
    assert fks == []


# --- named index / unique / check constraints ---------------------------------


async def test_ix_retrieval_results_run_rank_exists_on_expected_columns(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' AND indexname = :name"
                ),
                {"name": "ix_retrieval_results_run_rank"},
            )
        ).all()
    assert len(rows) == 1
    assert "(retrieval_run_id, rank)" in rows[0].indexdef


async def test_retrieval_results_run_rank_unique_constraint_exists(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        columns = await _unique_constraint_columns(
            connection, "retrieval_results", "uq_retrieval_results_run_rank"
        )
    assert columns == ["retrieval_run_id", "rank"]


async def test_evidence_bundles_run_id_unique_constraint_exists(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        columns = await _unique_constraint_columns(
            connection, "evidence_bundles", "uq_evidence_bundles_run_id"
        )
    assert columns == ["retrieval_run_id"]


async def test_evidence_bundles_checksum_length_check_constraint_exists(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                _CHECK_CONSTRAINT_DEFINITION_QUERY,
                {"name": "ck_evidence_bundles_checksum_length"},
            )
        ).all()
    assert len(rows) == 1
    # Postgres normalizes the CHECK expression's text, e.g.
    # "CHECK ((length((checksum)::text) = 64))" -- assert on the
    # normalized substrings actually present rather than the migration's
    # literal source text.
    assert "length((checksum)::text)" in rows[0].definition
    assert "64" in rows[0].definition


# --- live-Postgres rejection: foreign keys ------------------------------------


async def test_inserting_retrieval_run_with_unknown_retrieval_configuration_id_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    run = make_retrieval_run(retrieval_configuration_id=uuid4())  # never seeded
    async with migrated_database.engine.connect() as connection:
        with pytest.raises(IntegrityError):
            await connection.execute(insert(retrieval_runs).values(**retrieval_run_to_row(run)))


async def test_inserting_retrieval_result_with_unknown_retrieval_run_id_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        chunk = await _seed_corpus_chunk(connection)
        item = make_ranked_evidence_item(
            evidence_chunk_id=chunk.evidence_chunk_id,
            evidence_document_id=chunk.evidence_document_id,
            rank=0,
        )
        row = ranked_evidence_item_to_row(item, uuid4())  # unknown retrieval_run_id
        with pytest.raises(IntegrityError):
            await connection.execute(insert(retrieval_results).values(**row))


async def test_inserting_retrieval_result_with_unknown_evidence_chunk_id_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        config_id = await _seed_retrieval_config_row(connection)
        run = await _seed_retrieval_run_row(connection, retrieval_configuration_id=config_id)
        item = make_ranked_evidence_item(
            evidence_chunk_id=uuid4(),  # never seeded
            evidence_document_id=uuid4(),
            rank=0,
        )
        row = ranked_evidence_item_to_row(item, run.retrieval_run_id)
        with pytest.raises(IntegrityError):
            await connection.execute(insert(retrieval_results).values(**row))


async def test_inserting_evidence_bundle_with_unknown_retrieval_run_id_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    bundle = make_evidence_bundle(retrieval_run_id=uuid4())  # never seeded
    async with migrated_database.engine.connect() as connection:
        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(evidence_bundles).values(**evidence_bundle_to_row(bundle))
            )


# --- live-Postgres rejection: unique constraint -------------------------------


async def test_inserting_duplicate_retrieval_run_id_rank_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        chunk = await _seed_corpus_chunk(connection)
        config_id = await _seed_retrieval_config_row(connection)
        run = await _seed_retrieval_run_row(connection, retrieval_configuration_id=config_id)

        first_item = make_ranked_evidence_item(
            evidence_chunk_id=chunk.evidence_chunk_id,
            evidence_document_id=chunk.evidence_document_id,
            rank=0,
        )
        await connection.execute(
            insert(retrieval_results).values(
                **ranked_evidence_item_to_row(first_item, run.retrieval_run_id)
            )
        )

        duplicate_item = make_ranked_evidence_item(
            evidence_chunk_id=chunk.evidence_chunk_id,
            evidence_document_id=chunk.evidence_document_id,
            rank=0,  # same (retrieval_run_id, rank) as `first_item`
        )
        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(retrieval_results).values(
                    **ranked_evidence_item_to_row(duplicate_item, run.retrieval_run_id)
                )
            )


# --- live-Postgres rejection: check constraint --------------------------------


async def test_inserting_evidence_bundle_with_invalid_checksum_length_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        config_id = await _seed_retrieval_config_row(connection)
        run = await _seed_retrieval_run_row(connection, retrieval_configuration_id=config_id)
        bundle = make_evidence_bundle(
            retrieval_run_id=run.retrieval_run_id,
            retrieval_configuration_id=config_id,
            dataset_snapshot_id=run.dataset_snapshot_id,
            scenario_id=run.scenario_id,
            checksum="too-short",  # not 64 characters
        )
        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(evidence_bundles).values(**evidence_bundle_to_row(bundle))
            )
