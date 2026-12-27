import { afterEach, describe, expect, test, vi } from "vitest";

import { apiFetch, ApiError } from "./client";

function jsonResponse(body: unknown, init: { status?: number; ok?: boolean } = {}): Response {
  const status = init.status ?? 200;
  return {
    ok: init.ok ?? (status >= 200 && status < 300),
    status,
    json: () => Promise.resolve(body),
  } as unknown as Response;
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("apiFetch", () => {
  test("issues a request with Accept header and credentials omitted, and parses a 2xx JSON body", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ status: "ok" }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await apiFetch<{ status: string }>("/health");

    expect(result).toEqual({ status: "ok" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, options] = fetchMock.mock.calls[0] as [URL, RequestInit];
    expect(url.toString()).toBe("http://127.0.0.1:8000/health");
    expect(options.credentials).toBe("omit");
    expect((options.headers as Record<string, string>).Accept).toBe("application/json");
  });

  test("throws a typed ApiError with the backend's code/message/details on a non-2xx JSON envelope", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(
        { code: "record_not_found", message: "No record with that identifier.", details: null },
        { status: 404, ok: false },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiFetch("/api/v1/assessments/missing")).rejects.toMatchObject({
      status: 404,
      code: "record_not_found",
      message: "No record with that identifier.",
    });
  });

  test("throws a bounded generic ApiError when a non-2xx response body is not JSON", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 500,
      json: () => Promise.reject(new Error("not json")),
    } as unknown as Response);
    vi.stubGlobal("fetch", fetchMock);

    let caught: unknown;
    try {
      await apiFetch("/health");
    } catch (error) {
      caught = error;
    }

    expect(caught).toBeInstanceOf(ApiError);
    const apiError = caught as ApiError;
    expect(apiError.status).toBe(500);
    expect(apiError.code).toBeNull();
    expect(apiError.message).not.toMatch(/not json/i);
  });

  test("throws a bounded ApiError with null status/code on a network failure, never a raw exception", async () => {
    const fetchMock = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    vi.stubGlobal("fetch", fetchMock);

    let caught: unknown;
    try {
      await apiFetch("/health");
    } catch (error) {
      caught = error;
    }

    expect(caught).toBeInstanceOf(ApiError);
    const apiError = caught as ApiError;
    expect(apiError.status).toBeNull();
    expect(apiError.code).toBeNull();
    expect(apiError.message).not.toMatch(/failed to fetch/i);
  });

  test("maps a request that exceeds the 10s AbortController timeout to a bounded timeout ApiError, never a raw AbortError", async () => {
    vi.useFakeTimers();
    // Simulates a hung request: never settles on its own, only reacts to
    // the `signal` that `apiFetch` passes in -- mirrors how the real
    // `fetch` behaves when its request is aborted mid-flight.
    const fetchMock = vi.fn().mockImplementation((_url: URL, options: RequestInit) => {
      return new Promise((_resolve, reject) => {
        const signal = options.signal as AbortSignal;
        signal.addEventListener("abort", () => {
          reject(new DOMException("The operation was aborted.", "AbortError"));
        });
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const pending = apiFetch("/health");
    // Attach a rejection handler synchronously, before advancing the fake
    // timers that trigger the abort -- otherwise the rejection would occur
    // before any handler exists and Vitest would (correctly) flag it as an
    // unhandled rejection, even though it is handled a tick later.
    const settled = pending.catch((error: unknown) => error);

    await vi.advanceTimersByTimeAsync(10_000);

    const caught = await settled;

    expect(caught).toBeInstanceOf(ApiError);
    const apiError = caught as ApiError;
    expect(apiError.status).toBeNull();
    expect(apiError.code).toBeNull();
    expect(apiError.message).toBe("The API request timed out.");
    expect(apiError).not.toBeInstanceOf(DOMException);
  });
});
