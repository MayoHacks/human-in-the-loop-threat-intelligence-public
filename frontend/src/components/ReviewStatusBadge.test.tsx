import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import type { ReviewQueueState } from "../utils/queueView";
import { REVIEW_STATE_LABELS } from "../utils/reviewStateLabels";
import { ReviewStatusBadge } from "./ReviewStatusBadge";

const STATES: ReadonlyArray<ReviewQueueState> = [
  "loading",
  "awaiting",
  "approved",
  "modified",
  "rejected",
  "escalated",
  "unavailable",
];

describe("ReviewStatusBadge", () => {
  test.each(STATES)("shows a text label for the %s state", (state) => {
    render(<ReviewStatusBadge state={state} />);

    const badge = screen.getByText(REVIEW_STATE_LABELS[state]);
    expect(badge).toHaveClass("queue-review-status", `queue-review-status--${state}`);
  });

  test("uses the labels the queue shows today", () => {
    expect(REVIEW_STATE_LABELS).toEqual({
      loading: "Loading...",
      awaiting: "Awaiting review",
      approved: "Approved",
      modified: "Modified (final)",
      rejected: "Rejected",
      escalated: "Escalated (needs a further round)",
      unavailable: "Unavailable",
    });
  });
});
