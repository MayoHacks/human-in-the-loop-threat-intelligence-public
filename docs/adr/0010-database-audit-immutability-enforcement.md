# 0010. Database-level audit immutability via triggers, not a restricted role

## Status

Accepted. Resolves ADR-0004's deferred item ("Database-level enforcement...
is deferred to a later persistence phase and will be captured in a
follow-up ADR when the schema and database roles are implemented") and the
corresponding pending item in `docs/open-questions.md`. Implemented as part
of Phase 3B (`docs/roadmap.md`).

## Context

ADR-0004 established that `audit_events` is append-only from the
application layer up: `app.audit.log.AuditLog` exposes only an append
operation, and no other module writes to the audit table through any other
path. That ADR deliberately deferred the database-level half of the
guarantee — the fact that, once a real database exists, nothing should be
able to `UPDATE`, `DELETE`, or `TRUNCATE` an audit row even by going around
the application layer entirely (a manual `psql` session, a bug in a future
adapter, an operator error).

Phase 3B (ADR-0009) is the persistence phase ADR-0004 pointed to, and now
has a real `audit_events` table (`app.db.models`) to enforce this against.
Two mechanisms were considered:

- A restricted PostgreSQL role for the application's connection user,
  granted `INSERT`/`SELECT` but not `UPDATE`/`DELETE`/`TRUNCATE` on
  `audit_events`.
- A trigger-based mechanism: a function that unconditionally raises,
  invoked by triggers on the disallowed operations.

## Decision

Enforce audit immutability with one PL/pgSQL function and two triggers on
`audit_events`, installed by the Alembic migration
`backend/alembic/versions/f67b4e782d5f_audit_immutability.py` (revision
`f67b4e782d5f`, following the initial-schema migration `6f16aee5d923`):

- `reject_audit_event_mutation()` — a PL/pgSQL function that unconditionally
  raises an exception naming the rejected operation (`TG_OP`).
- `audit_events_reject_update_delete` — a row-level `BEFORE UPDATE OR
  DELETE FOR EACH ROW` trigger calling that function.
- `audit_events_reject_truncate` — a statement-level `BEFORE TRUNCATE FOR
  EACH STATEMENT` trigger calling the same function (`TRUNCATE` has no
  per-row concept, so `FOR EACH ROW` is not a valid option for it).

The migration's `downgrade()` drops both triggers before the function, so
the objects can be removed cleanly in dependency order.

A restricted database role for the application's connection user was
considered and **explicitly not required now**. The trigger enforces the
invariant regardless of which database role issues the mutation — even a
connection using the default superuser role created by the official
`postgres:17` image is rejected by the trigger, which was verified directly
via a manual `psql` session against the dev Compose database (`UPDATE`/
`DELETE` against `audit_events` both fail with the trigger's exception). A
restricted role would only narrow *which* legitimate application connection
could attempt the mutation in the first place; it would not change whether
the mutation succeeds once attempted, since the trigger already vetoes it
unconditionally regardless of role. Restricting the role remains available
as a later defense-in-depth addition (least-privilege on the application's
own connection credentials) but is not needed to satisfy ADR-0004's
guarantee.

`backend/tests/db/test_audit_immutability.py` exercises this directly
against a migrated database: `INSERT` succeeds; `UPDATE`, `DELETE`, and
`TRUNCATE` are each rejected with the row(s) left unchanged; and a blocked
mutation, once rolled back, does not poison the connection for subsequent
normal use.

## Consequences

- ADR-0004's deferred database-level enforcement is now closed: the
  application-layer contract (`AuditLog`, `audit.service`) and the
  database-level trigger together make `audit_events` append-only in
  depth, not just by convention.
- The guarantee holds independent of which Postgres role, connection, or
  code path performs the mutation — including administrative access — which
  is a stronger property than a restricted application role alone would
  provide (a restricted role only constrains the application's own
  connection, not a manual administrative session).
- The error surfaced by a rejected mutation is a generic PL/pgSQL exception
  (`DBAPIError` at the SQLAlchemy layer), not a typed `app.errors.DomainError`
  — no code path in this system is expected to attempt one of these
  mutations and then handle the failure programmatically; the trigger exists
  to make the mutation impossible, not to be a caught-and-recovered error
  case.
- A restricted database role remains a documented option for later
  defense-in-depth (e.g. if a future adapter or migration bug attempted a
  mutation, a restricted role would surface the error earlier, at grant
  level, rather than at trigger level) but is not required to satisfy this
  ADR's decision.
- This decision is specific to `audit_events`. No other table in
  `app.db.models` carries an equivalent trigger, because no other aggregate
  carries an append-only contract at the domain layer.

**Current-state note (2026-08-26, superseding only the "no other table"
scope claim above, not this ADR's Decision):** later phases have since
extended this identical trigger pattern to `generation_attempts` and
`verification_results` (ADR-0014 D11), `model_lifecycle_events`
(ADR-0012), and `human_reviews` (ADR-0017 D1, Task 9B) — each because that
table, like `audit_events`, carries an append-only contract at the domain
layer. This ADR's original decision (a trigger over a restricted role) is
unchanged and still governs why each of those tables uses the same
mechanism; only the immediately preceding bullet's "no other table"
claim, true when this ADR was accepted, is now superseded. This note does
not rewrite or replace the original Consequences text above it.
