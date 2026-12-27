# 0016. Define Phase 8: human-review provenance and authority boundary

## Status

Accepted. This ADR and its companion Phase 8 plan were
drafted after a dedicated planning session that independently re-derived
Phase 8's scope from the actual repository state rather than from the
roadmap's forward-looking prose alone; that plan was itself reviewed once
for architecture, security, and test coverage (all three PASS, three non-blocking corrections folded into
the plan) before this ADR was drafted. This ADR records Task 8A only. It
does not itself authorize starting any task — each of Tasks
8B–8F requires its own approved plan before implementation
begins, exactly as ADR-0013 required for Phase 5A's tasks and ADR-0014 for
Phase 6's.

## Context

Phase 7 (ADR-0015) closed with the analyst-evaluation/benchmarking package
complete and the full pipeline —
`synthetic scenario -> assessment -> evidence -> explanation -> claims/
citations -> HumanReviewPacket -> analyst narrative -> deterministic
grounding verification` — proven end to end. Every stage through
`GroundingVerifier` is machine-produced, decision-support output; nothing
in it may become a human decision. What the roadmap's Phase 8 intent names
"the human decision step" was assumed, going into planning, not yet to
exist.

**It already exists.** `backend/app/schemas/review.py`'s `HumanReview`,
`backend/app/review/workflow.py`'s state machine
(`submit_review()`/`current_disposition()`/`is_finalized()`), and
`backend/app/services/reviews.py`'s application services have implemented
human approve/modify/reject/escalate authority over `Assessment` since
Phase 2 (ADR-0007), persisted since Phase 3B, and exposed over HTTP since
Phase 3A. `docs/architecture.md`'s "Human-facing fail-closed composition"
section states plainly, after Phase 6 and Phase 7 both: *"Human
approval/disposition — the existing, unmodified Phase 2 review workflow...
entirely separate from, and never influenced by, verification
eligibility."* Phase 5A (ADR-0013) went further and deliberately made
`HumanReviewPacket` **read-only** with respect to that workflow — its own
module docstring states it "never calls `submit_review()` and never
constructs a `HumanReview` itself," a correction imposed by
`architecture-reviewer` during Task 5A-4B specifically to prevent the
packet from becoming a second, competing decision surface.

A literal reading of Phase 8's roadmap-intent prose — a new "verified
review material → human Accept/Reject/Modify decision" step, with its own
decision aggregate, persistence, repository, and service — would therefore
build a **second, parallel, competing implementation of authority this
project already has, already tested, already audited, and already
committed to as "unmodified" in three subsequent phases' own
documentation.** This ADR exists to state, once and permanently, why that
is not Phase 8's scope, and to authorize the narrower, additive work that
actually closes the real gap this planning session found: a genuine
provenance disconnect between a `HumanReview` decision and the specific
composed `HumanReviewPacket` (and, through it, any `AnalystOutput`/
`VerificationResult`) a reviewer was looking at when they decided, plus a
handful of consistency gaps (no CLI for the review-write path; a decision
made after a packet was built is invisible when reading that packet back
through its own build-time-snapshot fields).

## Decision

Define **Phase 8 — human-review provenance and authority boundary** as the
next roadmap phase after 7, decomposed into six tasks (8A, this ADR, plus
8B–8F, each requiring its own approved plan before it starts): 8B (schema/service/repository-interface/error contract
widening), 8C (persistence — one migration), 8D (`complete_review.py` CLI),
8E (existing read/API-surface widening, no new route), 8F (tests and
documentation closeout).

**Amendment (Task 8B, 2026-08-22): Task 8C absorbed into Task 8B.** Per an
explicit user decision made during Task 8B's own planning session (see
the phase plan §8B.0), the
standalone Task 8C described above was absorbed into a single combined
Task 8B rather than shipped as a later, separate task — closing a
Postgres silent-persistence-loss gap by construction, with no commit
boundary where `HumanReview.reviewed_packet_id` is accepted by the
application layer but silently dropped by the production adapter. The
six-task decomposition immediately above is retained as the historical
record of the original decision; the delivered task breakdown is now five
tasks (8A, combined 8B+8C, 8D, 8E, 8F), not six. See D18 below for the
corresponding persistence-ownership correction.

