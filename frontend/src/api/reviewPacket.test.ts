import { beforeEach, describe, expect, test, vi } from "vitest";

import { apiFetch, ApiError } from "./client";
import type { HumanReview } from "./assessments";
import {
  type AnalysisClaim,
  type AnalystOutput,
  type ClaimEvidenceLink,
  type EvidenceCitation,
  type HumanReviewPacket,
  type VerificationResult,
  getReviewPacketForAssessment,
} from "./reviewPacket";

vi.mock("./client", async () => {
  const actual = await vi.importActual<typeof import("./client")>("./client");
  return {
    ...actual,
    apiFetch: vi.fn(),
  };
});

const ASSESSMENT_ID = "11111111-1111-1111-1111-111111111111";

const CLAIM_FIXTURE: AnalysisClaim = {
  claim_id: "44444444-4444-4444-4444-444444444444",
  claim_type: "activity_pattern",
  claim_text: "Deterministic synthetic claim text.",
  support_level: "supported",
  supporting_citation_ids: ["55555555-5555-5555-5555-555555555555"],
  contradicting_citation_ids: [],
  has_sufficient_support: true,
  insufficient_support_reason: null,
  generator_id: "claim-generator",
  generator_version: "v1",
  dataset_snapshot_id: "66666666-6666-6666-6666-666666666666",
  scenario_id: "77777777-7777-7777-7777-777777777777",
  assessment_id: ASSESSMENT_ID,
  is_synthetic: true,
  provenance: {},
};

const CITATION_FIXTURE: EvidenceCitation = {
  citation_id: "55555555-5555-5555-5555-555555555555",
  chunk_id: "88888888-8888-8888-8888-888888888888",
  document_id: "99999999-9999-9999-9999-999999999999",
  quoted_excerpt: "Deterministic synthetic excerpt text.",
  source_chunk_checksum: "checksum-1",
  retrieval_score: 0.9,
  classification: "supporting",
  is_synthetic: true,
  created_at: "2026-09-01T12:00:00Z",
  provenance: {},
};

const LINK_FIXTURE: ClaimEvidenceLink = {
  link_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
  claim_id: CLAIM_FIXTURE.claim_id,
  citation_id: CITATION_FIXTURE.citation_id,
  relationship: "supports",
  link_version: "v1",
  is_synthetic: true,
  created_at: "2026-09-01T12:00:00Z",
  provenance: {},
};

const ANALYST_OUTPUT_FIXTURE: AnalystOutput = {
  output_id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
  schema_version: "1",
  human_review_packet_id: "cccccccc-cccc-cccc-cccc-cccccccccccc",
  attempt_id: "dddddddd-dddd-dddd-dddd-dddddddddddd",
  segments: [
    {
      segment_id: "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee",
      sequence_index: 0,
      segment_kind: "summary",
      text: "Deterministic synthetic narrative text.",
      cited_citation_ids: [CITATION_FIXTURE.citation_id],
    },
  ],
  should_abstain: false,
  abstention_reason_codes: [],
  uncertainty_lower: 0.1,
  uncertainty_upper: 0.3,
  provider_id: "synthetic-provider",
  provider_adapter_version: "v1",
  provider_model_id: "synthetic-model",
  prompt_id: "prompt-1",
  prompt_version: "v1",
  context_builder_version: "v1",
  generator_id: "analyst-generator",
  generator_version: "v1",
  input_context_hash: "hash-1",
  normalized_output_hash: "hash-2",
  finish_reason: "stop",
  provider_request_id: null,
  token_usage_prompt: 100,
  token_usage_completion: 50,
  token_usage_total: 150,
  latency_ms: 250,
  is_synthetic: true,
  provenance: {},
  created_at: "2026-09-01T12:00:00Z",
  disclosure: "Synthetic, non-operational output.",
  checksum: "checksum-2",
};

const VERIFICATION_RESULT_FIXTURE: VerificationResult = {
  verification_id: "ffffffff-ffff-ffff-ffff-ffffffffffff",
  analyst_output_id: ANALYST_OUTPUT_FIXTURE.output_id,
  verifier_id: "verifier-1",
  verifier_version: "v1",
  checks: [
    {
      check_id: "citation_coverage",
      passed: true,
      is_deterministically_checkable: true,
      detail: "All segments cite an existing citation id.",
    },
  ],
  overall_status: "passed",
  is_synthetic: true,
  provenance: {},
  created_at: "2026-09-01T12:00:00Z",
  disclosure: "Synthetic, non-operational verification.",
  checksum: "checksum-3",
};

const CURRENT_HUMAN_REVIEW_FIXTURE: HumanReview = {
  review_id: "22222222-2222-2222-2222-222222222222",
  assessment_id: ASSESSMENT_ID,
  reviewer_id: "analyst-1",
  decision: "approved",
  rationale: "Consistent with known patterns.",
  reviewed_at: "2026-09-01T13:00:00Z",
  revised_assessment: null,
  escalation_reason: null,
  is_synthetic: true,
  reviewed_packet_id: null,
};

