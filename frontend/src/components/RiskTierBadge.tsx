import type { RiskTier } from "../api/assessments";

/**
 * A pure, machine-risk-tier badge -- shown for the model's own
 * `risk_tier` value only. This is deliberately a structurally separate
 * component from `HumanDispositionSummary` (different component, different
 * CSS class family, `risk-tier-badge*` vs `human-disposition*`) so machine
 * risk and human review disposition can never be visually confused
 * (ADR-0018 D12). Text always accompanies color -- color is never the sole
 * status signal (ADR-0018 D15).
 */

const RISK_TIER_LABELS: Readonly<Record<RiskTier, string>> = {
  low: "Low",
  moderate: "Moderate",
  high: "High",
  critical: "Critical",
};

export interface RiskTierBadgeProps {
  tier: RiskTier;
}

export function RiskTierBadge({ tier }: RiskTierBadgeProps) {
  return (
    <span className={`risk-tier-badge risk-tier-badge--${tier}`}>
      Risk tier: {RISK_TIER_LABELS[tier]}
    </span>
  );
}