### D1 — `HumanReview`/`app.review.workflow` is the permanent human-authority boundary

`app.schemas.review.HumanReview`, `app.review.workflow`'s state machine,
and `app.services.reviews`'s application services **remain, and are
hereby formally confirmed as, the sole authoritative human-decision
mechanism for every current and future composed review artifact this
project produces** — `Assessment` directly today, and through it,
transitively, every richer artifact (`HumanReviewPacket`, `AnalystOutput`,
`VerificationResult`, any future artifact) built on top of an `Assessment`.
This decision forecloses future re-litigation of "should this be a new
aggregate": it should not, and Phase 8 does not build one.

### D2 — `Assessment` remains the review target

`Assessment` — never `HumanReviewPacket`, and never a new aggregate —
remains the object a `HumanReview` disposes of. Not every reviewable
`Assessment` has a `HumanReviewPacket` (the packet requires Phase 5A's
retrieval/explanation pipeline to have already run); making the packet the
decision target would silently narrow human-review eligibility, which
`docs/safety-and-scope.md`'s "Human authority" constraint does not permit.

### D3 — `HumanReviewPacket` remains read-only composition/view state

`HumanReviewPacket` continues, unchanged, to never call `submit_review()`
and never construct a `HumanReview`. Nothing in Phase 8 reverses Task
5A-4B's architecture-review correction.

### D4 — No machine-produced artifact may create or imply human authorization

`AnalystOutput`, `VerificationResult`, any `app.analyst_evaluation`
benchmark or comparison output, and any current or future
`AnalystModelProvider` implementation (deterministic or real) **cannot
construct a `HumanReview`, cannot set any `ReviewStatus` value, and cannot
cause one to be inferred.** A `VerificationResult.overall_status` of
`PASSED`/`PASSED_WITH_UNVERIFIED_PROPERTIES` makes an `AnalystOutput`
*eligible* for default human-facing composition; it is never, and must
never become, equivalent to a human decision. This restates
`docs/architecture.md`'s existing "Eligible machine output is not
equivalent to human-approved output" invariant and extends it explicitly
to Phase 8's own additions (D5–D6 below), which are metadata-only and
create no new path by which a machine could satisfy this restriction.

### D5 — Rejected: a duplicate decision aggregate

Phase 8 explicitly does **not** create `HumanReviewDecision`,
`OperatorDecision`, `ReviewDispositionRecord`, or any equivalent second
decision aggregate, table, repository, or application service. Reasons,
recorded here so a future session does not need to re-derive them:

- `HumanReview` already exists, is already frozen/validated, is already
  persisted (`human_reviews`, Phase 3B), and is already audited
  (`approved_event`/`modified_event`/`rejected_event`/`escalated_event`,
  Phase 2).
- It already supports `APPROVED`/`MODIFIED`/`REJECTED`/`ESCALATED` with
  exactly the field-presence and transition rules Phase 8's roadmap intent
  independently re-describes.
- A second aggregate deciding the same or an overlapping question would
  create conflicting authority semantics — two places an implementer, a
  future dashboard, or a future auditor would have to reconcile to answer
  "was this assessment approved," with no principled way to keep them in
  sync.

### D6 — `HumanReview.reviewed_packet_id`: additive provenance, not a decision target

Authorize one new, nullable field:

```python
# app/schemas/review.py
class HumanReview(BaseModel):
    ...
    reviewed_packet_id: UUID | None = None
```

Purpose: record which `HumanReviewPacket`, if any, the human was reviewing
when the `HumanReview` was made — the literal "verified review material"
provenance link the roadmap's Phase 8 intent prose describes, attached to
the already-authoritative decision record rather than requiring a second
one. It is:

- optional — a `HumanReview` may still be made with no packet reference at
  all, exactly as today;
- provenance only — it is metadata about what the human looked at, never
  itself a decision, a gate, or a grant of authority;
- never a precondition — see D12;
- never a mutation of the packet it references — `HumanReviewPacket`
  remains frozen; nothing about this field makes it writable;
- never a change to `ReviewStatus` semantics — see D7.

### D7 — Packet-ownership validation; fail-closed when unavailable

When `reviewed_packet_id` is supplied to `CompleteAssessmentReview`:

