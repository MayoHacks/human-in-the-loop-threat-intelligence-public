import { describe, expect, test, vi } from "vitest";

import { apiFetch } from "./client";
import { getHealth } from "./health";

vi.mock("./client", () => ({
  apiFetch: vi.fn(),
}));

describe("getHealth", () => {
  test("issues exactly one GET /health request and returns the parsed HealthResponse", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue({ status: "ok" });

    const result = await getHealth();

    expect(result).toEqual({ status: "ok" });
    expect(mockedApiFetch).toHaveBeenCalledTimes(1);
    expect(mockedApiFetch).toHaveBeenCalledWith("/health", { method: "GET", signal: undefined });
  });

  test("forwards a caller-supplied AbortSignal through unchanged", async () => {
    const mockedApiFetch = vi.mocked(apiFetch);
    mockedApiFetch.mockResolvedValue({ status: "ok" });
    const controller = new AbortController();

    await getHealth(controller.signal);

    expect(mockedApiFetch).toHaveBeenCalledWith("/health", {
      method: "GET",
      signal: controller.signal,
    });
  });
});
