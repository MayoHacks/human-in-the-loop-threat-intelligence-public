import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { listAssessmentReviews } from "../api/assessments";
import type { HumanReview } from "../api/assessments";
import { useReviewStates } from "./useReviewStates";

vi.mock("../api/assessments", () => ({ listAssessmentReviews: vi.fn() }));

function ids(count: number): string[] {
  return Array.from({ length: count }, (_, index) => `assessment-${index}`);
}

function review(decision: HumanReview["decision"]): HumanReview {
  return {
    review_id: `review-${decision}`,
    assessment_id: "assessment",
    reviewer_id: "synthetic-reviewer",
    decision,
    rationale: "Synthetic test rationale.",
    reviewed_at: "2026-10-21T00:00:00Z",
    revised_assessment: null,
    escalation_reason: null,
    is_synthetic: true,
    reviewed_packet_id: null,
  };
}

beforeEach(() => {
  vi.mocked(listAssessmentReviews).mockReset();
});

describe("useReviewStates", () => {
  test("shows authoritative latest decisions and keeps a failed row unavailable", async () => {
    vi.mocked(listAssessmentReviews).mockImplementation(async (id) => {
      if (id === "failed") throw new Error("request failed");
      return id === "empty" ? [] : [review("escalated"), review("approved")];
    });

    const { result } = renderHook(() => useReviewStates(["decided", "failed", "empty"]));

    await waitFor(() => expect(result.current.decided).toBe("approved"));
    expect(result.current.failed).toBe("unavailable");
    expect(result.current.empty).toBe("awaiting");
  });

  test("starts no more than six requests at once and caps the queue at fifty IDs", async () => {
    let active = 0;
    let maxActive = 0;
    vi.mocked(listAssessmentReviews).mockImplementation(
      async () => {
        active += 1;
        maxActive = Math.max(maxActive, active);
        await Promise.resolve();
        active -= 1;
        return [];
      },
    );

    const requestedIds = ids(55);
    const { unmount } = renderHook(() => useReviewStates(requestedIds));

    await waitFor(() => expect(listAssessmentReviews).toHaveBeenCalledTimes(50));

    expect(listAssessmentReviews).toHaveBeenCalledTimes(50);
    expect(maxActive).toBe(6);
    unmount();
  });

  test("aborts in-flight review requests when the hook unmounts", () => {
    const signals: AbortSignal[] = [];
    vi.mocked(listAssessmentReviews).mockImplementation(
      (_id, signal) =>
        new Promise((resolve) => {
          if (signal !== undefined) {
            signals.push(signal);
            signal.addEventListener("abort", () => resolve([]), { once: true });
          }
        }),
    );

    const { unmount } = renderHook(() => useReviewStates(ids(8)));
    expect(listAssessmentReviews).toHaveBeenCalledTimes(6);
    expect(signals).toHaveLength(6);

    unmount();

    expect(signals.every((signal) => signal.aborted)).toBe(true);
  });
});
