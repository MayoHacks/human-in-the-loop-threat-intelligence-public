"""human reviews terminal uniqueness

Closes the TOCTOU race disclosed in ADR-0016 D13 and resolved by ADR-0017
D2 (Task 9C): a PostgreSQL partial unique index enforcing at most one
*terminal* (``APPROVED``/``MODIFIED``/``REJECTED``) ``human_reviews`` row
per ``assessment_id``. ``ESCALATED`` (and any hypothetically-persisted
``PENDING``) rows are outside the index's predicate and remain fully
unconstrained -- any number of ``ESCALATED`` rows for the same
``assessment_id``, and an ``ESCALATED`` row followed by exactly one
terminal row, are both legitimate history this index never blocks.

This is additional, database-only, concurrency-only defense-in-depth. The
existing application-level ``is_finalized()``/``AssessmentAlreadyFinalizedError``
pre-check (``app/review/workflow.py``) remains the fast, correct guard for
the ordinary sequential case and is unmodified by this migration; the
partial unique index is the last-line-of-defense for the actual race
window that pre-check cannot close on its own, converting a silent
double-terminal-decision into a hard ``IntegrityError``/``UniqueViolation``
at ``INSERT`` time. It does **not** provide cryptographic integrity,
non-repudiation, or protection against an operator who first drops this
index before writing, nor against OS/filesystem-level compromise.

Mirrors ``efc8366b9b4b``'s ``uq_model_manifests_one_approved_per_contract``
partial-unique-index pattern exactly (``op.create_index(..., unique=True,
postgresql_where=...)``, never a ``UNIQUE`` table constraint, which cannot
express a ``WHERE`` predicate). Purely additive: no column, no table
rebuild, no CHECK constraint, and no interaction with Task 9B's
append-only trigger pair (``a7c3f9b1e6d4_human_reviews_immutability.py``,
unmodified here) -- that trigger pair fires only on
``UPDATE``/``DELETE``/``TRUNCATE`` (DML), never on ``CREATE INDEX``/``DROP
INDEX`` (DDL).

Revision ID: 0cc3638bdbaa
Revises: a7c3f9b1e6d4
Create Date: 2026-08-25 21:36:09.430237

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0cc3638bdbaa"
down_revision: str | Sequence[str] | None = "a7c3f9b1e6d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index(
        "uq_human_reviews_one_terminal_per_assessment",
        "human_reviews",
        ["assessment_id"],
        unique=True,
        postgresql_where=sa.text("decision IN ('approved', 'modified', 'rejected')"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "uq_human_reviews_one_terminal_per_assessment", table_name="human_reviews"
    )
