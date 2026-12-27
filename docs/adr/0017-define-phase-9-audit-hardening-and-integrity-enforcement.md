# 0017. Define Phase 9: audit hardening and integrity enforcement

## Status

Accepted. This ADR records Task 9A — architecture discovery, threat model,
and scope lock — following a dedicated planning session
(2026-08-24) that read the current audit implementation, all
audit-related ADRs, and the roadmap before proposing anything. That planning
session's findings, and the plan itself, were reviewed once for architecture, security, and test coverage (all three PASS; two substantive corrections folded into
the plan before this ADR was drafted). Task 9B and Task 9C, described
below, have both been explicitly approved by the user following that
planning session. This ADR does not itself implement either — per this
repository's convention (ADR-0013 for Phase 5A, ADR-0014 for Phase 6,
ADR-0016 for Phase 8), each of Tasks 9B–9D requires its own
approved plan before it begins.

**Implementation status (2026-08-26, dated note, appended not
replacing):** Task 9B (`a7c3f9b1e6d4_human_reviews_immutability.py`,
commit `4570337`) and Task 9C
(`0cc3638bdbaa_human_reviews_terminal_uniqueness.py`, commit `8bbe836`)
are both implemented. Task 9D's documentation and cumulative-regression
closeout is complete as of this note.

## Context

Phase 8 (ADR-0016) closed with `human_reviews.reviewed_packet_id`
provenance shipped and merged to `main`. ADR-0016 D20 explicitly deferred
"stronger audit-log immutability, any new database-level append-only
trigger, and any hardening of `f67b4e782d5f_audit_immutability.py` or its
pattern" to a future phase, without further specifying what that phase
should do. Separately, ADR-0016 D13 disclosed, but explicitly declined to
fix, a pre-existing concurrent-terminal-review race on `human_reviews`
("Fixing it... is future work requiring its own task, not part of Phase
8's bounded scope").

The roadmap's phase-numbering table had no Phase 9 row at all going into
this planning session — "audit hardening" had never been given a positive
scope definition anywhere in this repository.

**The planning session's central finding: most of what "audit hardening"
could mean is already implemented, already tested, and already
documented.** Specifically, already true before this ADR and unchanged by
it:

- `AuditEvent` (`app/schemas/audit.py`) is a frozen Pydantic model; the
  `AuditRepository` Protocol (`app/repositories/interfaces.py`) exposes
  only `append`/`list_for_subject`/`list_all` — no update or delete
  method exists anywhere in its contract (ADR-0004).
- The in-memory adapter (`InMemoryAuditRepository`) is backed by
  `app.audit.log.AuditLog`, itself tuple-backed and only ever replaced
  via `.appended()` — repository-level append-only by construction, not
  merely adapter discipline.
- Four PostgreSQL tables already carry database-level append-only
  enforcement via an identical trigger pattern (one PL/pgSQL function
  that unconditionally raises, a `BEFORE UPDATE OR DELETE FOR EACH ROW`
  trigger, and a `BEFORE TRUNCATE FOR EACH STATEMENT` trigger): `audit_
  events` (`f67b4e782d5f_audit_immutability.py`, ADR-0010), `generation_
  attempts` and `verification_results` (`e5a9c2d7f104_analyst_tables.py`,
  ADR-0014 D11), and `model_lifecycle_events` (`d692b4727a28_model_
  lifecycle_immutability.py`, ADR-0012). ADR-0010 directly verified this
  rejects the mutation even from a superuser connection.
- Domain-mutation writes and their required audit-event append already
  commit or roll back **together, in one database transaction**, on both
  the HTTP path (`PostgresUnitOfWork`, one session per request,
  `app/api/v1/deps.py::get_repository_bundle`) and every CLI path
  (`backend/scripts/_shared.py`'s per-command bundle openers, identical
  `session.begin()`/commit-on-clean-exit/rollback-on-exception pattern).
  This is not inferred — it is directly proven by `backend/tests/db/
  test_transaction_atomicity.py`'s two tests (an exception partway
  through a multi-repository use case commits nothing; a clean exit
  commits every write together), and documented in `docs/architecture.md`
  (the "Transaction design" subsection).
