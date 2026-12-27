import { beforeEach, describe, expect, test, vi } from "vitest";

import { apiFetch, ApiError } from "./client";
import type { HumanReview } from "./assessments";
import {
  type CompleteHumanReviewRequest,
  type Task10EReviewDecision,
  completeHumanReview,
} from "./reviews";

vi.mock("./client", async () => {
  const actual = await vi.importActual<typeof import("./client")>("./client");
  return {
    ...actual,
    apiFetch: vi.fn(),
  };
});

const ASSESSMENT_ID = "11111111-1111-1111-1111-111111111111";
const EXPECTED_PATH = `/api/v1/assessments/${ASSESSMENT_ID}/reviews`;

const APPROVED_RESPONSE_FIXTURE: HumanReview = {
  review_id: "22222222-2222-2222-2222-222222222222",
  assessment_id: ASSESSMENT_ID,
  reviewer_id: "analyst-1",
  decision: "approved",
  rationale: "Consistent with the available evidence.",
  reviewed_at: "2026-09-07T13:00:00Z",
  revised_assessment: null,
  escalation_reason: null,
  is_synthetic: true,
  reviewed_packet_id: null,
};

const REJECTED_RESPONSE_FIXTURE: HumanReview = {
  review_id: "44444444-4444-4444-4444-444444444444",
  assessment_id: ASSESSMENT_ID,
  reviewer_id: "analyst-5",
  decision: "rejected",
  rationale: "Contradicted by corroborating evidence.",
  reviewed_at: "2026-09-07T14:00:00Z",
  revised_assessment: null,
  escalation_reason: null,
  is_synthetic: true,
  reviewed_packet_id: null,
};

beforeEach(() => {
  // Mirrors `assessments.test.ts`'s own documented note: this module's
  // mocked `apiFetch` retains call history across tests in this file, so
  // clear it here to keep each test's own call-count assertions accurate.
  vi.mocked(apiFetch).mockClear();
});

