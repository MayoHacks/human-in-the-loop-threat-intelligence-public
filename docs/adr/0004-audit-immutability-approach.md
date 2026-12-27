# 0004. Audit records are append-only from the application layer up

## Status

Accepted

## Context

The project's core purpose requires a complete, trustworthy audit trail:
every ingested event, validation outcome, generated assessment, and
analyst review decision must be traceable after the fact. If audit records
could be updated or deleted through the same code paths that create them,
the audit trail could not be trusted as a record of what actually
happened.

## Decision

The `audit` module exposes only an append operation (`record_event()`);
no update or delete function exists in the module's public interface at
the application layer. Every other module that causes a state transition
(ingestion, validation, scoring, review, etc.) calls this shared hook
rather than writing its own ad hoc logging. Correcting a mistake is done by
appending a new `AuditRecord` that references the one being corrected, not
by mutating history.

Database-level enforcement (e.g., a restricted Postgres role without
`UPDATE`/`DELETE` grants on the audit table) is deferred to a later
persistence phase and will be captured in a follow-up ADR when the schema
and database roles are implemented — this ADR establishes the
application-layer contract first. (Note, added 2026-07-19: this project's
current phase numbering makes "Phase 2" the deterministic scoring/review/
audit phase, which implements the application-layer contract described
below — see `docs/adr/0007-deterministic-scoring-and-review-workflow.md` —
but still no database. "The persistence phase" above refers to whichever
later phase adds one.)

## Consequences

- Every state-changing module must route through `audit.record_event()`;
  this is checked in code review during earlier phases and can be enforced
  by a lint rule or test later (e.g., asserting no other module imports a
  raw DB session for the audit table).
- Analysts and reviewers can trust that the audit trail reflects everything
  that happened, including quarantines and rejections, not just successful
  outcomes.
- Storage grows monotonically (no deletion); this is acceptable at
  capstone scale and can be revisited (e.g., archival strategy) if the
  project were ever extended beyond academic use.
