import type { AssessmentSummary } from "../api/assessments";
import { describe, expect, test } from "vitest";

import { DEFAULT_QUEUE_FILTERS, DEFAULT_QUEUE_SORT, getQueueView, getReviewQueueState } from "./queueView";

function assessment(overrides: Partial<AssessmentSummary> = {}): AssessmentSummary {
  return {
    assessment_id: "11111111-1111-1111-1111-111111111111",
    risk_score: 0.4,
    risk_tier: "moderate",
    review_status: "pending",
    human_approved: false,
    is_synthetic: true,
    generated_at: "2026-09-01T12:00:00Z",
    model_version: "rule-based-v1",
    ...overrides,
  };
}

describe("queueView", () => {
  test("defaults to highest risk score then newest, with deterministic ties", () => {
    const old = assessment({ assessment_id: "b", risk_score: 0.8, generated_at: "2026-08-01T00:00:00Z" });
    const highNew = assessment({ assessment_id: "c", risk_score: 0.8, generated_at: "2026-09-01T00:00:00Z" });
    const lower = assessment({ assessment_id: "a", risk_score: 0.3 });

    expect(getQueueView([old, lower, highNew], {}, DEFAULT_QUEUE_FILTERS, DEFAULT_QUEUE_SORT)).toEqual([
      highNew,
      old,
      lower,
    ]);
  });

  test("sorts by generated time in either direction", () => {
    const older = assessment({ assessment_id: "a", generated_at: "2026-08-01T00:00:00Z" });
    const newer = assessment({ assessment_id: "b", generated_at: "2026-09-01T00:00:00Z" });
    const sort = { key: "generated_at" as const, direction: "ascending" as const };

    expect(getQueueView([newer, older], {}, DEFAULT_QUEUE_FILTERS, sort)).toEqual([older, newer]);
  });

  test("filters by risk tier and authoritative review state, including escalated separately", () => {
    const awaiting = assessment({ assessment_id: "awaiting", risk_tier: "high" });
    const approved = assessment({ assessment_id: "approved", risk_tier: "high" });
    const escalated = assessment({ assessment_id: "escalated", risk_tier: "critical" });
    const states = { awaiting: "awaiting" as const, approved: "approved" as const, escalated: "escalated" as const };

    expect(
      getQueueView(
        [awaiting, approved, escalated],
        states,
        { riskTier: "high", reviewState: "awaiting" },
        DEFAULT_QUEUE_SORT,
      ),
    ).toEqual([awaiting]);
    expect(
      getQueueView(
        [awaiting, approved, escalated],
        states,
        { riskTier: "all", reviewState: "decided" },
        DEFAULT_QUEUE_SORT,
      ),
    ).toEqual([approved]);
    expect(
      getQueueView(
        [awaiting, approved, escalated],
        states,
        { riskTier: "all", reviewState: "escalated" },
        DEFAULT_QUEUE_SORT,
      ),
    ).toEqual([escalated]);
    expect(getReviewQueueState("modified")).toBe("modified");
  });
});
