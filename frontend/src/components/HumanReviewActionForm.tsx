import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from "react";

import {
  REVIEW_DECISION_OPTIONS,
  isSupportedReviewDecision,
  type ReviewDecisionValue,
} from "../domain/reviewDecisions";

/**
 * Task 10E.5/10E.6 -- the `HumanReview` action surface (ADR-0018 D7/D16/D18;
 * `frontend/src/api/reviews.ts`'s Task 10E.3 mutation boundary). Deliberately
 * presentation-plus-local-form-state ONLY: it never imports `reviews.ts`,
 * `completeHumanReview`, or `apiFetch`, and issues no network request of any
 * kind itself. Confirming here calls the caller-supplied `onConfirmedReview`
 * callback with a caller-explicit, human-confirmed review intent and awaits
 * its resolution -- the callback (owned by `AssessmentDetailPage`, the only
 * production caller of `completeHumanReview`) is what actually dispatches
 * the request, handles conflict/network/validation outcomes, and drives the
 * authoritative post-submit refresh (Task 10E.6). This component never
 * itself decides whether the review was actually saved by the server.
 *
 * The decision allowlist (`REVIEW_DECISION_OPTIONS`/`ReviewDecisionValue`/
 * `isSupportedReviewDecision`) is imported from the pure, network-free
 * `../domain/reviewDecisions` module (Task 10F.2) rather than from
 * `reviews.ts` -- this component still has zero coupling to the mutation
 * module itself (see the architecture-boundary test), but no longer
 * maintains its own duplicated copy of the allowlist kept in sync by hand;
 * `reviews.ts` imports the same shared module, so the two can no longer
 * silently drift apart.
 */

export interface ConfirmedHumanReviewIntent {
  reviewer_id: string;
  decision: "approved" | "rejected" | "escalated";
  rationale: string;
  escalation_reason?: string;
  reviewed_packet_id?: string;
}

/**
 * The parent's resolution of an awaited `onConfirmedReview` call.
 *
 * `"return-to-edit"` means a bounded, definite validation-style rejection
 * (HTTP 422, or any other definite non-409/5xx 4xx) occurred: this form
 * returns to its editable "editing" phase with every previously entered
 * field value retained (never cleared).
 *
 * `"accepted"` covers every other outcome (success, a 409 conflict, a
 * network/timeout ambiguity, or a 5xx) -- in every one of those cases the
 * *parent* takes over what renders next (it may stop rendering this form
 * instance entirely, or force a full reset via a changed `resetKey`), so
 * from this form's own point of view "accepted" just means "my job here is
 * done, move to the confirmed display."
 */
export type ReviewSubmissionResolution = "accepted" | "return-to-edit";

export interface HumanReviewActionFormProps {
  assessmentId: string;
  /** Optional provenance link to the review packet the reviewer is looking
   * at, if one has successfully loaded. Never required -- packet load
   * failure or absence must never block a human review action. */
  reviewedPacketId?: string;
  /** Called exactly once, only after the explicit confirmation step, with
   * the human's confirmed review intent. Awaited: the returned promise's
   * resolution decides whether this form moves to "confirmed" or back to
   * "editing" -- see `ReviewSubmissionResolution`. Does NOT mean the review
   * was saved merely by being called -- see this module's docstring. */
  onConfirmedReview: (intent: ConfirmedHumanReviewIntent) => Promise<ReviewSubmissionResolution>;
  /** Optional parent-supplied submission feedback (e.g. a bounded 422
   * message) to render accessibly. This form never fetches or interprets
   * API errors itself -- it only displays what the parent, which owns the
   * actual `completeHumanReview` call, hands it. */
  submissionFeedback?: { tone: "error" | "status"; message: string } | null;
  /** Optional override for the "reset all local state" effect's dependency
   * key (defaults to `assessmentId` when omitted). Lets the parent force a
   * full reset (fresh, empty, "editing"-phase instance) for a new review
   * round under the *same* assessment id -- e.g. once a fresh `review_id`
   * appears after an ESCALATED submission -- without this component needing
   * to know anything about review semantics itself. */
  resetKey?: string;
}