- the referenced `HumanReviewPacket` must exist — a missing packet is the
  existing `RecordNotFoundError` (`app.repositories.errors`), the standard
  repository-miss error, no new error type needed for that case;
- if that packet's own `assessment_id` is not `None`, it must equal the
  `assessment_id` being reviewed — a mismatch is a new, bounded typed
  error, `ReviewedPacketOwnershipError` (`app.repositories.errors`,
  subclassing `RepositoryError`, mirroring the existing
  `OwnershipIntegrityError`/`ExplanationAggregateError` naming and
  docstring convention);
- **if `reviewed_packet_id` is supplied but the packet-repository
  dependency was not injected into `CompleteAssessmentReview`, the
  operation MUST fail closed — it must never silently persist an
  unvalidated `reviewed_packet_id`.** (This restates a correction
  `test-auditor` made explicit during the Phase 8 planning review: the
  previously-implicit "decided at implementation time" language is
  resolved here, permanently, as fail-closed, not as an implementation
  detail left open.)

`CompleteAssessmentReview` gains one new optional constructor parameter,
`human_review_packets: HumanReviewPacketRepository | None = None`, used
only for this validation — the exact "optional-injection, additive"
pattern `GetHumanReviewPacket` already established for
`analyst_outputs`/`verification_results`, applied here for the first time
to a *write* path rather than a read path, with the added fail-closed rule
above precisely because a write path's silent-success failure mode is more
consequential than a read path's silent-`None` one.

### D8 — Current-decision fresh read widening

Authorize widening `GetHumanReviewPacket` (`app.services.review_packet`)
with one new optional constructor parameter,
`reviews: ReviewRepository | None = None`, and one new, additive seventh
tuple element on its return: the latest `HumanReview | None`, resolved
fresh from `ReviewRepository.list_for_assessment(packet.assessment_id)` at
read time — not the packet's own frozen, build-time-snapshot `decision`/
`reviewer_id`/`rationale`/`decided_at` fields.

Purpose: close a real staleness gap. `HumanReviewPacket.decision` and its
sibling fields are populated once, at packet-build time, from whatever
`HumanReview` existed *then*; because the packet is frozen and never
rebuilt, a decision made *after* the packet was built is invisible when
reading that packet back through its own fields today. This widening does
not rebuild, version, or mutate the frozen packet — it returns the current
decision as a separate value alongside it, a read/composition concern
only, consistent with D3.

**Amendment (Task 8B, 2026-08-22): D8's mechanism corrected.** The
"seventh, additive tuple element" text above is factually wrong —
`GetHumanReviewPacket.execute()`'s return is a fixed-arity 6-tuple unpacked
positionally at seven confirmed call sites (including one integration test
asserting `len(result) == 6`), so a literal seventh element is not
additive; it breaks every one of them. Task 8B implements the *capability*
this decision authorizes — an optional `reviews: ReviewRepository | None
= None` constructor injection plus a current-decision-fresh read — via a
new, separately-callable method, `GetHumanReviewPacket.get_current_review
(assessment_id) -> HumanReview | None`, instead. `execute()`'s 6-tuple
return is unchanged by Task 8B. Callers that want the staleness-gap fix
call `get_current_review` themselves once they are ready to (Task 8D/8E,
when those call sites are touched anyway). Only this mechanism sentence is
corrected; the underlying decision (close the staleness gap via an
additive, read-only widening) stands unmodified.

### D9 — Decision semantics: existing vocabulary, no new enum

No new decision vocabulary is introduced. The roadmap's Phase 8 intent
prose maps directly onto the existing `ReviewStatus` enum:

| Roadmap term | Existing contract |
|---|---|
| ACCEPT | `ReviewStatus.APPROVED` |
| MODIFY | `ReviewStatus.MODIFIED` |
| REJECT | `ReviewStatus.REJECTED` |

`ReviewStatus.ESCALATED` — the only non-terminal disposition, predating
this ADR and outside the roadmap's ACCEPT/REJECT/MODIFY framing — is left
entirely unredesigned by Phase 8.

### D10 — Modification semantics: `revised_assessment` preserved, no field-patch endpoint

