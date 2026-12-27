"""evidence corpus tables

Creates the three Task 5A-2A evidence-corpus tables (ADR-0013):
``evidence_corpus_manifests``, ``evidence_documents``, ``evidence_chunks``.
Matches ``app.db.evidence_corpus_models`` exactly (columns, types,
nullability, foreign keys, indexes, and the one unique constraint) -- see
that module's docstring for the full column-shape rationale, including which
columns deliberately have no foreign key (``dataset_snapshot_id``,
``scenario_id`` on ``evidence_documents``/``evidence_chunks``, and
``evidence_corpus_manifests.dataset_snapshot_id`` -- scenarios and dataset
snapshots are never independently persisted as their own DB rows anywhere in
this system) versus which columns deliberately do
(``evidence_documents.evidence_corpus_id``,
``evidence_chunks.evidence_corpus_id``/``evidence_document_id`` -- rows in
these three tables only ever come from a ``RegisterEvidenceCorpus`` service
call that always holds a real, in-hand manifest/document set end-to-end).

Revision ID: 8e14824a3461
Revises: d692b4727a28
Create Date: 2026-07-28 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8e14824a3461"
down_revision: str | Sequence[str] | None = "d692b4727a28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "evidence_corpus_manifests",
        sa.Column("manifest_id", sa.Uuid(as_uuid=True), primary_key=True),
        # Deliberately NO FK -- dataset snapshots are never independently
        # persisted as their own DB rows anywhere in this system; see
        # app.db.evidence_corpus_models's module docstring.
        sa.Column("dataset_snapshot_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("scenario_ids", JSONB(), nullable=False),
        sa.Column("generator_id", sa.String(), nullable=False),
        sa.Column("generator_version", sa.String(), nullable=False),
        sa.Column("generator_config_version", sa.String(), nullable=False),
        sa.Column("seed", sa.BigInteger(), nullable=False),
        sa.Column("document_count", sa.Integer(), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("content_checksum", sa.String(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
    )

    op.create_table(
        "evidence_documents",
        sa.Column("evidence_document_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "evidence_corpus_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("evidence_corpus_manifests.manifest_id"),
            nullable=False,
        ),
        # Deliberately NO FK -- see app.db.evidence_corpus_models's module
        # docstring.
        sa.Column("dataset_snapshot_id", sa.Uuid(as_uuid=True), nullable=False),
        # Deliberately NO FK -- scenarios are never independently persisted
        # as their own DB rows anywhere in this system; see
        # app.db.evidence_corpus_models's module docstring.
        sa.Column("scenario_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("document_type", sa.String(), nullable=False),
        sa.Column("source_category", sa.String(), nullable=False),
        sa.Column("document_timestamp", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("evidentiary_stance", sa.String(), nullable=False),
        sa.Column("reliability", sa.String(), nullable=True),
        sa.Column("content_checksum", sa.String(), nullable=False),
        sa.Column("schema_version", sa.String(), nullable=False),
        sa.Column("related_entity_ids", JSONB(), nullable=False),
        sa.Column("related_evidence_item_ids", JSONB(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
    )
    op.create_index(
        "ix_evidence_documents_list_for_corpus",
        "evidence_documents",
        ["evidence_corpus_id", "document_timestamp", "evidence_document_id"],
    )

    op.create_table(
        "evidence_chunks",
        sa.Column("evidence_chunk_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "evidence_document_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("evidence_documents.evidence_document_id"),
            nullable=False,
        ),
        sa.Column(
            "evidence_corpus_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("evidence_corpus_manifests.manifest_id"),
            nullable=False,
        ),
        # Deliberately NO FK -- see app.db.evidence_corpus_models's module
        # docstring.
        sa.Column("dataset_snapshot_id", sa.Uuid(as_uuid=True), nullable=False),
        # Deliberately NO FK -- scenarios are never independently persisted
        # as their own DB rows anywhere in this system; see
        # app.db.evidence_corpus_models's module docstring.
        sa.Column("scenario_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("start_char", sa.Integer(), nullable=False),
        sa.Column("end_char", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("document_timestamp", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("source_category", sa.String(), nullable=False),
        sa.Column("content_checksum", sa.String(), nullable=False),
        sa.Column("schema_version", sa.String(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
        sa.UniqueConstraint(
            "evidence_document_id",
            "chunk_index",
            name="uq_evidence_chunks_document_chunk_index",
        ),
    )
    op.create_index(
        "ix_evidence_chunks_list_for_document",
        "evidence_chunks",
        ["evidence_document_id", "chunk_index"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Reverse FK-safe order: drop dependents before what they reference.
    op.drop_index("ix_evidence_chunks_list_for_document", table_name="evidence_chunks")
    op.drop_table("evidence_chunks")

    op.drop_index("ix_evidence_documents_list_for_corpus", table_name="evidence_documents")
    op.drop_table("evidence_documents")

    op.drop_table("evidence_corpus_manifests")
