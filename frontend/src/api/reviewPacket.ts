import { apiFetch } from "./client";
import type { HumanReview } from "./assessments";

/**
 * Hand-written response types mirroring the backend's
 * `HumanReviewPacketResponse` DTO and its nested `AnalysisClaimResponse` /
 * `EvidenceCitationResponse` / `ClaimEvidenceLinkResponse` /
 * `AnalystOutputResponse` / `AnalystNarrativeSegmentResponse` /
 * `VerificationResultResponse` / `VerificationCheckResultResponse` DTOs
 * (`backend/app/api/v1/schemas/{review_packets,analyst}.py`) field-for-field
 * -- no OpenAPI codegen, no runtime schema library (ADR-0018 D18), mirroring
 * `assessments.ts`'s existing convention.
 *
 * Read-only: review packets are produced out-of-band (CLI/script), never
 * via HTTP -- this module only ever issues a `GET`.
 *
 * IMPORTANT (rules 3/4 of Task 10D's operating constraints): `decision` /
 * `reviewer_id` / `rationale` / `decided_at` below are a FROZEN, build-time
 * snapshot captured when this packet was composed and never change
 * afterward. They MUST NOT be read anywhere in this dashboard as the
 * current human disposition. The current disposition is `current_human_review`
 * (typed `HumanReview | null`, reusing the existing `HumanReview` interface
 * from `assessments.ts` unchanged) -- the one packet-adjacent field that is
 * safe to treat as live, per the backend's own DTO docstring in
 * `review_packets.py`.
 *
 * `analyst_output` / `verification_result` are machine-generated,
 * non-authoritative, synthetic content and deterministic validation output
 * respectively -- neither is truth, approval, or operational validity.
 */

/** Every nested review-packet/analyst DTO's own `provenance` field is a
 * genuinely unstructured `dict[str, object]` at the API boundary -- typed
 * as `Record<string, unknown>` here, never given a precise shape (unlike
 * the top-level `Assessment.provenance` / `AuditEvent.provenance` fields,
 * which reuse the precise `Provenance` type in `assessments.ts`). */
export type UnstructuredProvenance = Record<string, unknown>;

/** Mirrors `AnalysisClaimResponse` (`backend/app/api/v1/schemas/
 * review_packets.py`). */
export interface AnalysisClaim {
  claim_id: string;
  claim_type: string;
  claim_text: string;
  support_level: string;
  supporting_citation_ids: string[];
  contradicting_citation_ids: string[];
  has_sufficient_support: boolean;
  insufficient_support_reason: string | null;
  generator_id: string;
  generator_version: string;
  dataset_snapshot_id: string;
  scenario_id: string;
  assessment_id: string | null;
  is_synthetic: boolean;
  provenance: UnstructuredProvenance;
}

/** Mirrors `EvidenceCitationResponse` (`backend/app/api/v1/schemas/
 * review_packets.py`). `quoted_excerpt` is untrusted display content --
 * render it with plain React interpolation only (never
 * `dangerouslySetInnerHTML`, never a Markdown-to-HTML renderer). Carries no
 * current URL-shaped field, so linkification remains deferred. */
export interface EvidenceCitation {
  citation_id: string;
  chunk_id: string;
  document_id: string;
  quoted_excerpt: string;
  source_chunk_checksum: string;
  retrieval_score: number;
  classification: string;
  is_synthetic: boolean;
  created_at: string;
  provenance: UnstructuredProvenance;
}

/** Mirrors `ClaimEvidenceLinkResponse` (`backend/app/api/v1/schemas/
 * review_packets.py`). */
export interface ClaimEvidenceLink {
  link_id: string;
  claim_id: string;
  citation_id: string;
  relationship: string;
  link_version: string;
  is_synthetic: boolean;
  created_at: string;
  provenance: UnstructuredProvenance;
}

/** Mirrors `AnalystNarrativeSegmentResponse` (`backend/app/api/v1/schemas/
 * analyst.py`). `text` is machine-generated, non-authoritative, synthetic
 * content -- untrusted display content, same rendering rules as
 * `EvidenceCitation.quoted_excerpt`. */
export interface AnalystNarrativeSegment {
  segment_id: string;
  sequence_index: number;
  segment_kind: string;
  text: string;
  cited_citation_ids: string[];
}

/** Mirrors `AnalystOutputResponse` (`backend/app/api/v1/schemas/
 * analyst.py`). Never carries `diagnostic_excerpt` -- the backend DTO
 * itself never includes it (ADR-0014 D11's default-exclusion policy). */
export interface AnalystOutput {
  output_id: string;
  schema_version: string;
  human_review_packet_id: string;
  attempt_id: string;
  segments: AnalystNarrativeSegment[];
  should_abstain: boolean;
  abstention_reason_codes: string[];
  uncertainty_lower: number | null;
  uncertainty_upper: number | null;
  provider_id: string;
  provider_adapter_version: string;
  provider_model_id: string;
  prompt_id: string;
  prompt_version: string;
  context_builder_version: string;
  generator_id: string;
  generator_version: string;
  input_context_hash: string;
  normalized_output_hash: string;
  finish_reason: string | null;
  provider_request_id: string | null;
  token_usage_prompt: number | null;
  token_usage_completion: number | null;
  token_usage_total: number | null;
  latency_ms: number | null;
  is_synthetic: boolean;
  provenance: UnstructuredProvenance;
  created_at: string;
  disclosure: string;
  checksum: string;
}

