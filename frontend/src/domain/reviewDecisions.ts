/**
 * Task 10F.2 -- the single, pure source of truth for the three
 * frontend-supported `HumanReview` decision values (ADR-0018 D7).
 * Previously `HumanReviewActionForm.tsx` and `api/reviews.ts` each defined
 * their own copy of this allowlist (deliberately, at the time, to keep the
 * form free of any coupling to the mutation module -- see the
 * architecture-boundary test) and relied on a test-only cross-check to
 * catch drift by hand. This module removes the duplication instead of
 * merely testing for it: both files now import from here, so the two lists
 * can no longer silently diverge.
 *
 * Deliberately excludes `"modified"` and `"pending"`: `MODIFIED` remains
 * deferred in full (it requires a complete `revised_assessment`, which
 * `api/reviews.ts`'s public request type also excludes entirely), and
 * `PENDING` is never a submittable disposition.
 *
 * Zero network, React, or mutation-orchestration imports belong here -- see
 * `frontend/src/test/architecture/approved-mutation-boundary.test.ts` for
 * the mechanical enforcement of that boundary. This module must stay safe
 * for `HumanReviewActionForm.tsx` (presentation only, zero network
 * coupling) to import.
 */

export type ReviewDecisionValue = "approved" | "rejected" | "escalated";

export interface ReviewDecisionOption {
  value: ReviewDecisionValue;
  label: string;
}

export const REVIEW_DECISION_OPTIONS: readonly ReviewDecisionOption[] = [
  { value: "approved", label: "Approve assessment" },
  { value: "rejected", label: "Reject assessment" },
  { value: "escalated", label: "Escalate assessment" },
];

/** Runtime-checkable source of truth for `ReviewDecisionValue`'s three
 * supported values, derived from `REVIEW_DECISION_OPTIONS` itself so the
 * two can never disagree. */
export const SUPPORTED_REVIEW_DECISIONS: readonly ReviewDecisionValue[] = REVIEW_DECISION_OPTIONS.map(
  (option) => option.value,
);

/** Fail-closed runtime guard: never convert an arbitrary value to
 * `ReviewDecisionValue` with an unchecked cast. Used both by
 * `HumanReviewActionForm` (every decision-setting call site, even though
 * every radio's `value` already comes from `REVIEW_DECISION_OPTIONS`
 * itself) and by `completeHumanReview` (defense-in-depth against a caller
 * that bypasses the type system before ever reaching the network). */
export function isSupportedReviewDecision(value: unknown): value is ReviewDecisionValue {
  return typeof value === "string" && (SUPPORTED_REVIEW_DECISIONS as readonly string[]).includes(value);
}