- Because of that shared transaction, an audit-append failure on the
  Postgres backend already rolls back the domain write too — fail-closed
  by construction (transactional rollback), not by new error-handling
  code.
- `AuditEvent.event_id: UUID` (default-factory `uuid4`) already provides
  a stable identifier and exact-collision rejection
  (`DuplicateIdentifierError`).
- Phase 8's `reviewed_packet_id` provenance is already threaded into the
  audit trail (`_review_disposition_event`'s `details` dict,
  `app/audit/service.py`).

Given this, the planning session concluded that the two categories of
work with a genuine, concrete, currently-unaddressed gap are: (1)
`human_reviews` lacks the database-level append-only trigger the other
four analogous tables already carry, despite being append-only by domain
construction (`ReviewRepository` exposes only `add`/`list_for_assessment`;
`HumanReview` is itself frozen); and (2) the disclosed TOCTOU race from
ADR-0016 D13 remains unfixed. Both are addressed below.

## Decision

Phase 9 — audit hardening and integrity enforcement — is decomposed into
four tasks: 9A (this ADR — architecture, threat model, scope lock; no
code), 9B (database-level append-only enforcement for `human_reviews`),
9C (terminal-review concurrency integrity), 9D (integration/documentation
closeout). 9B and 9C are both **approved** as Phase 9 scope by this ADR.

### D1 — Task 9B is approved: extend database-level append-only enforcement to `human_reviews`

`human_reviews` will receive the same enforcement mechanism as `audit_
events`/`generation_attempts`/`verification_results`/`model_lifecycle_
events`: one PL/pgSQL function that unconditionally raises, invoked by a
`BEFORE UPDATE OR DELETE FOR EACH ROW` trigger and a `BEFORE TRUNCATE FOR
EACH STATEMENT` trigger, installed by one additive Alembic migration
chaining onto the current head. No restricted database role, consistent
with all four existing precedents' own reasoning (a restricted role only
constrains the application's own connection; the trigger already vetoes
the mutation regardless of role).

This is correctly described as: **database-enforced append-only
protection for `human_reviews`, while the enforcement mechanism remains
installed.** It is not, and must never be described as, cryptographic
immutability, absolute tamper-proofing, or non-repudiation (see D3, D4
below).

Task 9B is DB-layer-only and purely additive: no change to
`app/services/reviews.py`, `app/review/workflow.py`, or `app/schemas/
review.py`. The trigger enforces a property the domain has always
assumed but never had the database verify.

### D2 — Task 9C is approved: terminal-review concurrency integrity

**Invariant**: for a single `assessment_id`, at most one **terminal**
`HumanReview` row may exist. Terminal decisions are `APPROVED`,
`MODIFIED`, and `REJECTED`; `ESCALATED` is, and remains, explicitly
**non-terminal** — multiple `ESCALATED` rows for the same assessment, and
one or more `ESCALATED` rows followed by exactly one terminal row, are
both legitimate history and must remain unconstrained by whatever
mechanism 9C installs.

