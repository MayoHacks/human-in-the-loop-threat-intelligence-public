"""human review packet reference

Task 8B (combined 8B+8C, ADR-0016 D6/D7/D18): adds an optional provenance
reference from ``human_reviews`` to ``human_review_packets`` -- the
``HumanReviewPacket`` a reviewer was looking at when they made their
disposition. Metadata only: nullable, never a gate on review authority,
never required for a write to ``human_reviews`` to succeed.

Matches ``app.db.models.human_reviews``'s widened ``Table()`` exactly:
a nullable ``reviewed_packet_id`` UUID column, a foreign key to
``human_review_packets.packet_id``, and a supporting index
(``ix_human_reviews_reviewed_packet_id``).

This is a **one-directional exception** to this project's original six
Phase 3A/3B tables being deliberately FK-less (see
``app.db.models``'s module docstring and ADR-0016 D18): a later-phase
table (``human_reviews``, Phase 2/3A/3B) gaining a reference *into* a
table defined by a still-later phase (``human_review_packets``, Phase
5A) -- never the reverse.

Revision ID: f2a7c9e3b8d1
Revises: e5a9c2d7f104
Create Date: 2026-08-22 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f2a7c9e3b8d1"
down_revision: str | Sequence[str] | None = "e5a9c2d7f104"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FK_NAME = "fk_human_reviews_reviewed_packet_id_human_review_packets"
_INDEX_NAME = "ix_human_reviews_reviewed_packet_id"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "human_reviews",
        sa.Column("reviewed_packet_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        _FK_NAME,
        "human_reviews",
        "human_review_packets",
        ["reviewed_packet_id"],
        ["packet_id"],
    )
    op.create_index(
        _INDEX_NAME,
        "human_reviews",
        ["reviewed_packet_id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Reverse order: drop the index, then the constraint, then the column.
    op.drop_index(_INDEX_NAME, table_name="human_reviews")
    op.drop_constraint(_FK_NAME, "human_reviews", type_="foreignkey")
    op.drop_column("human_reviews", "reviewed_packet_id")
