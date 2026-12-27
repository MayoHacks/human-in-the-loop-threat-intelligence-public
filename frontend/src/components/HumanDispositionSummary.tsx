import type { HumanReview } from "../api/assessments";
import { formatTimestampUtc } from "../utils/format";

export interface HumanDispositionSummaryProps {
  /** The latest recorded `HumanReview` for this assessment, or `null` if
   * none has been recorded yet. This component never fetches -- the
   * caller is responsible for resolving "latest" (the last element of
   * `GET /assessments/{id}/reviews`'s server-sorted-ascending array). */
  latestReview: HumanReview | null;
}

const DECISION_LABELS: Readonly<Record<string, string>> = {
  pending: "PENDING",
  approved: "APPROVED",
  modified: "MODIFIED",
  rejected: "REJECTED",
  escalated: "ESCALATED",
};

/**
 * Renders the genuine current human-review disposition for one assessment,
 * derived entirely from the caller-supplied `latestReview` prop -- never
 * from `Assessment.review_status`/`human_approved` (both are structurally
 * frozen to `"pending"`/`false` on every record and must never be treated
 * as a live signal, see `backend/app/schemas/assessment.py`).
 *
 * Deliberately a structurally separate component/CSS class family
 * (`human-disposition*`) from `RiskTierBadge` (`risk-tier-badge*`) so
 * machine risk and human review disposition can never be visually
 * confused (ADR-0018 D12). `reviewer_id` is always captioned as
 * self-reported and not authenticated (ADR-0018 D5/D10) -- never presented
 * as a signed-in identity.
 *
 * If the latest decision is `MODIFIED`, this renders exactly like any
 * other decision value -- it does NOT render `revised_assessment` (the
 * full replacement `Assessment` a `MODIFIED` decision carries); that
 * diff/compare UI is explicitly deferred (ADR-0018 D7).
 */
export function HumanDispositionSummary({ latestReview }: HumanDispositionSummaryProps) {
  if (latestReview === null) {
    return (
      <div className="human-disposition">
        <p className="human-disposition__decision">No human decision recorded.</p>
      </div>
    );
  }

  const decisionLabel = DECISION_LABELS[latestReview.decision] ?? latestReview.decision;

  return (
    <div className="human-disposition">
      <p className="human-disposition__decision">Current disposition: {decisionLabel}</p>
      <p className="human-disposition__meta">
        Recorded by <strong>{latestReview.reviewer_id}</strong>{" "}
        <span className="human-disposition__disclosure">
          (self-reported, not authenticated)
        </span>{" "}
        on {formatTimestampUtc(latestReview.reviewed_at)}.
      </p>
      <p className="human-disposition__meta">Rationale: {latestReview.rationale}</p>
      {latestReview.escalation_reason !== null && (
        <p className="human-disposition__meta">
          Escalation reason: {latestReview.escalation_reason}
        </p>
      )}
    </div>
  );
}
