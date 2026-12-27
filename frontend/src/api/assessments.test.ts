import { beforeEach, describe, expect, test, vi } from "vitest";

import { apiFetch, ApiError } from "./client";
import {
  type AssessmentDetail,
  type AssessmentSummary,
  type HumanReview,
  getAssessment,
  listAssessmentReviews,
  listAssessments,
} from "./assessments";

vi.mock("./client", async () => {
  const actual = await vi.importActual<typeof import("./client")>("./client");
  return {
    ...actual,
    apiFetch: vi.fn(),
  };
});

const SUMMARY_FIXTURE: AssessmentSummary = {
  assessment_id: "11111111-1111-1111-1111-111111111111",
  risk_score: 0.62,
  risk_tier: "high",
  review_status: "pending",
  human_approved: false,
  is_synthetic: true,
  generated_at: "2026-09-01T12:00:00Z",
  model_version: "rule-based-v1",
};

const DETAIL_FIXTURE: AssessmentDetail = {
  ...SUMMARY_FIXTURE,
  risk_factors: [{ description: "Elevated activity", weight: 0.4, supporting_evidence_ids: [] }],
  confidence: { score: 0.8, basis: "Consistent multi-source corroboration" },
  uncertainty: {
    level: "moderate",
    lower_bound: 0.5,
    upper_bound: 0.7,
    rationale: "Limited independent confirmation",
  },
  narrative: "Deterministic narrative text.",
  information_gaps: ["No confirmed logistics chain"],
  evidence_ids: [],
  subject_entity_ids: [],
  provenance: {
    source_system: "synthetic-generator",
    source_id: "scenario-1",
    retrieved_or_ingested_at: "2026-09-01T11:00:00Z",
    transformation_chain: [],
    is_synthetic: true,
    origin_type: "synthetic_generator",
    generation_metadata: null,
  },
};

const REVIEW_FIXTURE: HumanReview = {
  review_id: "22222222-2222-2222-2222-222222222222",
  assessment_id: SUMMARY_FIXTURE.assessment_id,
  reviewer_id: "analyst-1",
  decision: "approved",
  rationale: "Consistent with known patterns.",
  reviewed_at: "2026-09-01T13:00:00Z",
  revised_assessment: null,
  escalation_reason: null,
  is_synthetic: true,
  reviewed_packet_id: null,
};

beforeEach(() => {
  // This module's mocked `apiFetch` retains call history across tests in
  // this file (no global `clearMocks`/`restoreMocks` configured, mirroring
  // `ConnectionStatus.test.tsx`'s own documented note on the same
  // behavior) -- clear it here so each test's `toHaveBeenCalledTimes`
  // assertion reflects only its own call.
  vi.mocked(apiFetch).mockClear();
});

describe("listAssessments", () => {
  test("issues exactly one GET /api/v1/assessments request and returns the parsed list", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue([SUMMARY_FIXTURE]);

    const result = await listAssessments();

    expect(result).toEqual([SUMMARY_FIXTURE]);
    expect(mockedApiFetch).toHaveBeenCalledTimes(1);
    expect(mockedApiFetch).toHaveBeenCalledWith("/api/v1/assessments", {
      method: "GET",
      signal: undefined,
    });
  });

  test("forwards a caller-supplied AbortSignal through unchanged", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue([]);
    const controller = new AbortController();

    await listAssessments(controller.signal);

    expect(mockedApiFetch).toHaveBeenCalledWith("/api/v1/assessments", {
      method: "GET",
      signal: controller.signal,
    });
  });

  test("propagates a typed ApiError unchanged", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    const apiError = new ApiError({ status: 500, code: "internal_error", message: "boom" });
    mockedApiFetch.mockRejectedValue(apiError);

    await expect(listAssessments()).rejects.toBe(apiError);
  });
});

describe("getAssessment", () => {
  test("issues exactly one GET /api/v1/assessments/{id} request and returns the parsed detail", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(DETAIL_FIXTURE);

    const result = await getAssessment(SUMMARY_FIXTURE.assessment_id);

    expect(result).toEqual(DETAIL_FIXTURE);
    expect(mockedApiFetch).toHaveBeenCalledTimes(1);
    expect(mockedApiFetch).toHaveBeenCalledWith(
      `/api/v1/assessments/${SUMMARY_FIXTURE.assessment_id}`,
      { method: "GET", signal: undefined },
    );
  });

  test("URL-encodes the supplied id", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(DETAIL_FIXTURE);

    await getAssessment("not a uuid/x");

    expect(mockedApiFetch).toHaveBeenCalledWith(
      "/api/v1/assessments/not%20a%20uuid%2Fx",
      expect.objectContaining({ method: "GET" }),
    );
  });

  test("propagates a typed ApiError unchanged (e.g. record_not_found)", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    const apiError = new ApiError({ status: 404, code: "record_not_found", message: "no." });
    mockedApiFetch.mockRejectedValue(apiError);

    await expect(getAssessment(SUMMARY_FIXTURE.assessment_id)).rejects.toBe(apiError);
  });
});

describe("listAssessmentReviews", () => {
  test("issues exactly one GET /api/v1/assessments/{id}/reviews request and returns the parsed list", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue([REVIEW_FIXTURE]);

    const result = await listAssessmentReviews(SUMMARY_FIXTURE.assessment_id);

    expect(result).toEqual([REVIEW_FIXTURE]);
    expect(mockedApiFetch).toHaveBeenCalledTimes(1);
    expect(mockedApiFetch).toHaveBeenCalledWith(
      `/api/v1/assessments/${SUMMARY_FIXTURE.assessment_id}/reviews`,
      { method: "GET", signal: undefined },
    );
  });

  test("propagates a typed ApiError unchanged", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    const apiError = new ApiError({ status: 422, code: "validation_error", message: "bad id" });
    mockedApiFetch.mockRejectedValue(apiError);

    await expect(listAssessmentReviews("not-a-uuid")).rejects.toBe(apiError);
  });
});
