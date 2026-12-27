# 0007. Deterministic rule-based scoring, and a pure-function review/audit workflow

## Status

Accepted. One Consequences bullet is clarified (not superseded) by ADR-0009
(2026-07-20) — a phase label only; the decision is unchanged.

## Context

Phase 2 needed to deliver the first end-to-end vertical slice: a validated
synthetic event scored into a draft assessment, routed through human review
(APPROVE/MODIFY/REJECT/ESCALATE), with a complete audit trail. Two design
questions had to be settled before writing any code:

1. **How is "deterministic, provider-independent scoring" implemented?**
   ADR-0003 already requires a `RiskModel` interface implemented first by a
   deterministic mock before any real ML/LLM provider exists. Phase 2 is
   that mock -- but it needed to be a genuine, documented rule-based scorer
   producing real signal (not literally a fixed constant), while staying
   swappable behind the same interface.
2. **How is review/audit state tracked without a database?** Phase 2
   explicitly excludes production database integration (Postgres/persistence
   is a later phase; see `docs/open-questions.md`), but the review workflow
   still needs "current disposition" and "is this assessment already
   finalized" logic, and the audit trail needs an append-only guarantee.

## Decision

**Scoring** (`backend/app/scoring/`): a `RiskModel` Protocol
(`interfaces.py`) is implemented by `RuleBasedRiskModel` (`rules.py`), which
delegates to a pure function `compute_assessment(event, evidence, entities,
ruleset, *, generated_at) -> Assessment`. All tunable weights and thresholds
live in a versioned, frozen `RiskRuleset` model (`ruleset.py`) rather than as
inline constants -- swapping rulesets changes scoring behavior without
touching `rules.py`. The function is pure: no randomness, no wall-clock
reads, no I/O. `Assessment.model_version` is always set to `ruleset.version`,
making it the single source of truth that audit events later propagate as
`ruleset_version`.

`RISK_TIER_LOW_MAX`/`MODERATE_MAX`/`HIGH_MAX` and `risk_tier_for_score()` in
`app.schemas.assessment` (Phase 1) are deliberately left untouched and
reused as-is -- they're a pinned Phase 1 contract, and moving them into
`RiskRuleset` would invert the schemas→scoring dependency direction for no
real benefit. "Configurable thresholds" in Phase 2 means the scoring
*inputs* (factor weights, confidence/uncertainty parameters), not the risk
tier bands themselves.

**Review and audit** (`backend/app/review/`, `backend/app/audit/`,
`backend/app/orchestration/`): everything is a pure function over
caller-supplied data. `review.workflow.submit_review()` takes the full prior
review history as an explicit argument and returns a new `HumanReview`;
nothing is stored internally. `audit.log.AuditLog` is a frozen pydantic
model backed by a tuple with a single `appended()` method that returns a new
log -- append-only by construction, not by convention, without needing a
database. `audit.service.record_event()` is the single construction path
for every `AuditEvent` (per ADR-0004's "audit module exposes only
`record_event()`"), with seven named wrappers (one per required event type)
layered on top for self-documenting call sites.
`orchestration.pipeline` composes scoring + review + audit into the four
lifecycle steps (`create_assessment`, `submit_for_review`, `begin_review`,
`review_assessment`), matching ADR-0002's rule that orchestration depends
only on interfaces, never a concrete provider.

A human-reviewed **modification** is represented as a whole new `Assessment`
instance (`HumanReview.revised_assessment`), not a patch or field-diff
structure -- this reuses every existing `Assessment` validator for free and
lets a future frontend diff two full assessments generically. Lineage back
to the original is carried via the existing `Provenance.transformation_chain`
field rather than a new foreign key. `review.workflow.submit_review()`
additionally rejects a `revised_assessment` that changes `evidence_ids`,
`subject_entity_ids`, or reuses the original's `assessment_id`
(`InvalidAssessmentRevisionError`) -- a schema validator alone can't see the
original assessment to catch this, so it's enforced at the workflow layer.

## Consequences

- Two calls to `compute_assessment()` with identical inputs and ruleset
  always produce identical output, satisfying the "deterministic scoring"
  requirement without any test needing to control for randomness or time.
- The scoring, review, and audit modules have zero dependency on a database
  or any persistence layer -- Phase 3's persistence work can wrap these pure
  functions in a repository layer without changing their logic or tests.
  (Clarified 2026-07-20 by ADR-0009: the repository layer is Phase 3A and
  the persistence backend is Phase 3B. The claim itself is unchanged and
  still holds; only the phase label was imprecise.)
- `AssessmentAlreadyFinalizedError` / `InvalidAssessmentRevisionError` /
  `NonMonotonicReviewTimestampError` (all in `app.review.errors`, all
  subclassing the shared `app.errors.DomainError`) give a future API layer
  one place to map every review-workflow violation to an HTTP status.
- `AuditEvent` gained new required (`actor_type`) and optional
  (`previous_state`, `new_state`, `reason`, `ruleset_version`) fields, and
  `AuditAction` gained four new members (`SUBMITTED_FOR_REVIEW`,
  `REVIEW_STARTED`, `APPROVED`, `MODIFIED`) -- a deliberate, minor extension
  of Phase 1's audit schema, since Phase 1 explicitly left it as a stub for
  this phase to build on.
- Database-level audit-immutability enforcement (ADR-0004's remaining open
  item) is still deferred -- there is no database in this phase to enforce
  it against. `AuditLog`'s append-only guarantee is structural at the
  Python-object level only, not persisted.