/** Mirrors `VerificationCheckResultResponse` (`backend/app/api/v1/schemas/
 * analyst.py`). */
export interface VerificationCheckResult {
  check_id: string;
  passed: boolean;
  is_deterministically_checkable: boolean;
  detail: string;
}

/** Mirrors `VerificationResultResponse` (`backend/app/api/v1/schemas/
 * analyst.py`). This is deterministic validation output, NOT truth,
 * approval, or operational validity. */
export interface VerificationResult {
  verification_id: string;
  analyst_output_id: string;
  verifier_id: string;
  verifier_version: string;
  checks: VerificationCheckResult[];
  overall_status: string;
  is_synthetic: boolean;
  provenance: UnstructuredProvenance;
  created_at: string;
  disclosure: string;
  checksum: string;
}

/** Mirrors the backend's `AnalystCompositionAvailability` value set exactly
 * (values, not enum objects). */
export type AnalystCompositionAvailability =
  | "not_generated"
  | "agent_narrative_unavailable"
  | "available";

/** Mirrors `HumanReviewPacketResponse` (`backend/app/api/v1/schemas/
 * review_packets.py`) field-for-field -- all 39 top-level fields.
 *
 * `decision` / `reviewer_id` / `rationale` / `decided_at` are a FROZEN
 * build-time snapshot -- never the current human disposition (see this
 * module's top-of-file docstring). `current_human_review` is the live
 * field, reusing the existing `HumanReview` interface from `assessments.ts`
 * unchanged. `provenance` here (the packet's own top-level field) is
 * genuinely unstructured `dict[str, object]`, distinct from the precise
 * `Provenance` type used for `Assessment.provenance` / `AuditEvent.
 * provenance`. */
export interface HumanReviewPacket {
  packet_id: string;
  schema_version: string;
  dataset_snapshot_id: string | null;
  scenario_id: string | null;
  assessment_id: string | null;
  explanation_id: string;
  evidence_bundle_id: string;
  explanation_kind: string;
  raw_probability: number | null;
  calibrated_probability: number | null;
  risk_score: number | null;
  risk_tier: string | null;
  threshold: number | null;
  should_abstain: boolean;
  abstention_reason_codes: string[];
  uncertainty_lower: number | null;
  uncertainty_upper: number | null;
  supporting_evidence_count: number;
  contradicting_evidence_count: number;
  missing_evidence_indicators: boolean;
  baseline_vs_trained_comparison: Record<string, number> | null;
  model_version: string | null;
  ruleset_version: string | null;
  is_synthetic: boolean;
  /** FROZEN build-time snapshot -- NOT the current human disposition. */
  decision: string | null;
  /** FROZEN build-time snapshot -- NOT the current human disposition. */
  reviewer_id: string | null;
  /** FROZEN build-time snapshot -- NOT the current human disposition. */
  rationale: string | null;
  /** FROZEN build-time snapshot -- NOT the current human disposition. */
  decided_at: string | null;
  created_at: string;
  disclosure: string;
  checksum: string;
  provenance: UnstructuredProvenance;
  claims: AnalysisClaim[];
  citations: EvidenceCitation[];
  links: ClaimEvidenceLink[];
  analyst_output: AnalystOutput | null;
  verification_result: VerificationResult | null;
  analyst_composition_availability: AnalystCompositionAvailability;
  /** LIVE current disposition -- the one packet-adjacent field safe to
   * treat as current, per this module's top-of-file docstring. */
  current_human_review: HumanReview | null;
}

/**
 * Issues exactly one `GET /api/v1/assessments/{id}/review-packet` request --
 * the assessment-keyed discovery bridge (Task 10D.1), resolving the same
 * `HumanReviewPacket` shape as the backend's packet-by-id route but from an
 * `assessment_id`. Deliberately the only lookup function in this module: no
 * packet-by-id function is added here, since Task 10D never needs one.
 *
 * This function never reads `HumanReview.reviewed_packet_id` to construct
 * its request or to discover which packet to fetch -- discovery is always
 * by `assessmentId` alone, matching `get_review_packet_for_assessment`'s
 * own documented independence from review state.
 *
 * Errors: unlike `listAssessmentReviews`/`listAuditEvents` (which return
 * `[]` for a nonexistent id), this route DOES 404 (`record_not_found`) if
 * no packet has ever been built for `assessmentId` -- confirmed from
 * `GetHumanReviewPacket.execute_for_assessment`'s docstring in
 * `backend/app/services/review_packet.py`: "Raises `RecordNotFoundError`
 * if no packet has been built yet for this assessment ... a legitimate,
 * expected state (an assessment may exist long before any packet is built
 * for it, or the id may not name a real assessment at all; both produce
 * the identical, honest 404 here)". Callers must handle this 404 as an
 * expected "no packet yet" state, not treat it as a synonym for "assessment
 * does not exist".
 */
export function getReviewPacketForAssessment(
  assessmentId: string,
  signal?: AbortSignal,
): Promise<HumanReviewPacket> {
  return apiFetch<HumanReviewPacket>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/review-packet`,
    { method: "GET", signal },
  );
}
