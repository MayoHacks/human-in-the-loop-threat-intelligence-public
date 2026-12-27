import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import type { HumanReview, ReviewStatusValue } from "../api/assessments";
import { HumanDispositionSummary } from "./HumanDispositionSummary";

function review(overrides: Partial<HumanReview> = {}): HumanReview {
  return {
    review_id: "22222222-2222-2222-2222-222222222222",
    assessment_id: "11111111-1111-1111-1111-111111111111",
    reviewer_id: "analyst-1",
    decision: "approved",
    rationale: "Consistent with known patterns.",
    reviewed_at: "2026-09-01T13:00:00Z",
    revised_assessment: null,
    escalation_reason: null,
    is_synthetic: true,
    reviewed_packet_id: null,
    ...overrides,
  };
}

describe("HumanDispositionSummary", () => {
  test('renders "No human decision recorded." when latestReview is null', () => {
    render(<HumanDispositionSummary latestReview={null} />);

    expect(screen.getByText(/no human decision recorded/i)).toBeInTheDocument();
  });

  const DECISIONS: ReviewStatusValue[] = ["approved", "modified", "rejected", "escalated"];

  for (const decision of DECISIONS) {
    test(`renders the ${decision.toUpperCase()} decision, reviewer id, and self-reported disclosure`, () => {
      render(<HumanDispositionSummary latestReview={review({ decision })} />);

      expect(screen.getByText(new RegExp(decision, "i"))).toBeInTheDocument();
      expect(screen.getByText("analyst-1")).toBeInTheDocument();
      expect(screen.getByText(/self-reported, not authenticated/i)).toBeInTheDocument();
    });
  }

  test("renders rationale and formatted reviewed_at timestamp", () => {
    render(
      <HumanDispositionSummary
        latestReview={review({ rationale: "Matches prior scenario pattern." })}
      />,
    );

    expect(screen.getByText(/matches prior scenario pattern/i)).toBeInTheDocument();
    expect(screen.getByText(/2026-09-01 13:00 UTC/)).toBeInTheDocument();
  });

  test("renders escalation_reason only when present", () => {
    const { rerender } = render(<HumanDispositionSummary latestReview={review({})} />);
    expect(screen.queryByText(/escalation reason/i)).not.toBeInTheDocument();

    rerender(
      <HumanDispositionSummary
        latestReview={review({ decision: "escalated", escalation_reason: "Needs senior review." })}
      />,
    );
    expect(screen.getByText(/needs senior review/i)).toBeInTheDocument();
  });

  test("MODIFIED decision renders as a plain decision value, never the revised_assessment content", () => {
    render(
      <HumanDispositionSummary
        latestReview={review({
          decision: "modified",
          revised_assessment: {
            assessment_id: "33333333-3333-3333-3333-333333333333",
            risk_score: 0.1,
            risk_tier: "low",
            review_status: "pending",
            human_approved: false,
            is_synthetic: true,
            generated_at: "2026-09-01T00:00:00Z",
            model_version: "rule-based-v1",
            risk_factors: [],
            confidence: { score: 0.9, basis: "test" },
            uncertainty: { level: "low", lower_bound: null, upper_bound: null, rationale: "test" },
            narrative: "SHOULD NOT APPEAR ANYWHERE",
            information_gaps: [],
            evidence_ids: [],
            subject_entity_ids: [],
            provenance: {
              source_system: "synthetic-generator",
              source_id: "fixture-source-1",
              retrieved_or_ingested_at: "2026-01-01T00:00:00Z",
              transformation_chain: [],
              is_synthetic: true,
              origin_type: "synthetic_generator",
              generation_metadata: null,
            },
          },
        })}
      />,
    );

    expect(screen.getByText(/modified/i)).toBeInTheDocument();
    expect(screen.queryByText(/should not appear anywhere/i)).not.toBeInTheDocument();
  });

  test("uses a CSS class family structurally distinct from RiskTierBadge", () => {
    const { container } = render(<HumanDispositionSummary latestReview={review({})} />);

    const root = container.querySelector(".human-disposition");
    expect(root).not.toBeNull();
    expect(container.querySelector(".risk-tier-badge")).toBeNull();
  });
});
