import { apiFetch } from "./client";
import type { HumanReview } from "./assessments";
import type { ReviewDecisionValue } from "../domain/reviewDecisions";
import { SUPPORTED_REVIEW_DECISIONS, isSupportedReviewDecision } from "../domain/reviewDecisions";

/**
 * Task 10E.3 approved `HumanReview` mutation API helper (ADR-0018 D7/D9;
 * Task 10E.1-10E.2's CORS widening covers this same route).
 *
 * This module exposes exactly one runtime function, `completeHumanReview`,
 * and it issues exactly one request: `POST /api/v1/assessments/
 * {assessment_id}/reviews` -- the only backend mutation route this
 * dashboard is authorized to call. Two other, pre-existing,
 * already-unauthenticated review-lifecycle routes
 * (`.../submit`, `.../reviews/start`) are technically reachable under the
 * same method/origin CORS policy (CORS is not route-specific), but this
 * repository's frontend restricts *application* code to the one approved
 * route at this layer instead -- see `frontend/src/test/architecture/
 * approved-mutation-boundary.test.ts` for the mechanical, repository-wide
 * enforcement that no other mutating call exists anywhere in production
 * source.
 *
 * The decision union (`Task10EReviewDecision`) deliberately excludes
 * `"modified"` and `"pending"`: `MODIFIED` remains deferred in full
 * (ADR-0018 D7) -- it requires constructing a complete `revised_assessment`,
 * which this helper's public request type also excludes entirely -- and
 * `PENDING` is never a submittable disposition. The backend's own
 * `ReviewStatus` is therefore intentionally not reused wholesale here.
 *
 * This module makes no decision of its own: `decision` is always the
 * caller's explicit argument, never derived from risk score/tier, analyst
 * output, verification status, packet content, or `Assessment.
 * review_status`/`human_approved` (both structurally frozen and never a
 * live signal, see `assessments.ts`). No default, no inference, and no
 * client-side transition-legality check -- every rule is re-validated
 * server-side exactly as it is for every existing caller (ADR-0018 D8).
 *
 * No retry, no polling, no optimistic state: the caller must treat the
 * awaited return value (or a thrown `ApiError`) as the only source of
 * truth, and should refetch `listAssessmentReviews`/audit history
 * afterward rather than locally project this response into other UI
 * state. Mutation lifecycle/confirmation/conflict UX (Task 10E.6) lives in
 * `AssessmentDetailPage.tsx`, the sole production caller of this module.
 *
 * `completeHumanReview` also enforces a runtime, fail-closed guard on
 * `request.decision` (`isSupportedReviewDecision`/
 * `SUPPORTED_REVIEW_DECISIONS`, both now sourced from
 * `../domain/reviewDecisions` -- Task 10F.2 removed this module's own
 * previously-duplicated copy) before ever calling `apiFetch`: a caller that
 * bypasses the type system (e.g. via an unchecked cast) can never reach the
 * network with an unsupported decision value.
 */

/** Task 10E's frontend decision allowlist (ADR-0018 D7), re-exported under
 * its original name for existing importers. `"modified"` and `"pending"`
 * are deliberately excluded -- see this module's docstring and
 * `../domain/reviewDecisions`, the single source of truth as of Task
 * 10F.2. */
export type Task10EReviewDecision = ReviewDecisionValue;

export { SUPPORTED_REVIEW_DECISIONS };

/**
 * Public request shape for `completeHumanReview`. Mirrors the backend's
 * `CompleteReviewRequest` (`backend/app/api/v1/schemas/reviews.py`)
 * field-for-field, EXCEPT:
 *
 * - `assessment_id` is not part of this type -- the caller already supplies
 *   it as `completeHumanReview`'s own `assessmentId` argument (the URL
 *   path's REST-conventional, authoritative source, mirroring
 *   `backend/app/api/v1/routes/reviews.py`'s own `request.model_copy(update=
 *   {"assessment_id": assessment_id})`); this helper injects the same value
 *   into the request body itself, so no caller can ever send a body whose
 *   `assessment_id` disagrees with the URL it is posted to.
 * - `revised_assessment` is permanently omitted -- see this module's
 *   docstring; `MODIFIED` stays deferred together with it.
 *
 * `escalation_reason`/`reviewed_packet_id` are optional, matching the
 * backend's own `| None = None` defaults: omit either key entirely (rather
 * than passing `null`) when it does not apply.
 */
export interface CompleteHumanReviewRequest {
  reviewer_id: string;
  decision: Task10EReviewDecision;
  rationale: string;
  escalation_reason?: string | null;
  reviewed_packet_id?: string | null;
}

/**
 * Issues exactly one `POST /api/v1/assessments/{assessmentId}/reviews`
 * request and returns the parsed `HumanReview`. `assessmentId` supplies
 * both the URL path segment and the request body's `assessment_id` field
 * (see `CompleteHumanReviewRequest`'s docstring for why the two can never
 * disagree).
 */
export function completeHumanReview(
  assessmentId: string,
  request: CompleteHumanReviewRequest,
  signal?: AbortSignal,
): Promise<HumanReview> {
  if (!isSupportedReviewDecision(request.decision)) {
    // Fail closed: never coerce, never rely on an unchecked cast, and never
    // call `apiFetch` for an unsupported runtime decision value. Returned
    // as a rejected promise (not a synchronous `throw`) so this function's
    // "helper rejects, `apiFetch` is never invoked" contract holds for
    // every caller shape, including one that never awaits inside a
    // try/catch.
    return Promise.reject(
      new Error(
        `completeHumanReview: unsupported review decision ${JSON.stringify(request.decision)}; expected one of ${SUPPORTED_REVIEW_DECISIONS.join(", ")}.`,
      ),
    );
  }
  return apiFetch<HumanReview>(`/api/v1/assessments/${encodeURIComponent(assessmentId)}/reviews`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...request, assessment_id: assessmentId }),
    signal,
  });
}