`HumanReview.revised_assessment` (a whole new, frozen `Assessment`, with
`evidence_ids`/`subject_entity_ids`/`assessment_id`-reuse already denied by
`submit_review()`'s existing `InvalidAssessmentRevisionError` check)
remains the authoritative MODIFY mechanism. Phase 8 does **not** add
`corrected_label`, `corrected_priority`, a JSON-patch endpoint, or any
narrower field-allowlist alongside it. This mechanism already satisfies
"bounded, not a generic patch endpoint": every field of `revised_assessment`
is already Pydantic type/enum/range-validated, and the two fields a human
modification must not touch are already enforced. A future Phase 10
dashboard may present a smaller field-diff *view*; that is presentation
only and requires no new domain contract here.

### D11 — Rationale requirement unchanged

`rationale: SafeText` remains required on every `HumanReview` regardless of
disposition — there is no path to construct one without it, and Phase 8
does not weaken this for `APPROVED` or any other disposition.
`escalation_reason` remains additionally required for `ESCALATED` only,
unchanged.

### D12 — Actor identity: caller-supplied identifier, not authenticated identity

`reviewer_id: str` remains a caller-supplied string, **not** a verified,
authenticated identity — this ADR states that accurately and does not
imply otherwise anywhere in Phase 8's contracts, documentation, or tests.
This is ADR-0009's already-accepted residual risk ("a review recorded
through the API is not evidence that a specific human made the decision"),
unchanged by Phase 8. **ADR-0009's authentication revisit trigger remains
live and is not reset, weakened, or silently carried forward by this ADR:
authentication must be revisited at the dashboard phase, or at any change
that makes the API reachable beyond the developer's machine, whichever
comes first.** This is the second time `POST /assessments/{id}/reviews`
has been widened (D14) without an accompanying authentication story; that
fact does not change the trigger, and is recorded here so it is not lost
track of when the trigger becomes live.

### D13 — State machine unchanged

Terminal: `APPROVED`, `MODIFIED`, `REJECTED`. Non-terminal: `ESCALATED`
(the only disposition permitting a further review round). No revision or
supersession workflow is introduced; no terminal-state rewrite path
(`ACCEPT -> MODIFY`, `REJECT -> APPROVE`) is introduced. A future
reconsideration workflow, if ever needed, requires its own ADR.

**Pre-existing gap, disclosed, not fixed here:** `human_reviews`
(`backend/app/db/models.py`) carries no database-level uniqueness or
exclusion constraint preventing two concurrent `CompleteAssessmentReview`
calls from both observing a non-finalized `Assessment` (under the current
`READ COMMITTED` transaction isolation) and both persisting a terminal
`HumanReview` row for the same `assessment_id` — a check-then-insert
(TOCTOU) race. This predates Phase 8 (it has existed since Phase 3B); Phase
8 does not introduce it, does not worsen it, and does not fix it. One
authoritative decision per assessment is enforced at the application layer
only today, not the database layer — this ADR states that plainly rather
than implying a guarantee that does not exist. Fixing it (a partial unique
index, or `SELECT ... FOR UPDATE` in the existing critical section) is
future work requiring its own task, not part of Phase 8's bounded scope.

**Resolved by ADR-0017 Task 9C**: a PostgreSQL partial unique index
(`uq_human_reviews_one_terminal_per_assessment`) now closes this race at
the database layer — see ADR-0017 D2.

### D14 — Analyst/verifier non-gating

**Human authority is not gated by analyst-narrative generation or
verification, in any state.** A human may review an `Assessment`/
`HumanReviewPacket` when: no analyst narrative has ever been generated for
it; generation was attempted and failed (any `FailureCategory`); the
verifier ran and returned `FAILED`; the verifier returned
`PASSED_WITH_UNVERIFIED_PROPERTIES`; or the narrative is fully verified and
available. `reviewed_packet_id` (D6) is optional metadata the human may
supply about what they referenced — never a prerequisite for deciding at
all. This is already true today (the review-write path has zero dependency
on `app.analyst` anything); this ADR preserves it exactly and states it as
a permanent invariant, not an incidental current behavior: **the LLM must
never become a mandatory gateway to human decision authority.**

### D15 — Machine-cannot-decide architecture boundary

Task 8F must add a mechanical architecture-boundary test proving that
`app.analyst`, `app.analyst.providers` (including
`app.analyst.providers.anthropic`), and `app.analyst_evaluation` never gain
an import or attribute-access path to the human-review write side. The
test must name, and guard against, **all four** of the following targets
— not a subset:

- `app.review.workflow`
- `app.orchestration.pipeline` (the actual intermediate call site —
  `CompleteAssessmentReview.execute()` calls
  `app.orchestration.pipeline.review_assessment()`, which calls
  `app.review.workflow.submit_review()`; a boundary test naming only the
  first and third of these four would have a blind spot against a future
  refactor that routes a new call path through
  `app.orchestration.pipeline` without going through
  `app.services.reviews`)
- `app.services.reviews`
- `ReviewRepository`

mirroring `backend/tests/unit/analyst_evaluation/test_isolation.py`'s
AST-based import-scan technique, extended (per the Phase 8 plan's
test-auditor-reviewed correction) to a `pkgutil`-style traversal across
the named packages rather than a single module's own source, since the
protected surface here spans multiple packages rather than one module.
This test is not implemented by this ADR; it is Task 8F's required
deliverable.

### D16 — HTTP surface: widen the existing route only, no new mutation surface

`POST /assessments/{id}/reviews` (`backend/app/api/v1/routes/reviews.py`),
which predates the read-only-HTTP convention that hardened starting Phase
4B, may be widened to accept the optional `reviewed_packet_id` on its
existing request DTO. **No new mutating HTTP route is authorized by this
ADR, for this or any future purpose.** This is legacy-surface
compatibility for one already-existing endpoint — adding one optional,
non-authority-expanding field to a reference an already-existing object —
not a reversal of, or a new precedent against, the GET-only convention
every HTTP surface since Phase 4B has followed for new work. Any future
phase wanting a new mutating HTTP endpoint requires its own ADR; this one
does not authorize it by implication.

### D17 — CLI scope: `complete_review.py` only

Authorize exactly one new CLI script in Task 8D:
`backend/scripts/complete_review.py`, providing CLI parity for the actual
human Accept/Reject/Modify action — the one Phase 2 write action with no
CLI entry point today, an inconsistency with every phase since 4B.
`start_review.py`/`submit_for_review.py` (CLI parity for the other two
Phase 2 write actions, also HTTP-only today) are **not** authorized as
required Phase 8 scope; they are recorded as deferred, non-required
additions, to be authorized by a later plan only if concrete evidence
justifies them.

### D18 — Persistence

Authorize one nullable column on the existing `human_reviews` table:

```sql
ALTER TABLE human_reviews
  ADD COLUMN reviewed_packet_id UUID NULL
    REFERENCES human_review_packets(packet_id);
CREATE INDEX ix_human_reviews_reviewed_packet_id
  ON human_reviews (reviewed_packet_id);
```

No new table, no new repository Protocol, no new sibling `UnitOfWork`, no
new decision aggregate. This is a genuine cross-repository-bundle foreign
key — `human_reviews` belongs to the original Phase 3A/3B
`RepositoryBundle`; `human_review_packets` belongs to the Phase 5A
`RetrievalRepositoryBundle` — but both already share one physical
PostgreSQL schema and one `SQLAlchemy` `MetaData` object, so this is
mechanically sound. It is a **one-directional exception** to
`docs/architecture.md`'s note that the original six Phase 3A/3B tables are
deliberately FK-less: a *later*-phase table (`human_reviews`, now) gaining
a reference *into* a table defined by a still-later phase
(`human_review_packets`, Phase 5A) — never the reverse, and never a
dependency the original six tables gain on each other. This mirrors the
general precedent `db/evaluation_models.py` already set ("real FKs, a
deliberate new precedent over the FK-less existing six"): it is not a new
kind of exception to the original FK-less convention. It is, however (per
`architecture-reviewer`'s Task 8A review note), the first *specific
instance* of that exception running in this direction — one of the
original six Phase 3A/3B tables gaining a reference into a table defined
by a still-later phase, rather than a later-phase table referencing
another later-phase table as `evaluation_models.py`'s own FKs do. Both
framings are accurate; a future reader should not read "not a new one" as
claiming no directional novelty at all. This ADR authorizes the design;
**Task 8C's implementation was absorbed into the combined Task 8B (see the
amendment to the "Decision" section above) — the migration, the
`db/models.py` column/FK/index, and the `adapters/postgres/mappers.py`
widening were all delivered in that one combined task's commit, not as a
separate later task.**

### D19 — Audit: existing mechanism, no new event type

No new `AuditAction` member. No new audit subsystem. The existing
`approved_event`/`modified_event`/`rejected_event`/`escalated_event`
wrappers, and the existing exactly-once `await self._audit.append(...)`
call already inside `CompleteAssessmentReview.execute()`, are unchanged in
shape. When `reviewed_packet_id` is present, it is added to the event's
already-existing `details: dict[str, str]` field (already used for
`review_id`) — additive data in an existing field, not a schema change to
`AuditEvent`. This ADR does not claim any new append-only guarantee for
`human_reviews` itself (see D20).

### D20 — Phase 9 boundary

Explicitly deferred to Phase 9, not touched by Phase 8: stronger audit-log
immutability, any new database-level append-only trigger, and any
hardening of `f67b4e782d5f_audit_immutability.py` or its pattern. Phase 8's
one migration adds a plain nullable, indexed, foreign-keyed column to
`human_reviews` — a table that has never carried append-only triggers
(only `audit_events`/`generation_attempts`/`verification_results` do) —
and this ADR does not change that.

### D21 — Phase 10 boundary

No frontend of any kind — no React, Streamlit, Next.js, HTML/CSS, or UI
form. Phase 8 produces backend contracts only (one schema field, one
migration, two widened services, one CLI script, widened DTOs) that a
future dashboard phase can call; none of them is presentation.

### D22 — No automatic learning from human feedback

`HumanReview` data, including the new `reviewed_packet_id` provenance
link, may become useful to a later, separately-scoped offline evaluation
or training dataset. **Phase 8 implements no automatic retraining, no
RLHF/RLAIF, no online learning, no fine-tuning, and no model
self-modification of any kind.** Human feedback is recorded by this phase,
never automatically learned from by it.

### D23 — Safety-and-scope reaffirmation

Every constraint in `docs/safety-and-scope.md` is reaffirmed, unweakened,
by Phase 8: this remains a synthetic, research-prototype system; human
authority over every consequential assessment remains final and
unautomated; no autonomous operational response, targeting, or action
executor exists or is introduced; no provider or verifier may create or
imply a `HumanReview` (D4); `rationale`/`escalation_reason` remain
untrusted, `SafeText`-validated stored data, never automatically inserted
into any LLM/prompt path; and nothing in this phase constitutes an
operational-validity or production-readiness claim for any component.

## Consequences

- `docs/roadmap.md` gains a Phase 8 row (8A planned/in progress; 8B–8F not
  yet started), and its "Later phases" row is unaffected (frontend
  dashboard and MCP exposure remain undefined).
- `docs/architecture.md` gains a concise Phase 8 section documenting D1–D9,
  D14–D18 above, mirroring the Phase 6/7 section style.
- `docs/review-workflow.md` documents the optional `reviewed_packet_id`
  provenance addition (D6–D8) while its existing state-machine and
  `revised_assessment` documentation stays unchanged (D9–D10, D13).
- `docs/safety-and-scope.md` gains a Phase 8 boundary section restating
  D12/D14/D22/D23.
- `docs/open-questions.md` records this session's resolved planning
  questions (human-authority target, duplicate-aggregate rejection,
  `reviewed_packet_id` strategy, analyst/verifier non-gating, HTTP
  widening strategy, CLI scope, no-automatic-learning boundary) and keeps
  genuinely open items open (authentication implementation at its trigger;
  the pre-existing TOCTOU race; Phase 9 hardening details; Phase 10
  presentation design).
- Any future task or phase that introduces a second human-decision
  aggregate, a new mutating HTTP endpoint, automatic retraining from
  `HumanReview` data, or any mechanism by which machine output could
  satisfy or bypass D4's restriction requires its own ADR and is not
  authorized by this one.
- This ADR authorizes drafting Tasks 8B–8F's own plans and subjecting each
  to review before it starts, exactly as
  ADR-0013 required for Phase 5A and ADR-0014 for Phase 6. It does not
  itself authorize any task, and does not itself
  constitute production readiness, accreditation, or operational
  deployment for any Phase 8 component.