**Mechanism**: a PostgreSQL partial unique index on `human_reviews`,
scoped by a `WHERE` predicate over the persisted terminal `decision`
values only. Task 9C's own implementation must derive the exact
persisted string values from the real, current SQLAlchemy/PostgreSQL
column mapping (`app/db/models.py`'s `human_reviews.c.decision`, a plain
`String` column storing `ReviewStatus`'s `.value`) before writing the
migration — this ADR authorizes the *shape* of the index (a partial
unique index over `assessment_id`, restricted to terminal decisions), not
a literal, unverified SQL string copied from planning-time prose.

This closes the actual race: two concurrent `CompleteAssessmentReview`
calls that both observe a non-finalized `Assessment` and both attempt to
insert a terminal `HumanReview` for the same assessment now have exactly
one insert succeed at the database layer; the other raises a unique-
violation. The existing application-level `is_finalized()`/
`AssessmentAlreadyFinalizedError` check (`app/review/workflow.py`) is
**unchanged** and remains the fast, correct guard for the ordinary,
non-concurrent case; the partial unique index is the last-line-of-defense
for the actual race window only. No row locking, `SELECT ... FOR UPDATE`
critical section, or advisory-lock scheme is introduced — the narrowest
DB-native mechanism sufficient for the stated invariant.

**Constraint-aware error translation is a required part of Task 9C, not
an optional refinement.** The existing `translate_unique_violation`
helper (`backend/app/adapters/postgres/errors.py`) is constraint-blind —
it catches any unique-violation on the wrapped statement and
unconditionally raises `DuplicateIdentifierError` with a caller-supplied,
hardcoded message, without inspecting which constraint actually fired.
`PostgresReviewRepository.add` already uses it for the primary-key
collision case. Task 9C's new terminal-uniqueness violation **must** use
a stable, named database constraint/index identity and be translated
through constraint-aware error handling that distinguishes it from an
ordinary primary-key collision — Task 9C must not reinterpret an
unrelated future uniqueness failure as a terminal-review conflict, nor
mislabel a genuine terminal-review conflict with the primary-key
collision's message. The exact typed error class name (reusing
`DuplicateIdentifierError` versus introducing a new, narrowly-scoped
subclass) remains an implementation detail for Task 9C's own plan.

**Task 9C requires a real PostgreSQL concurrency regression test.** It
must exercise actual repository/session/database concurrency (not
sequential in-memory tests, which have no real concurrency to prove
anything against), deterministically queue/coordinate two competing
writes (Postgres's own native lock-queueing on the new partial unique
index — one session's uncommitted insert blocking a second session's
conflicting insert until the first resolves — rather than a sleep-based
timing race, since no `asyncio.Event`/`Barrier`-based pause point exists
or should be introduced into `CompleteAssessmentReview.execute()`'s
control flow), prove that exactly one of the two competing terminal
reviews succeeds, prove `ESCALATED` remains legally repeatable/
non-terminal exactly as today, and prove the losing write's failure is
translated through the intended typed-error boundary from D2's
constraint-aware translation requirement above.

Task 9C is independent of Task 9B (D6) and touches
`backend/app/adapters/postgres/repositories.py` (the one
`PostgresReviewRepository.add` method) plus one migration and one new
test file — never `CompleteAssessmentReview.execute()`'s own control
flow, and never any new HTTP status or CLI surface (any error mapping
Task 9C needs reuses the existing bounded-error-mapping convention
already established for `AssessmentAlreadyFinalizedError`).

### D3 — Cryptographic hash-chaining is rejected for Phase 9

No roadmap, ADR, or open question anywhere in this repository asks for
tamper-evident cryptographic integrity, and none is added by Phase 9.
Hash chaining is not rejected because it is inherently a bad mechanism —
it is rejected because it is unjustified against this project's current,
accurately-stated threat model (D5): it would introduce a new canonical-
serialization requirement (`AuditEvent.details` and sibling fields have
no stable, versioned encoding today), a new global/concurrent
write-ordering concern (this project's audit writes are today only
order-guaranteed by `(occurred_at, event_id)` at read time, not by a
single write-serialization point), a backfill/migration problem for
every existing `audit_events` row, new verification/replay tooling with
no named user, and a new operational burden with no current owner. A
hash chain would also specifically defend against exactly the "database
owner drops the trigger and then mutates" threat this ADR puts out of
scope in D5 — building it without that threat being in scope would be
unjustified complexity, not a proportionate response to this project's
actual requirements. If the project's actual deployment/threat model
changes materially (e.g., exposure beyond a single developer machine, or
database-owner compromise becoming a real, in-scope concern), that is a
new, separately-justified ADR with its own threat model — not implied or
pre-authorized by this one.

### D4 — Signatures/HMAC are rejected for Phase 9

Same reasoning as D3, applied to per-event digital signatures, HMAC
signing, or any PKI/KMS-backed audit-signing scheme: none is added.
No authenticated, non-repudiation requirement exists anywhere in this
project's roadmap or ADRs that would justify the new secret/key-
management infrastructure any of these mechanisms would require. Actor
identity (D8) remains unauthenticated by design (ADR-0009); a signature
scheme over an unauthenticated actor field would not itself create
non-repudiation, and building one anyway would be exactly the kind of
mechanism this ADR declines to add without a genuine, roadmap-supported
requirement driving it.