function decisionLabel(decision: ReviewDecisionValue): string {
  return REVIEW_DECISION_OPTIONS.find((option) => option.value === decision)?.label ?? decision;
}

type FormPhase = "editing" | "confirming" | "submitting" | "confirmed";

interface ValidationErrors {
  decision?: string;
  reviewerId?: string;
  rationale?: string;
  escalationReason?: string;
}

export function HumanReviewActionForm({
  assessmentId,
  reviewedPacketId,
  onConfirmedReview,
  submissionFeedback = null,
  resetKey,
}: HumanReviewActionFormProps) {
  const [phase, setPhase] = useState<FormPhase>("editing");
  const [decision, setDecision] = useState<ReviewDecisionValue | null>(null);
  const [reviewerId, setReviewerId] = useState("");
  const [rationale, setRationale] = useState("");
  const [escalationReason, setEscalationReason] = useState("");
  const [validationErrors, setValidationErrors] = useState<ValidationErrors>({});

  const previousPhaseRef = useRef<FormPhase>("editing");
  /** Re-entrancy guard for `handleConfirm`, checked-and-set synchronously
   * (state-logic protection, not just the visual disabled-button
   * protection below) so two rapid activations can never both invoke
   * `onConfirmedReview`. */
  const submissionInFlightRef = useRef(false);
  const decisionFieldsetRef = useRef<HTMLFieldSetElement>(null);
  const reviewerIdRef = useRef<HTMLInputElement>(null);
  const rationaleRef = useRef<HTMLTextAreaElement>(null);
  const escalationReasonRef = useRef<HTMLTextAreaElement>(null);
  const editingHeadingRef = useRef<HTMLHeadingElement>(null);
  const confirmingHeadingRef = useRef<HTMLHeadingElement>(null);

  // No form data may leak between assessments -- reset every local field
  // whenever the assessment identity changes. This component may stay
  // mounted across a route-param change rather than remounting (mirrors
  // `AssessmentDetailPage`'s own `useAsync`-keyed-on-`id` pattern), so this
  // reset cannot rely on remount-based state clearing. `resetKey`, when
  // supplied, overrides `assessmentId` as the reset trigger -- see this
  // prop's own docstring above (used by `AssessmentDetailPage` to force a
  // full reset for a new review round under the same assessment id).
  const resetDependencyKey = resetKey ?? assessmentId;

  useEffect(() => {
    // This is react.dev's own documented "resetting all state when a prop
    // changes" pattern (https://react.dev/learn/you-might-not-need-an-effect
    // #resetting-all-state-when-a-prop-changes), applied here instead of a
    // `key`-based remount because this component intentionally stays
    // mounted across an `assessmentId` change (see the comment above).
    // `eslint-plugin-react-hooks`'s newer `set-state-in-effect` rule flags
    // this exact, officially-endorsed shape; this is a known heuristic
    // false positive for this pattern, not a derived-state anti-pattern the
    // rule is meant to catch -- mirrors `frontend/src/hooks/useAsync.ts`'s
    // own identical, already-reviewed suppression of this same rule.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setPhase("editing");
    setDecision(null);
    setReviewerId("");
    setRationale("");
    setEscalationReason("");
    setValidationErrors({});
    previousPhaseRef.current = "editing";
  }, [resetDependencyKey]);

  // Focus management: to the confirmation heading on entering confirmation,
  // back to the editing heading on returning from it via "Edit review" (or
  // via a parent's "return-to-edit" resolution after "submitting") -- never
  // on initial mount, and never misfiring when the reset effect above (not
  // a user's "Edit review" click) is what moved the phase back to
  // "editing", since that effect also resets `previousPhaseRef` itself.
  useEffect(() => {
    const previousPhase = previousPhaseRef.current;
    if ((previousPhase === "confirming" || previousPhase === "submitting") && phase === "editing") {
      editingHeadingRef.current?.focus();
    } else if (phase === "confirming") {
      confirmingHeadingRef.current?.focus();
    }
    previousPhaseRef.current = phase;
  }, [phase]);

  const handleDecisionChange = useCallback((event: ChangeEvent<HTMLInputElement>) => {
    const { value } = event.target;
    if (!isSupportedReviewDecision(value)) {
      return;
    }
    setDecision(value);
    if (value !== "escalated") {
      // Never retain stale escalation text once the decision no longer
      // calls for one.
      setEscalationReason("");
    }
    setValidationErrors((current) => ({ ...current, decision: undefined }));
  }, []);

  const validate = useCallback((): ValidationErrors => {
    const errors: ValidationErrors = {};
    if (decision === null) {
      errors.decision = "Select a review decision.";
    }
    if (reviewerId.trim().length === 0) {
      errors.reviewerId = "Enter a reviewer ID.";
    }
    if (rationale.trim().length === 0) {
      errors.rationale = "Enter a rationale.";
    }
    if (decision === "escalated" && escalationReason.trim().length === 0) {
      errors.escalationReason = "Enter an escalation reason.";
    }
    return errors;
  }, [decision, reviewerId, rationale, escalationReason]);

  const handleReviewSubmission = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const errors = validate();
      setValidationErrors(errors);
      if (errors.decision) {
        decisionFieldsetRef.current?.focus();
      } else if (errors.reviewerId) {
        reviewerIdRef.current?.focus();
      } else if (errors.rationale) {
        rationaleRef.current?.focus();
      } else if (errors.escalationReason) {
        escalationReasonRef.current?.focus();
      } else {
        setPhase("confirming");
      }
    },
    [validate],
  );

  const handleEdit = useCallback(() => {
    setPhase("editing");
  }, []);

  const handleConfirm = useCallback(() => {
    if (decision === null) {
      // Unreachable in practice (the "confirming" phase is only reached
      // after `validate()` requires a non-null decision), but never invoke
      // the callback without a caller-explicit decision -- fail closed, no
      // default.
      return;
    }
    if (submissionInFlightRef.current) {
      // State-logic re-entrancy guard: two rapid activations of "Confirm
      // review" (e.g. before the disabled-button visual guard below has
      // re-rendered) must still call `onConfirmedReview` exactly once.
      return;
    }
    submissionInFlightRef.current = true;

    const intent: ConfirmedHumanReviewIntent = {
      reviewer_id: reviewerId.trim(),
      decision,
      rationale: rationale.trim(),
    };
    if (decision === "escalated" && escalationReason.trim().length > 0) {
      intent.escalation_reason = escalationReason.trim();
    }
    if (reviewedPacketId !== undefined) {
      intent.reviewed_packet_id = reviewedPacketId;
    }

    setPhase("submitting");
    void onConfirmedReview(intent)
      .then((resolution) => {
        setPhase(resolution === "return-to-edit" ? "editing" : "confirmed");
      })
      .finally(() => {
        submissionInFlightRef.current = false;
      });
  }, [decision, reviewerId, rationale, escalationReason, reviewedPacketId, onConfirmedReview]);

  return (
    <div className="human-review-action-form">
      {submissionFeedback !== null && (
        <p
          role={submissionFeedback.tone === "error" ? "alert" : "status"}
          className="human-review-action-form__submission-feedback"
        >
          {submissionFeedback.message}
        </p>
      )}

      <p className="human-review-action-form__disclosure">
        <strong>SYNTHETIC DATA</strong> &middot; <strong>RESEARCH / CAPSTONE</strong> &middot;{" "}
        <strong>NON-OPERATIONAL</strong> &mdash; this records a review disposition on a synthetic
        research assessment only. It confers no real-world targeting, engagement, deployment, or
        operational decision authority. An Escalated disposition records that this review needs a
        further round; it does not route, notify, or transmit anything outside this record.
      </p>

      {phase === "editing" && (
        <form onSubmit={handleReviewSubmission} noValidate>
          <h4 ref={editingHeadingRef} tabIndex={-1}>
            Record a review decision
          </h4>

          <fieldset
            ref={decisionFieldsetRef}
            tabIndex={-1}
            aria-describedby={validationErrors.decision ? "review-decision-error" : undefined}
          >
            <legend>Decision</legend>
            {REVIEW_DECISION_OPTIONS.map((option) => (
              <label key={option.value} className="human-review-action-form__option">
                <input
                  type="radio"
                  name="human-review-decision"
                  value={option.value}
                  checked={decision === option.value}
                  onChange={handleDecisionChange}
                  required
                />
                {option.label}
              </label>
            ))}
          </fieldset>
          {validationErrors.decision && (
            <p role="alert" id="review-decision-error">
              {validationErrors.decision}
            </p>
          )}

          <div className="human-review-action-form__field">
            <label htmlFor="human-review-reviewer-id">Reviewer ID</label>
            <input
              id="human-review-reviewer-id"
              type="text"
              value={reviewerId}
              onChange={(event) => setReviewerId(event.target.value)}
              ref={reviewerIdRef}
              required
              aria-describedby={
                "human-review-reviewer-id-disclosure" +
                (validationErrors.reviewerId ? " human-review-reviewer-id-error" : "")
              }
              aria-invalid={validationErrors.reviewerId ? true : undefined}
            />
            <p id="human-review-reviewer-id-disclosure" className="human-review-action-form__hint">
              Self-reported; not authenticated or verified.
            </p>
            {validationErrors.reviewerId && (
              <p role="alert" id="human-review-reviewer-id-error">
                {validationErrors.reviewerId}
              </p>
            )}
          </div>

          <div className="human-review-action-form__field">
            <label htmlFor="human-review-rationale">Rationale</label>
            <textarea
              id="human-review-rationale"
              value={rationale}
              onChange={(event) => setRationale(event.target.value)}
              ref={rationaleRef}
              required
              aria-describedby={validationErrors.rationale ? "human-review-rationale-error" : undefined}
              aria-invalid={validationErrors.rationale ? true : undefined}
            />
            {validationErrors.rationale && (
              <p role="alert" id="human-review-rationale-error">
                {validationErrors.rationale}
              </p>
            )}
          </div>

          {decision === "escalated" && (
            <div className="human-review-action-form__field">
              <label htmlFor="human-review-escalation-reason">Escalation reason</label>
              <textarea
                id="human-review-escalation-reason"
                value={escalationReason}
                onChange={(event) => setEscalationReason(event.target.value)}
                ref={escalationReasonRef}
                required
                aria-describedby={
                  "human-review-escalation-reason-hint" +
                  (validationErrors.escalationReason ? " human-review-escalation-reason-error" : "")
                }
                aria-invalid={validationErrors.escalationReason ? true : undefined}
              />
              <p id="human-review-escalation-reason-hint" className="human-review-action-form__hint">
                Escalated records a review disposition only; it does not route, notify, or transmit
                this assessment anywhere.
              </p>
              {validationErrors.escalationReason && (
                <p role="alert" id="human-review-escalation-reason-error">
                  {validationErrors.escalationReason}
                </p>
              )}
            </div>
          )}

          <button type="submit">Review submission</button>
        </form>
      )}

      {(phase === "confirming" || phase === "submitting") && (
        <div>
          <h4 ref={confirmingHeadingRef} tabIndex={-1}>
            Confirm review
          </h4>
          <dl>
            <dt>Assessment ID</dt>
            <dd>{assessmentId}</dd>
            <dt>Decision</dt>
            <dd>{decision !== null ? decisionLabel(decision) : ""}</dd>
            <dt>Reviewer ID</dt>
            <dd>{reviewerId.trim()}</dd>
            <dt>Rationale</dt>
            <dd>{rationale.trim()}</dd>
            {decision === "escalated" && (
              <>
                <dt>Escalation reason</dt>
                <dd>{escalationReason.trim()}</dd>
              </>
            )}
          </dl>
          {phase === "submitting" && (
            <p role="status" className="human-review-action-form__hint">
              Submitting review&hellip;
            </p>
          )}
          <button type="button" onClick={handleEdit} disabled={phase === "submitting"}>
            Edit review
          </button>
          <button
            type="button"
            onClick={handleConfirm}
            disabled={phase === "submitting"}
            aria-busy={phase === "submitting"}
          >
            Confirm review
          </button>
        </div>
      )}

      {phase === "confirmed" && (
        <p role="status" className="human-review-action-form__hint">
          Review intent confirmed.
        </p>
      )}
    </div>
  );
}
