import type { AssessmentDetail } from "../api/assessments";
import { formatCompactId, formatScore } from "../utils/format";
import type { ReviewQueueState } from "../utils/queueView";
import { ReviewStatusBadge } from "./ReviewStatusBadge";
import { RiskTierBadge } from "./RiskTierBadge";

export interface FactCardProps {
  assessment: AssessmentDetail;
  /** The human-review state, derived by the caller from the reviews route (never from the frozen
   * `review_status` or `human_approved` fields). */
  reviewState: ReviewQueueState;
}

/**
 * The assessment at a glance: its short id, the machine risk tier, the human-review state, and the
 * machine values in mono. The tier badge (machine) and the review badge (human) are separate
 * elements with different styles so a person never mistakes one for the other. Values are the same
 * ones shown in the "Machine Assessment" section below; this card only summarizes them.
 */
export function FactCard({ assessment, reviewState }: FactCardProps) {
  const { uncertainty } = assessment;
  const bounds =
    uncertainty.lower_bound !== null && uncertainty.upper_bound !== null
      ? `${formatScore(uncertainty.lower_bound)} to ${formatScore(uncertainty.upper_bound)}`
      : null;

  return (
    <section className="factsheet" aria-label="Machine assessment at a glance">
      <h3 className="factsheet__title">At a glance (machine values)</h3>
      <div className="factsheet__head">
        <span className="factsheet__id" title={assessment.assessment_id}>
          {formatCompactId(assessment.assessment_id)}
        </span>
        <div className="factsheet__status">
          <RiskTierBadge tier={assessment.risk_tier} />
          <ReviewStatusBadge state={reviewState} />
        </div>
      </div>
      <dl>
        <div>
          <dt>Score</dt>
          <dd>{formatScore(assessment.risk_score)}</dd>
        </div>
        <div>
          <dt>Confidence</dt>
          <dd>{formatScore(assessment.confidence.score)}</dd>
        </div>
        <div>
          <dt>Uncertainty</dt>
          <dd>{uncertainty.level}</dd>
        </div>
        {bounds !== null && (
          <div>
            <dt>Bounds</dt>
            <dd>{bounds}</dd>
          </div>
        )}
        <div>
          <dt>Model version</dt>
          <dd>{assessment.model_version}</dd>
        </div>
      </dl>
    </section>
  );
}
