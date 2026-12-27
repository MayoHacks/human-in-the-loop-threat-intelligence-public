import { describe, expect, test, vi } from "vitest";

import { apiFetch, ApiError } from "./client";
import { type AuditEvent, listAuditEvents } from "./audit";

vi.mock("./client", async () => {
  const actual = await vi.importActual<typeof import("./client")>("./client");
  return {
    ...actual,
    apiFetch: vi.fn(),
  };
});

const AUDIT_EVENT_FIXTURE: AuditEvent = {
  event_id: "33333333-3333-3333-3333-333333333333",
  action: "scored",
  occurred_at: "2026-09-01T12:05:00Z",
  actor: "system",
  actor_type: "service",
  subject_type: "assessment",
  subject_id: "11111111-1111-1111-1111-111111111111",
  previous_state: null,
  new_state: "pending",
  reason: null,
  ruleset_version: "rule-based-v1",
  details: {},
  is_synthetic: true,
  provenance: null,
};

describe("listAuditEvents", () => {
  test("issues exactly one GET .../audit-events request and returns the parsed list", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockClear();
    mockedApiFetch.mockResolvedValue([AUDIT_EVENT_FIXTURE]);

    const result = await listAuditEvents(AUDIT_EVENT_FIXTURE.subject_id);

    expect(result).toEqual([AUDIT_EVENT_FIXTURE]);
    expect(mockedApiFetch).toHaveBeenCalledTimes(1);
    expect(mockedApiFetch).toHaveBeenCalledWith(
      `/api/v1/assessments/${AUDIT_EVENT_FIXTURE.subject_id}/audit-events`,
      { method: "GET", signal: undefined },
    );
  });

  test("URL-encodes the supplied assessment id", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockClear();
    mockedApiFetch.mockResolvedValue([]);

    await listAuditEvents("not a uuid/x");

    expect(mockedApiFetch).toHaveBeenCalledWith(
      "/api/v1/assessments/not%20a%20uuid%2Fx/audit-events",
      expect.objectContaining({ method: "GET" }),
    );
  });

  test("forwards a caller-supplied AbortSignal through unchanged", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockClear();
    mockedApiFetch.mockResolvedValue([]);
    const controller = new AbortController();

    await listAuditEvents(AUDIT_EVENT_FIXTURE.subject_id, controller.signal);

    expect(mockedApiFetch).toHaveBeenCalledWith(
      `/api/v1/assessments/${AUDIT_EVENT_FIXTURE.subject_id}/audit-events`,
      { method: "GET", signal: controller.signal },
    );
  });

  test("returns an empty list without error for a nonexistent assessment id (no 404 on this route)", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockClear();
    mockedApiFetch.mockResolvedValue([]);

    const result = await listAuditEvents("99999999-9999-9999-9999-999999999999");

    expect(result).toEqual([]);
  });

  test("propagates a typed ApiError unchanged (e.g. validation_error)", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockClear();
    const apiError = new ApiError({ status: 422, code: "validation_error", message: "bad id" });
    mockedApiFetch.mockRejectedValue(apiError);

    await expect(listAuditEvents("not-a-uuid")).rejects.toBe(apiError);
  });
});