### D5 — Threat model

**Protected asset**: the audit/review history — `audit_events` rows
(already enforced) and, once Task 9B ships, `human_reviews` rows.

**Defended against**, today and by Task 9B/9C once implemented:
accidental mutation via ordinary application code or ORM misuse; a bug in
a future adapter attempting an `UPDATE`/`DELETE`; the application's own
ordinary database role attempting a mutation; a manual/administrative
`psql` session attempting a mutation, **while the enforcing trigger
remains installed** — this holds even through a tested superuser
connection (ADR-0010's own direct verification); partial-failure windows
where a domain write commits without its required audit event, or vice
versa (already closed by the existing transactional coupling, D1's
context); and, once Task 9C ships, two concurrent terminal-review
completions racing to both "win."

**Explicitly out of scope, not claimed by Phase 9**: a database owner or
superuser who first drops or disables the enforcing trigger or index
before mutating — no trigger- or index-based mechanism in this codebase,
existing or newly authorized here, defends against an administrator who
removes the control itself, and this ADR does not claim otherwise, in
any wording, anywhere; OS-, filesystem-, or storage-layer tampering
(editing WAL/data files directly, restoring a doctored backup);
cryptographic non-repudiation or independent, offline tamper-evidence
(D3, D4); a compromised application process with legitimate `INSERT`
rights forging a plausible-looking event — no mechanism in this codebase
defends against this, and none is added; external SIEM export,
multi-region replication, legal/compliance certification, or a retention/
deletion policy (ADR-0004 already accepted monotonic storage growth as
acceptable "at capstone scale"); and any strengthening of actor
authenticity beyond what already exists (D8).

This project does not claim absolute immutability anywhere in this ADR,
and Phase 9 does not create such a claim.

### D6 — Task 9B and Task 9C are independent, distinct integrity mechanisms

Task 9B prevents mutation or deletion of already-persisted `HumanReview`
history. Task 9C prevents two conflicting concurrent terminal
`HumanReview` *insertions* for the same assessment from both succeeding.
Neither implements, subsumes, or is a prerequisite for the other; each
may be independently planned, implemented, tested, and reviewed, and
either may ship before, after, or without the other (though this ADR
approves both).

### D7 — Transactional atomicity is not redesigned

Phase 9 does not touch `PostgresUnitOfWork`, `RetrievalPostgresUnitOfWork`,
or any sibling unit-of-work class. The existing guarantee — domain
mutation and its required audit append commit together or roll back
together, in one transaction, on the PostgreSQL backend (context above,
D1) — already satisfies what a naive "audit hardening" scope might
otherwise have proposed rebuilding. This ADR explicitly distinguishes
that durable, tested PostgreSQL guarantee from the local/test-only
in-memory backend, which has no transaction concept at all: if an
in-memory audit append were to fail after a preceding in-memory domain
write already succeeded, the domain write would remain "persisted"
in-process with no corresponding audit row. This is a real, disclosed
asymmetry, not fixed by Phase 9 and not claimed to be — the in-memory
backend has never been a durable store, and every DB-level guarantee in
this project, before and after Phase 9, is scoped to what PostgreSQL
specifically enforces.

### D8 — Actor authentication is unchanged

`actor`/`actor_type` on `AuditEvent`, and `reviewer_id` specifically,
remain caller-supplied, unauthenticated strings. Phase 9 hardens storage
integrity; it does not authenticate actor identity, and no wording in
this ADR or in Task 9B/9C's descriptions implies otherwise. ADR-0009
remains the authoritative record of this limitation and its accepted
residual risk. ADR-0009's authentication-revisit trigger — authentication
must be revisited at the dashboard phase, or at any point the API becomes
reachable beyond the developer's own machine, whichever comes first — is
preserved exactly, unweakened. Phase 9 does not change API reachability
in any way, so this trigger remains dormant, not reset or newly
satisfied.

### D9 — No new API or CLI surface

Phase 9 adds no new HTTP route, no audit-viewer endpoint, no audit
verification CLI, and no widening of any existing route or script beyond
what Task 9C's narrow repository-layer error translation requires (D2) —
which itself reuses the existing bounded-error-mapping convention, never
a new HTTP status or a new CLI flag. If a genuine requirement for
operator-facing audit verification tooling is identified later, it
requires its own separately-reviewed task and is not authorized by this
ADR.

### D10 — Audit-details schema is not redesigned

`AuditEvent.details: dict[str, str]` is unchanged by Phase 9. The
planning session inspected every one of the nine current
`AuditRepository.append` call sites and found each populates `details`
only with stringified UUIDs, short enum values, or counts — no live
violation of safe-data handling exists today. Per-action typed audit
models are explicitly **not** Phase 9 scope, since current risk does not
warrant that redesign. A narrow, optional regression-guard test (asserting
every existing `details=` call site's values stay short/identifier-shaped)
may be added during Task 9D's closeout if judged cheap; it is not
required.

### D11 — Audit write ownership: no violation found; no new architecture test required

The planning session inventoried every `AuditRepository.append` call site
(nine, one per owning application service) and found no violation — no
route, adapter, or CLI script calls `append` directly, bypassing its
owning service. A new AST-based architecture test enforcing this
mechanically (mirroring Phase 8's `test_human_authority_boundary.py`
technique) is optional and non-blocking for Task 9D; it is not required
Phase 9 scope, since the current surface is small, stable, and already
manually verified, unlike the actively-growing package tree that
motivated Phase 8's equivalent test.

### D12 — Duplicate-event idempotency remains out of scope

`AuditEvent.event_id`'s existing exact-collision rejection
(`DuplicateIdentifierError`) is unchanged and sufficient for what this
project currently needs. Broader retry/request idempotency — a stable
operation id, a request/correlation id, or a global sequence — is
explicitly **not** introduced by Phase 9: no current consumer needs it,
and no client-side retry logic exists anywhere in this synchronous,
single-process system that a broader idempotency mechanism would serve.

### D13 — No provider/LLM, frontend, or Phase 10 scope

Phase 9 makes no change to `app.analyst`, any `AnalystModelProvider`
implementation, evaluation/benchmarking code, prompting, or model
configuration — audit/integrity hardening is infrastructure/governance
work at the persistence layer only. Phase 9 adds no frontend, dashboard,
audit viewer, or any other UI of any kind; Phase 10 continues to own that
scope, undefined here and untouched by this ADR.

## Consequences

- `docs/roadmap.md` gains a Phase 9 row and task-breakdown section,
  mirroring Phase 6/7/8's own format: 9A marked Complete by this task;
  9B/9C/9D marked Not started.
- `human_reviews` does not yet have database-level append-only
  enforcement, and the concurrent-terminal-review race disclosed in
  ADR-0016 D13 is not yet fixed — both remain true until Task 9B and Task
  9C, respectively, are separately planned, implemented, and merged. This
  ADR does not itself claim either guarantee exists; it authorizes the
  work that will close each gap. (2026-08-26 note: both are now
  implemented — see the "Implementation status" note under Status above.)
- ADR-0016 D20's deferral is now formally picked up by this ADR; D13's
  disclosed race is now formally owned by Task 9C. Neither ADR-0016
  section is rewritten — Task 9C, when planned, will append a one-line
  pointer to this ADR onto D13's existing text, mirroring how Task 8B
  amended ADR-0016's own D8 in place without rewriting its original
  wording.
- No new third-party dependency, CI configuration change, or
  authentication mechanism is introduced or implied by this ADR.
- Any future task that introduces cryptographic audit integrity,
  signature-based non-repudiation, a new mutating HTTP endpoint over
  audit/review data, or any weakening of the human-authority boundary
  ADR-0016 established requires its own ADR and is not authorized by this
  one.
- This ADR authorizes drafting Task 9B's and Task 9C's own plans and
  subjecting each to review before it starts, exactly as ADR-0013 required for Phase 5A, ADR-0014 for
  Phase 6, and ADR-0016 for Phase 8. It does not itself authorize any
  task, and does not itself constitute production
  readiness, accreditation, or operational deployment for any Phase 9
  component.
