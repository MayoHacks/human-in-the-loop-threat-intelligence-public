# Human-review workflow

Every `Assessment` produced by the scoring engine defaults to
`review_status=PENDING` and `human_approved=False` (both fixed at the type
level -- see `app.schemas.assessment.Assessment`). Nothing in this system
can construct an `Assessment` that claims to be human-approved; approval is
only ever conveyed by a separate `HumanReview` record
(`app.schemas.review.HumanReview`), produced by
`app.review.workflow.submit_review()`.

## Dispositions

| Disposition | Required fields | Terminal? |
|---|---|---|
| `APPROVED` | `reviewer_id`, `rationale`, `reviewed_at` | Yes |
| `MODIFIED` | above, plus `revised_assessment` (a whole new `Assessment`) | Yes |
| `REJECTED` | above | Yes |
| `ESCALATED` | above, plus `escalation_reason` | **No** |

`ESCALATED` is the only non-terminal disposition -- it is the sanctioned way
to open a new review round (e.g. handing off to a senior analyst). Field
presence per disposition (`revised_assessment` for MODIFIED,
`escalation_reason` for ESCALATED) is enforced by `HumanReview`'s own
pydantic validators; submitting the wrong combination raises a
`pydantic.ValidationError` before a review is ever constructed.

## State machine

State is never stored on `Assessment` itself -- it's derived from the full
review history every time, via `app.review.workflow.current_disposition()`
(latest review's `decision`, or `PENDING` if the history is empty) and
`is_finalized()` (`True` iff the latest decision is `APPROVED`, `MODIFIED`,
or `REJECTED`).

```mermaid
stateDiagram-v2
    [*] --> PENDING: create_assessment()
    PENDING --> AWAITING_REVIEW: submit_for_review()
    AWAITING_REVIEW --> IN_REVIEW: begin_review() / start_review()
    IN_REVIEW --> APPROVED: submit_review(APPROVED)
    IN_REVIEW --> MODIFIED: submit_review(MODIFIED, revised_assessment=...)
    IN_REVIEW --> REJECTED: submit_review(REJECTED)
    IN_REVIEW --> ESCALATED: submit_review(ESCALATED, escalation_reason=...)
    ESCALATED --> IN_REVIEW: begin_review() / submit_review() [new review round]
    APPROVED --> [*]
    MODIFIED --> [*]
    REJECTED --> [*]
```

`submit_review()` (`app.review.workflow`) enforces the transition-level
rules a schema validator alone can't see, since it needs both the review
history and the original `Assessment`:

- **`AssessmentAlreadyFinalizedError`** -- raised if the latest disposition
  is already terminal. Only `ESCALATED` permits a further review.
- **`NonMonotonicReviewTimestampError`** -- raised if a new review's
  `reviewed_at` is not strictly after the latest existing review's
  `reviewed_at`, so the history always has an unambiguous chronological
  order.
- **`InvalidAssessmentRevisionError`** -- raised for a `MODIFIED` disposition
  whose `revised_assessment` changes `evidence_ids` or `subject_entity_ids`
  from the original, or reuses the original's `assessment_id`. Without this
  check, a "modification" could silently fabricate new evidence linkage
  with no traceable provenance trail -- exactly what
  [`safety-and-scope.md`](safety-and-scope.md)'s traceability mandate
  forbids.

All three subclass `app.review.errors.ReviewError`, which subclasses the
shared `app.errors.DomainError`.

## Representing a modification

A `MODIFIED` disposition never mutates the original `Assessment` (it's
frozen and couldn't be mutated even if something tried). Instead,
`HumanReview.revised_assessment` carries a whole new `Assessment` instance:

- Own `assessment_id`, distinct from the original's.
- `human_approved` and `review_status` are still hard-`False`/`PENDING` --
  approval is conveyed by the enclosing `HumanReview.decision`, never by any
  `Assessment` field, original or revised.
- Lineage back to the original is carried via the existing
  `Provenance.transformation_chain` list (e.g. appending
  `"human-revised-by:{reviewer_id}"`), rather than a new foreign key --
  reusing the field Phase 1 already designed for exactly this purpose.
- `generated_at` is set to the review timestamp; `model_version` is
  conventionally `f"{original.model_version}+human-revised"` so it's
  self-describing and doesn't look like unmodified rules-engine output.

Reusing the full `Assessment` schema for the revision (rather than a sparse
field-diff structure) means every existing `Assessment` validator applies
for free, and a future frontend can render two full assessments and diff
them generically instead of needing bespoke patch-rendering.

## Reviewed-packet provenance (Phase 8)

ADR-0016 authorizes one additive, optional field on `HumanReview`:
`reviewed_packet_id: UUID | None`, recording which `HumanReviewPacket` (if
any) the reviewer was looking at when they made the decision. This is
**provenance only**, added and implemented by Task 8B:

- Optional. A `HumanReview` may still be made with no packet reference, as
  today — nothing above this section changes.
- Never a decision target and never a gate: `HumanReviewPacket` remains a
  read-only composition/view artifact (see `docs/architecture.md`'s
  Phase 8 section); a human may decide with or without ever having built
  or referenced one.
- Validated, when supplied, against the referenced packet's existence and
  (if the packet has one) its own `assessment_id` matching the assessment
  under review — a missing packet is the existing `RecordNotFoundError`; a
  mismatch is a new `ReviewedPacketOwnershipError`. If the field is
  supplied but the packet repository is not available to
  `CompleteAssessmentReview`, the operation fails closed rather than
  silently persisting an unvalidated reference.
- Does not change any state machine, disposition, or field-presence rule
  documented above — `decision`/`rationale`/`revised_assessment`/
  `escalation_reason` semantics are entirely unaffected.

Separately, `GetHumanReviewPacket` (`app.services.review_packet`) gained an
optional `reviews: ReviewRepository | None = None` constructor parameter
and one new, separately-callable method, `get_current_review(assessment_id)
-> HumanReview | None`, which resolves the *current* `HumanReview` for a
packet's assessment fresh at read time (from
`ReviewRepository.list_for_assessment`, latest-by-`reviewed_at` wins)
rather than relying only on the packet's own build-time-snapshot
`decision`/`reviewer_id`/`rationale`/`decided_at` fields (which stay
populated exactly as they are today, from whatever review existed when the
packet was built — see `app.schemas.claims.HumanReviewPacket`'s
docstring). `execute()`'s own return shape is unchanged — still the
existing 6-tuple; `get_current_review` is an additional method, not a
seventh tuple element. This closes a staleness gap: a decision made after a
packet was built is otherwise invisible when reading that packet back.
Returns `None` if no `ReviewRepository` was injected at construction, or if
the assessment has no reviews yet.

See
[`adr/0016-define-phase-8-human-review-provenance-and-authority-boundary.md`](adr/0016-define-phase-8-human-review-provenance-and-authority-boundary.md)
for the full decision record.
