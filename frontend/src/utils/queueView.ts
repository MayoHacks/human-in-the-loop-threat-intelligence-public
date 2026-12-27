import type { AssessmentSummary, RiskTier } from "../api/assessments";

export type ReviewQueueState =
  | "loading"
  | "awaiting"
  | "approved"
  | "modified"
  | "rejected"
  | "escalated"
  | "unavailable";

export type ReviewFilter = "all" | "awaiting" | "decided" | "escalated";
export type RiskFilter = "all" | RiskTier;

export interface QueueFilters {
  riskTier: RiskFilter;
  reviewState: ReviewFilter;
}

export interface QueueSort {
  key: "risk_score" | "generated_at";
  direction: "ascending" | "descending";
}

export const DEFAULT_QUEUE_SORT: QueueSort = {
  key: "risk_score",
  direction: "descending",
};

export const DEFAULT_QUEUE_FILTERS: QueueFilters = {
  riskTier: "all",
  reviewState: "all",
};

function compareAssessment(a: AssessmentSummary, b: AssessmentSummary, sort: QueueSort): number {
  const primary =
    sort.key === "risk_score"
      ? a.risk_score - b.risk_score
      : new Date(a.generated_at).getTime() - new Date(b.generated_at).getTime();
  const directed = sort.direction === "ascending" ? primary : -primary;
  if (directed !== 0) return directed;

  const newestFirst = new Date(b.generated_at).getTime() - new Date(a.generated_at).getTime();
  return newestFirst || a.assessment_id.localeCompare(b.assessment_id);
}

function matchesReviewFilter(state: ReviewQueueState, filter: ReviewFilter): boolean {
  if (filter === "all") return true;
  if (filter === "awaiting") return state === "awaiting";
  if (filter === "escalated") return state === "escalated";
  return state === "approved" || state === "modified" || state === "rejected";
}

export function getReviewQueueState(
  decision: string | null,
): ReviewQueueState {
  if (decision === null || decision === "pending") return "awaiting";
  if (decision === "approved") return "approved";
  if (decision === "modified") return "modified";
  if (decision === "rejected") return "rejected";
  if (decision === "escalated") return "escalated";
  return "unavailable";
}

export function getQueueView(
  assessments: readonly AssessmentSummary[],
  reviewStates: Readonly<Record<string, ReviewQueueState>>,
  filters: QueueFilters,
  sort: QueueSort,
): AssessmentSummary[] {
  return assessments
    .filter((assessment) => {
      if (filters.riskTier !== "all" && assessment.risk_tier !== filters.riskTier) return false;
      return matchesReviewFilter(reviewStates[assessment.assessment_id] ?? "loading", filters.reviewState);
    })
    .sort((a, b) => compareAssessment(a, b, sort));
}
