import type { AssessmentSummary, RiskTier } from "../api/assessments";
import type { ReviewQueueState } from "../utils/queueView";
import { RailContent } from "./RailContent";

const RISK_TIERS: readonly RiskTier[] = ["critical", "high", "moderate", "low"];

export interface QueueSummaryProps {
  assessments: readonly AssessmentSummary[];
  reviewStates: Readonly<Record<string, ReviewQueueState>>;
}

function titleCase(value: string): string {
  return value[0]!.toUpperCase() + value.slice(1);
}

export function QueueSummary({ assessments, reviewStates }: QueueSummaryProps) {
  const riskCounts: Record<RiskTier, number> = {
    critical: 0,
    high: 0,
    moderate: 0,
    low: 0,
  };
  const reviewCounts = { awaiting: 0, decided: 0, escalated: 0 };
  let unknownCount = 0;

  for (const assessment of assessments) {
    riskCounts[assessment.risk_tier] += 1;

    switch (reviewStates[assessment.assessment_id] ?? "loading") {
      case "awaiting":
        reviewCounts.awaiting += 1;
        break;
      case "approved":
      case "modified":
      case "rejected":
        reviewCounts.decided += 1;
        break;
      case "escalated":
        reviewCounts.escalated += 1;
        break;
      case "loading":
      case "unavailable":
        unknownCount += 1;
        break;
    }
  }

  return (
    <section className="counts-strip" aria-label="Queue summary">
      <RailContent>
        {(inRail) => {
          // The rail comes before the page title, so its caption is not a heading there.
          const Title = inRail ? "p" : "h3";
          return (
            <div className="counts-strip__group counts-strip__group--risk" role="group" aria-labelledby="counts-by-risk-title">
              <Title id="counts-by-risk-title" className="counts-strip__title">
                By risk tier
              </Title>
              {RISK_TIERS.map((tier) => (
                <div
                  key={tier}
                  className={`counts-strip__item counts-strip__item--tier-${tier}`}
                >
                  <span className="counts-strip__value">{riskCounts[tier]}</span>
                  <span className="counts-strip__label">{titleCase(tier)}</span>
                </div>
              ))}
            </div>
          );
        }}
      </RailContent>

      <div className="counts-strip__group" role="group" aria-labelledby="counts-by-review-title">
        <h3 id="counts-by-review-title" className="counts-strip__title">
          By review state
        </h3>
        {(
          [
            ["awaiting", "Awaiting review"],
            ["decided", "Decided"],
            ["escalated", "Escalated"],
          ] as const
        ).map(([state, label]) => (
          <div key={state} className="counts-strip__item">
            <span className="counts-strip__value">{reviewCounts[state]}</span>
            <span className="counts-strip__label">{label}</span>
          </div>
        ))}
      </div>

      {unknownCount > 0 && (
        <p className="counts-strip__unknown">Review state not yet known for {unknownCount}.</p>
      )}
    </section>
  );
}
