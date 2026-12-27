import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import type { AssessmentSummary, RiskTier } from "../api/assessments";
import type { ReviewQueueState } from "../utils/queueView";
import { QueueSummary } from "./QueueSummary";

function assessment(index: number, riskTier: RiskTier): AssessmentSummary {
  return {
    assessment_id: `00000000-0000-0000-0000-${String(index).padStart(12, "0")}`,
    risk_score: 0.5,
    risk_tier: riskTier,
    review_status: "pending",
    human_approved: false,
    is_synthetic: true,
    generated_at: "2026-11-01T12:00:00Z",
    model_version: "rule-based-v1",
  };
}

describe("QueueSummary", () => {
  test("counts every loaded risk tier and known review state, excluding unknown states", () => {
    const assessments = [
      assessment(1, "critical"),
      assessment(2, "high"),
      assessment(3, "moderate"),
      assessment(4, "low"),
      assessment(5, "critical"),
      assessment(6, "high"),
      assessment(7, "low"),
    ];
    const reviewStates: Record<string, ReviewQueueState> = {
      [assessments[0]!.assessment_id]: "awaiting",
      [assessments[1]!.assessment_id]: "approved",
      [assessments[2]!.assessment_id]: "modified",
      [assessments[3]!.assessment_id]: "rejected",
      [assessments[4]!.assessment_id]: "escalated",
      [assessments[5]!.assessment_id]: "loading",
      [assessments[6]!.assessment_id]: "unavailable",
    };

    render(<QueueSummary assessments={assessments} reviewStates={reviewStates} />);

    const riskGroup = screen.getByRole("group", { name: "By risk tier" });
    const reviewGroup = screen.getByRole("group", { name: "By review state" });
    expect(screen.getByRole("region", { name: "Queue summary" })).toBeInTheDocument();

    for (const [label, count] of [
      ["Critical", "2"],
      ["High", "2"],
      ["Moderate", "1"],
      ["Low", "2"],
    ] as const) {
      const card = screen.getByText(label).closest(".counts-strip__item");
      expect(card).not.toBeNull();
      expect(within(card as HTMLElement).getByText(count)).toBeInTheDocument();
    }

    for (const [label, count] of [
      ["Awaiting review", "1"],
      ["Decided", "3"],
      ["Escalated", "1"],
    ] as const) {
      const card = within(reviewGroup).getByText(label).closest(".counts-strip__item");
      expect(card).not.toBeNull();
      expect(within(card as HTMLElement).getByText(count)).toBeInTheDocument();
    }
    expect(within(riskGroup).getAllByText(/\d/)).toHaveLength(4);
    expect(screen.getByText("Review state not yet known for 2.")).toBeInTheDocument();
  });
});
