import { apiFetch } from "./client";

/**
 * Hand-written response types mirroring the backend's `AssessmentSummaryResponse`
 * / `AssessmentDetailResponse` / `HumanReviewResponse` DTOs
 * (`backend/app/api/v1/schemas/{assessments,reviews}.py`) field-for-field --
 * no OpenAPI codegen, no runtime schema library (ADR-0018 D18), mirroring
 * 10B's `HealthResponse` convention.
 *
 * `review_status`/`human_approved` are included here for type fidelity with
 * the backend response shape, but are structurally frozen on every
 * `Assessment` record (`review_status` is always `"pending"`,
 * `human_approved` is always `false` -- see `backend/app/schemas/
 * assessment.py`) and MUST NEVER be rendered anywhere in this dashboard as a
 * live review-state indicator. Genuine human disposition is derived only
 * from the latest element of `listAssessmentReviews`'s returned array.
 */

export type RiskTier = "low" | "moderate" | "high" | "critical";

/** Mirrors the backend's `ReviewStatus` `StrEnum` values exactly (values,
 * not enum objects) -- used both for the (always-frozen, never-displayed)
 * `Assessment.review_status` field and for a `HumanReview.decision`. */
export type ReviewStatusValue = "pending" | "approved" | "modified" | "rejected" | "escalated";

export interface RiskFactor {
  description: string;
  weight: number;
  supporting_evidence_ids: string[];
}

export interface Confidence {
  score: number;
  basis: string;
}

export interface Uncertainty {
  level: "low" | "moderate" | "high" | "very_high";
  lower_bound: number | null;
  upper_bound: number | null;
  rationale: string;
}

/** Mirrors the backend's `ProvenanceOrigin` `StrEnum` values (values, not
 * enum objects) -- typed as a plain string, matching this file's existing
 * `ReviewStatusValue`-adjacent convention for backend `StrEnum` mirrors. */
export type ProvenanceOriginValue = string;

/** Mirrors `GenerationMetadataResponse`
 * (`backend/app/api/v1/schemas/common.py`). */
export interface GenerationMetadata {
  generator_name: string;
  generator_version: string;
  seed: number;
  generated_at: string;
}

/** Mirrors `ProvenanceResponse` (`backend/app/api/v1/schemas/common.py`)
 * field-for-field. This is the one provenance shape precise enough to type
 * exactly at the API boundary -- every nested review-packet/analyst DTO's
 * own `provenance` field is a genuinely unstructured `dict[str, object]`
 * and is typed `Record<string, unknown>` where it appears instead (see
 * `reviewPacket.ts`), never given this precise shape. */
export interface Provenance {
  source_system: string;
  source_id: string;
  retrieved_or_ingested_at: string;
  transformation_chain: string[];
  is_synthetic: boolean;
  origin_type: ProvenanceOriginValue;
  generation_metadata: GenerationMetadata | null;
}

/** Mirrors `AssessmentSummaryResponse` (`GET /api/v1/assessments` row shape). */
export interface AssessmentSummary {
  assessment_id: string;
  risk_score: number;
  risk_tier: RiskTier;
  review_status: ReviewStatusValue;
  human_approved: boolean;
  is_synthetic: boolean;
  generated_at: string;
  model_version: string;
}

/** Mirrors `AssessmentDetailResponse` (`GET /api/v1/assessments/{id}`). */
export interface AssessmentDetail extends AssessmentSummary {
  risk_factors: RiskFactor[];
  confidence: Confidence;
  uncertainty: Uncertainty;
  narrative: string;
  information_gaps: string[];
  evidence_ids: string[];
  subject_entity_ids: string[];
  provenance: Provenance;
}

/** Mirrors `HumanReviewResponse` (`GET /api/v1/assessments/{id}/reviews`
 * row shape). `revised_assessment` is preserved for type fidelity but is
 * never rendered by this dashboard -- 10C shows only that a `MODIFIED`
 * disposition exists, never the modification's content (deferred to a
 * future diff/compare UI). */
export interface HumanReview {
  review_id: string;
  assessment_id: string;
  reviewer_id: string;
  decision: ReviewStatusValue;
  rationale: string;
  reviewed_at: string;
  revised_assessment: AssessmentDetail | null;
  escalation_reason: string | null;
  is_synthetic: boolean;
  reviewed_packet_id: string | null;
}

const TERMINAL_REVIEW_DECISIONS: ReadonlySet<ReviewStatusValue> = new Set([
  "approved",
  "modified",
  "rejected",
]);

/**
 * Mirrors `backend/app/review/workflow.py`'s `is_finalized`/
 * `_TERMINAL_DECISIONS` terminal set exactly: `APPROVED`/`MODIFIED`/
 * `REJECTED` are terminal, `ESCALATED` is deliberately excluded (the
 * sanctioned path to a new review round). Operates on the same "latest"
 * `HumanReview` (or `null` if none exists yet) callers already resolve from
 * the last element of `listAssessmentReviews`'s server-sorted-ascending
 * array -- never derives finality from `Assessment.review_status`/
 * `human_approved` (both structurally frozen, see this module's own
 * top-of-file docstring).
 */
export function isHumanReviewFinalized(latestReview: HumanReview | null): boolean {
  return latestReview !== null && TERMINAL_REVIEW_DECISIONS.has(latestReview.decision);
}

/** Issues exactly one `GET /api/v1/assessments` request. */
export function listAssessments(signal?: AbortSignal): Promise<AssessmentSummary[]> {
  return apiFetch<AssessmentSummary[]>("/api/v1/assessments", { method: "GET", signal });
}

/** Issues exactly one `GET /api/v1/assessments/{id}` request. */
export function getAssessment(id: string, signal?: AbortSignal): Promise<AssessmentDetail> {
  return apiFetch<AssessmentDetail>(`/api/v1/assessments/${encodeURIComponent(id)}`, {
    method: "GET",
    signal,
  });
}

/** Issues exactly one `GET /api/v1/assessments/{id}/reviews` request. Note:
 * this route returns `[]` even for a nonexistent `assessment_id` -- it does
 * NOT 404 -- so callers must confirm the assessment itself exists (via
 * `getAssessment`) before treating an empty result here as meaningful. */
export function listAssessmentReviews(id: string, signal?: AbortSignal): Promise<HumanReview[]> {
  return apiFetch<HumanReview[]>(`/api/v1/assessments/${encodeURIComponent(id)}/reviews`, {
    method: "GET",
    signal,
  });
}
