"""Schema-shape verification for the Task 5A-2A evidence-corpus tables
(ADR-0013).

``tests/db/test_migrations.py`` already exercises the
``8e14824a3461_evidence_corpus_tables`` migration transitively (Alembic head
includes it; downgrade to base drops it) -- this module does not duplicate
that generic upgrade/downgrade regression test. Instead it verifies, against
a real migrated database, the *specific* column/foreign-key/index shape
``app.db.evidence_corpus_models`` documents: all three tables exist, the
three real foreign keys land on the right parent table/column, the five
documented no-FK columns genuinely have none, the two named indexes exist on
their documented columns (in order), the one named unique constraint exists
on its documented columns, and both a foreign-key violation and a
unique-constraint violation are genuinely rejected by Postgres at INSERT
time (not just present in the schema's metadata). Mirrors
``tests/db/test_evaluation_migrations.py``'s exact pattern, reusing its
``_FOREIGN_KEY_QUERY``/``_foreign_keys`` convention verbatim and adding an
analogous unique-constraint query in the same
information-schema-raw-SQL style.
"""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.adapters.postgres.retrieval_mappers import (
    evidence_chunk_to_row,
    evidence_corpus_manifest_to_row,
    evidence_document_to_row,
    recompute_content_checksum,
)
from app.db.evidence_corpus_models import (
    evidence_chunks,
    evidence_corpus_manifests,
    evidence_documents,
)
from app.schemas.evidence_corpus import EvidenceDocument
from tests.db.conftest import MigratedDatabase
from tests.unit.schemas.factories import (
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
)

_EXPECTED_TABLES = {"evidence_corpus_manifests", "evidence_documents", "evidence_chunks"}

_DOCUMENT_CONTENT = "Fixture evidence-document content describing a fictional scenario."
_CHUNK_CONTENT = "Fixture chunk content."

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
    """Analogous to ``_foreign_keys`` above but for a named ``UNIQUE``
    constraint: returns its covered column names in declared order."""
    rows = (
        await connection.execute(
            _UNIQUE_CONSTRAINT_COLUMNS_QUERY,
            {"table_name": table_name, "constraint_name": constraint_name},
        )
    ).all()
    return [row.column_name for row in rows]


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


async def test_all_three_evidence_corpus_tables_exist(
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


async def test_evidence_documents_evidence_corpus_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "evidence_documents", "evidence_corpus_id")
    assert fks == [("evidence_corpus_manifests", "manifest_id")]


async def test_evidence_chunks_evidence_document_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "evidence_chunks", "evidence_document_id")
    assert fks == [("evidence_documents", "evidence_document_id")]


async def test_evidence_chunks_evidence_corpus_id_has_expected_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "evidence_chunks", "evidence_corpus_id")
    assert fks == [("evidence_corpus_manifests", "manifest_id")]


@pytest.mark.parametrize(
    ("table_name", "column_name"),
    [
        ("evidence_corpus_manifests", "dataset_snapshot_id"),
        ("evidence_documents", "dataset_snapshot_id"),
        ("evidence_documents", "scenario_id"),
        ("evidence_chunks", "dataset_snapshot_id"),
        ("evidence_chunks", "scenario_id"),
    ],
)
async def test_documented_no_fk_columns_have_no_foreign_key(
    migrated_database: MigratedDatabase, table_name: str, column_name: str
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, table_name, column_name)
    assert fks == []


async def test_ix_evidence_documents_list_for_corpus_exists_on_expected_columns(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' AND indexname = :name"
                ),
                {"name": "ix_evidence_documents_list_for_corpus"},
            )
        ).all()
    assert len(rows) == 1
    assert "(evidence_corpus_id, document_timestamp, evidence_document_id)" in rows[0].indexdef


async def test_ix_evidence_chunks_list_for_document_exists_on_expected_columns(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' AND indexname = :name"
                ),
                {"name": "ix_evidence_chunks_list_for_document"},
            )
        ).all()
    assert len(rows) == 1
    assert "(evidence_document_id, chunk_index)" in rows[0].indexdef


async def test_evidence_chunks_document_chunk_index_unique_constraint_exists(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        columns = await _unique_constraint_columns(
            connection, "evidence_chunks", "uq_evidence_chunks_document_chunk_index"
        )
    assert columns == ["evidence_document_id", "chunk_index"]


async def test_inserting_evidence_document_with_unknown_evidence_corpus_id_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    document = make_evidence_document(
        evidence_corpus_id=uuid4(),  # does not exist in evidence_corpus_manifests
        content=_DOCUMENT_CONTENT,
        content_checksum=recompute_content_checksum(_DOCUMENT_CONTENT),
    )
    async with migrated_database.engine.connect() as connection:
        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(evidence_documents).values(**evidence_document_to_row(document))
            )


async def test_inserting_evidence_chunk_with_unknown_evidence_document_id_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        manifest_id = await _seed_manifest_row(connection)
        chunk = make_evidence_chunk(
            evidence_document_id=uuid4(),  # does not exist in evidence_documents
            evidence_corpus_id=manifest_id,
            content=_CHUNK_CONTENT,
            content_checksum=recompute_content_checksum(_CHUNK_CONTENT),
        )
        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(evidence_chunks).values(**evidence_chunk_to_row(chunk))
            )


async def test_inserting_evidence_chunk_with_unknown_evidence_corpus_id_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        manifest_id = await _seed_manifest_row(connection)
        document = await _seed_document_row(connection, evidence_corpus_id=manifest_id)
        chunk = make_evidence_chunk(
            evidence_document_id=document.evidence_document_id,
            evidence_corpus_id=uuid4(),  # does not exist in evidence_corpus_manifests
            content=_CHUNK_CONTENT,
            content_checksum=recompute_content_checksum(_CHUNK_CONTENT),
        )
        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(evidence_chunks).values(**evidence_chunk_to_row(chunk))
            )


async def test_inserting_duplicate_document_chunk_index_is_rejected(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        manifest_id = await _seed_manifest_row(connection)
        document = await _seed_document_row(connection, evidence_corpus_id=manifest_id)
        first = make_evidence_chunk(
            evidence_document_id=document.evidence_document_id,
            evidence_corpus_id=manifest_id,
            chunk_index=0,
            content=_CHUNK_CONTENT,
            content_checksum=recompute_content_checksum(_CHUNK_CONTENT),
        )
        await connection.execute(
            insert(evidence_chunks).values(**evidence_chunk_to_row(first))
        )

        duplicate = make_evidence_chunk(
            evidence_document_id=document.evidence_document_id,
            evidence_corpus_id=manifest_id,
            chunk_index=0,  # same (evidence_document_id, chunk_index) as `first`
            content=_CHUNK_CONTENT,
            content_checksum=recompute_content_checksum(_CHUNK_CONTENT),
        )
        with pytest.raises(IntegrityError):
            await connection.execute(
                insert(evidence_chunks).values(**evidence_chunk_to_row(duplicate))
            )