describe("completeHumanReview", () => {
  test("issues exactly one POST to /api/v1/assessments/{id}/reviews with the exact APPROVED request body", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(APPROVED_RESPONSE_FIXTURE);

    const request: CompleteHumanReviewRequest = {
      reviewer_id: "analyst-1",
      decision: "approved",
      rationale: "Consistent with the available evidence.",
    };

    const result = await completeHumanReview(ASSESSMENT_ID, request);

    expect(result).toEqual(APPROVED_RESPONSE_FIXTURE);
    expect(mockedApiFetch).toHaveBeenCalledTimes(1);
    expect(mockedApiFetch).toHaveBeenCalledWith(EXPECTED_PATH, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...request, assessment_id: ASSESSMENT_ID }),
      signal: undefined,
    });
  });

  test("issues exactly one POST to /api/v1/assessments/{id}/reviews with the exact REJECTED request body", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(REJECTED_RESPONSE_FIXTURE);

    const request: CompleteHumanReviewRequest = {
      reviewer_id: "analyst-5",
      decision: "rejected",
      rationale: "Contradicted by corroborating evidence.",
    };

    const result = await completeHumanReview(ASSESSMENT_ID, request);

    expect(result).toEqual(REJECTED_RESPONSE_FIXTURE);
    expect(mockedApiFetch).toHaveBeenCalledTimes(1);
    expect(mockedApiFetch).toHaveBeenCalledWith(EXPECTED_PATH, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...request, assessment_id: ASSESSMENT_ID }),
      signal: undefined,
    });
  });

  test("issues an ESCALATED request including escalation_reason", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue({
      ...APPROVED_RESPONSE_FIXTURE,
      decision: "escalated",
      escalation_reason: "Ambiguous adversarial affiliation.",
    });

    const request: CompleteHumanReviewRequest = {
      reviewer_id: "analyst-1",
      decision: "escalated",
      rationale: "Needs senior review.",
      escalation_reason: "Ambiguous adversarial affiliation.",
    };

    await completeHumanReview(ASSESSMENT_ID, request);

    const [, init] = mockedApiFetch.mock.calls[0] ?? [];
    const parsedBody = JSON.parse((init as RequestInit).body as string) as Record<string, unknown>;
    expect(parsedBody.decision).toBe("escalated");
    expect(parsedBody.escalation_reason).toBe("Ambiguous adversarial affiliation.");
  });

  test("passes reviewed_packet_id through when supplied", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(APPROVED_RESPONSE_FIXTURE);
    const packetId = "33333333-3333-3333-3333-333333333333";

    const request: CompleteHumanReviewRequest = {
      reviewer_id: "analyst-1",
      decision: "approved",
      rationale: "Consistent with the available evidence.",
      reviewed_packet_id: packetId,
    };

    await completeHumanReview(ASSESSMENT_ID, request);

    const [, init] = mockedApiFetch.mock.calls[0] ?? [];
    const parsedBody = JSON.parse((init as RequestInit).body as string) as Record<string, unknown>;
    expect(parsedBody.reviewed_packet_id).toBe(packetId);
  });

  test("omits escalation_reason and reviewed_packet_id from the request body when the caller does not supply them", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(APPROVED_RESPONSE_FIXTURE);

    const request: CompleteHumanReviewRequest = {
      reviewer_id: "analyst-1",
      decision: "approved",
      rationale: "Consistent with the available evidence.",
    };

    await completeHumanReview(ASSESSMENT_ID, request);

    const [, init] = mockedApiFetch.mock.calls[0] ?? [];
    const parsedBody = JSON.parse((init as RequestInit).body as string) as Record<string, unknown>;
    expect(parsedBody).not.toHaveProperty("escalation_reason");
    expect(parsedBody).not.toHaveProperty("reviewed_packet_id");
  });

  test("forwards a caller-supplied AbortSignal through unchanged", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(APPROVED_RESPONSE_FIXTURE);
    const controller = new AbortController();

    await completeHumanReview(
      ASSESSMENT_ID,
      { reviewer_id: "analyst-1", decision: "approved", rationale: "Fine." },
      controller.signal,
    );

    expect(mockedApiFetch).toHaveBeenCalledWith(
      EXPECTED_PATH,
      expect.objectContaining({ signal: controller.signal }),
    );
  });

  test("URL-encodes the supplied assessment id", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(APPROVED_RESPONSE_FIXTURE);

    await completeHumanReview("not a uuid/x", {
      reviewer_id: "analyst-1",
      decision: "approved",
      rationale: "Fine.",
    });

    expect(mockedApiFetch).toHaveBeenCalledWith(
      "/api/v1/assessments/not%20a%20uuid%2Fx/reviews",
      expect.objectContaining({ method: "POST" }),
    );
  });

  test("never targets /submit or /reviews/start", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue(APPROVED_RESPONSE_FIXTURE);

    await completeHumanReview(ASSESSMENT_ID, {
      reviewer_id: "analyst-1",
      decision: "approved",
      rationale: "Fine.",
    });

    const [path] = mockedApiFetch.mock.calls[0] ?? [];
    expect(path).toBe(EXPECTED_PATH);
    expect(path).not.toContain("/submit");
    expect(path).not.toContain("/reviews/start");
  });

  test("propagates a typed ApiError unchanged, with no retry", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    const apiError = new ApiError({
      status: 409,
      code: "terminal_review_conflict",
      message: "conflict",
    });
    mockedApiFetch.mockRejectedValue(apiError);

    await expect(
      completeHumanReview(ASSESSMENT_ID, {
        reviewer_id: "analyst-1",
        decision: "approved",
        rationale: "Fine.",
      }),
    ).rejects.toBe(apiError);
    expect(mockedApiFetch).toHaveBeenCalledTimes(1);
  });

  test("a runtime-forged 'modified' decision (bypassing the type system) rejects and never calls apiFetch", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);

    const forgedRequest: CompleteHumanReviewRequest = {
      reviewer_id: "analyst-1",
      // Simulates a caller bypassing the type system (e.g. an untyped
      // boundary) to supply an unsupported runtime decision value.
      decision: "modified" as unknown as Task10EReviewDecision,
      rationale: "Fine.",
    };

    await expect(completeHumanReview(ASSESSMENT_ID, forgedRequest)).rejects.toThrow();
    expect(mockedApiFetch).not.toHaveBeenCalled();
  });

  test("a runtime-forged 'pending' decision (bypassing the type system) rejects and never calls apiFetch", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);

    const forgedRequest: CompleteHumanReviewRequest = {
      reviewer_id: "analyst-1",
      decision: "pending" as unknown as Task10EReviewDecision,
      rationale: "Fine.",
    };

    await expect(completeHumanReview(ASSESSMENT_ID, forgedRequest)).rejects.toThrow();
    expect(mockedApiFetch).not.toHaveBeenCalled();
  });

  test("type-level canary: 'modified' is not assignable to Task10EReviewDecision", () => {
    // @ts-expect-error -- MODIFIED must remain impossible to supply through
    // this helper's public request type (ADR-0018 D7). If this stops
    // erroring, the MODIFIED deferral has been silently broken.
    const attemptedModifiedDecision: Task10EReviewDecision = "modified";
    expect(attemptedModifiedDecision).toBe("modified");
  });
});