const PACKET_FIXTURE: HumanReviewPacket = {
  packet_id: "cccccccc-cccc-cccc-cccc-cccccccccccc",
  schema_version: "1",
  dataset_snapshot_id: "66666666-6666-6666-6666-666666666666",
  scenario_id: "77777777-7777-7777-7777-777777777777",
  assessment_id: ASSESSMENT_ID,
  explanation_id: "10101010-1010-1010-1010-101010101010",
  evidence_bundle_id: "20202020-2020-2020-2020-202020202020",
  explanation_kind: "rule_based",
  raw_probability: 0.5,
  calibrated_probability: 0.55,
  risk_score: 0.6,
  risk_tier: "high",
  threshold: 0.5,
  should_abstain: false,
  abstention_reason_codes: [],
  uncertainty_lower: 0.5,
  uncertainty_upper: 0.7,
  supporting_evidence_count: 1,
  contradicting_evidence_count: 0,
  missing_evidence_indicators: false,
  baseline_vs_trained_comparison: null,
  model_version: "rule-based-v1",
  ruleset_version: "rule-based-v1",
  is_synthetic: true,
  // Frozen build-time snapshot fields -- present for type fidelity only,
  // never read as current disposition anywhere in this module or its
  // consumers.
  decision: "approved",
  reviewer_id: "analyst-1",
  rationale: "Snapshot rationale captured at build time.",
  decided_at: "2026-08-01T00:00:00Z",
  created_at: "2026-09-01T11:00:00Z",
  disclosure: "Synthetic, non-operational review packet.",
  checksum: "checksum-4",
  provenance: {},
  claims: [CLAIM_FIXTURE],
  citations: [CITATION_FIXTURE],
  links: [LINK_FIXTURE],
  analyst_output: ANALYST_OUTPUT_FIXTURE,
  verification_result: VERIFICATION_RESULT_FIXTURE,
  analyst_composition_availability: "available",
  current_human_review: CURRENT_HUMAN_REVIEW_FIXTURE,
};

beforeEach(() => {
  vi.mocked(apiFetch).mockClear();
});

describe("getReviewPacketForAssessment", () => {
  test("issues exactly one GET .../review-packet request and returns the parsed packet", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(PACKET_FIXTURE);

    const result = await getReviewPacketForAssessment(ASSESSMENT_ID);

    expect(result).toEqual(PACKET_FIXTURE);
    expect(mockedApiFetch).toHaveBeenCalledTimes(1);
    expect(mockedApiFetch).toHaveBeenCalledWith(
      `/api/v1/assessments/${ASSESSMENT_ID}/review-packet`,
      { method: "GET", signal: undefined },
    );
  });

  test("requests the assessment-keyed path, never a packet-by-id path", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(PACKET_FIXTURE);

    await getReviewPacketForAssessment(ASSESSMENT_ID);

    const [calledPath, calledInit] = mockedApiFetch.mock.calls[0] as [string, RequestInit];
    expect(calledPath).toBe(`/api/v1/assessments/${ASSESSMENT_ID}/review-packet`);
    expect(calledPath).not.toContain("/review-packets/");
    expect(calledInit.method).toBe("GET");
  });

  test("never reads HumanReview.reviewed_packet_id to construct the request (assessment-keyed discovery only)", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(PACKET_FIXTURE);
    const reviewedPacketId = "not-used-for-discovery";

    // Even if a caller happened to have a reviewed_packet_id in scope, this
    // function's signature accepts only an assessmentId -- there is no
    // parameter through which a packet id could be threaded into the
    // request path.
    await getReviewPacketForAssessment(ASSESSMENT_ID);

    const [calledPath] = mockedApiFetch.mock.calls[0] as [string, RequestInit];
    expect(calledPath).not.toContain(reviewedPacketId);
  });

  test("URL-encodes the supplied assessment id", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(PACKET_FIXTURE);

    await getReviewPacketForAssessment("not a uuid/x");

    expect(mockedApiFetch).toHaveBeenCalledWith(
      "/api/v1/assessments/not%20a%20uuid%2Fx/review-packet",
      expect.objectContaining({ method: "GET" }),
    );
  });

  test("forwards a caller-supplied AbortSignal through unchanged", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(PACKET_FIXTURE);
    const controller = new AbortController();

    await getReviewPacketForAssessment(ASSESSMENT_ID, controller.signal);

    expect(mockedApiFetch).toHaveBeenCalledWith(
      `/api/v1/assessments/${ASSESSMENT_ID}/review-packet`,
      { method: "GET", signal: controller.signal },
    );
  });

  test("propagates a typed ApiError unchanged (e.g. record_not_found for no packet built yet)", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    const apiError = new ApiError({
      status: 404,
      code: "record_not_found",
      message: "no packet built yet.",
    });
    mockedApiFetch.mockRejectedValue(apiError);

    await expect(getReviewPacketForAssessment(ASSESSMENT_ID)).rejects.toBe(apiError);
  });
});
