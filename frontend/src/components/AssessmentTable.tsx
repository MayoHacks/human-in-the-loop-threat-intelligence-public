import { Link } from "react-router";

import type { AssessmentSummary } from "../api/assessments";
import { formatCompactId, formatScore, formatTimestampUtc } from "../utils/format";
import type { QueueSort, ReviewQueueState } from "../utils/queueView";
import { RiskTierBadge } from "./RiskTierBadge";
import { ReviewStatusBadge } from "./ReviewStatusBadge";

export interface AssessmentTableProps {
  assessments: readonly AssessmentSummary[];
  reviewStates: Readonly<Record<string, ReviewQueueState>>;
  sort: QueueSort;
  onSortChange: (key: QueueSort["key"]) => void;
}

/**
 * The queue table. Review state comes only from the latest item returned by
 * the existing per-assessment reviews route, never from the frozen
 * `review_status`/`human_approved` placeholders in the assessment list.
 * The hook caps this transitional, demo-scale per-row read at 50 rows and
 * six concurrent requests; real data volumes need a server-side read field.
 */
export function AssessmentTable({ assessments, reviewStates, sort, onSortChange }: AssessmentTableProps) {
  return (
    <div className="assessment-table-wrapper">
      <table className="assessment-table">
        <caption className="visually-hidden">Assessment queue</caption>
        <thead>
          <tr>
            <th scope="col">Assessment ID</th>
            <th scope="col">Review</th>
            <th scope="col">Risk Tier</th>
            <th scope="col" aria-sort={sort.key === "risk_score" ? sort.direction : "none"}>
              <button type="button" className="assessment-table__sort" onClick={() => onSortChange("risk_score")}>
                Risk Score
              </button>
            </th>
            <th scope="col" aria-sort={sort.key === "generated_at" ? sort.direction : "none"}>
              <button type="button" className="assessment-table__sort" onClick={() => onSortChange("generated_at")}>
                Generated At
              </button>
            </th>
            <th scope="col">Model Version</th>
          </tr>
        </thead>
        <tbody>
          {assessments.map((assessment) => {
            const reviewState = reviewStates[assessment.assessment_id] ?? "loading";
            return (
              <tr key={assessment.assessment_id}>
                <td data-label="Assessment ID">
                  <Link to={`/assessments/${assessment.assessment_id}`} title={assessment.assessment_id}>
                    {formatCompactId(assessment.assessment_id)}
                  </Link>
                </td>
                <td data-label="Review"><ReviewStatusBadge state={reviewState} /></td>
                <td data-label="Risk Tier">
                  <RiskTierBadge tier={assessment.risk_tier} />
                </td>
                <td data-label="Risk Score">{formatScore(assessment.risk_score)}</td>
                <td data-label="Generated At">{formatTimestampUtc(assessment.generated_at)}</td>
                <td data-label="Model Version">{assessment.model_version}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
