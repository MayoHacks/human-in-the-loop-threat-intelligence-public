import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import type { RiskTier } from "../api/assessments";
import { RiskTierBadge } from "./RiskTierBadge";

const TIERS: { tier: RiskTier; label: string }[] = [
  { tier: "low", label: "Low" },
  { tier: "moderate", label: "Moderate" },
  { tier: "high", label: "High" },
  { tier: "critical", label: "Critical" },
];

describe("RiskTierBadge", () => {
  for (const { tier, label } of TIERS) {
    test(`renders the "${tier}" tier with its text label and a distinct CSS class`, () => {
      render(<RiskTierBadge tier={tier} />);

      const badge = screen.getByText(new RegExp(label, "i"));
      expect(badge).toBeInTheDocument();
      expect(badge.className).toContain(`risk-tier-badge--${tier}`);
    });
  }

  test("never renders approval-language copy", () => {
    render(<RiskTierBadge tier="low" />);

    expect(screen.queryByText(/approved|cleared|rejected|escalated/i)).not.toBeInTheDocument();
  });
});
