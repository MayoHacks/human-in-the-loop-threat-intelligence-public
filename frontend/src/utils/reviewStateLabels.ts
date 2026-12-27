import type { ReviewQueueState } from "./queueView";

/** Visible labels for a review state, shared by the queue and the assessment's fact card. */
export const REVIEW_STATE_LABELS: Readonly<Record<ReviewQueueState, string>> = {
  loading: "Loading...",
  awaiting: "Awaiting review",
  approved: "Approved",
  modified: "Modified (final)",
  rejected: "Rejected",
  escalated: "Escalated (needs a further round)",
  unavailable: "Unavailable",
};
