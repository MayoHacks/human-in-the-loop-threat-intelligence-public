import type { ReviewQueueState } from "../utils/queueView";
import { REVIEW_STATE_LABELS } from "../utils/reviewStateLabels";

/**
 * One assessment's review state as a short text badge. The state must come from the human-review
 * records (the per-assessment reviews route), never from `Assessment.review_status` or
 * `human_approved`, which are frozen placeholders that must not be shown. The text label always
 * carries the meaning; the class only adds styling.
 */
export function ReviewStatusBadge({ state }: { state: ReviewQueueState }) {
  return (
    <span className={`queue-review-status queue-review-status--${state}`}>
      {REVIEW_STATE_LABELS[state]}
    </span>
  );
}
