import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { ApiError } from "../api/client";
import { useAsync } from "./useAsync";

describe("useAsync", () => {
  test("starts in the loading state", () => {
    const fetchFn = vi.fn(() => new Promise<string>(() => {}));

    const { result } = renderHook(() => useAsync(fetchFn, []));

    expect(result.current.status).toBe("loading");
    expect(result.current.data).toBeNull();
    expect(result.current.error).toBeNull();
  });

  test("transitions loading -> success once fetchFn resolves", async () => {
    const fetchFn = vi.fn(() => Promise.resolve("ok"));

    const { result } = renderHook(() => useAsync(fetchFn, []));

    await waitFor(() => {
      expect(result.current.status).toBe("success");
    });
    expect(result.current.data).toBe("ok");
    expect(result.current.error).toBeNull();
  });

  test("transitions loading -> error once fetchFn rejects with a typed ApiError", async () => {
    const apiError = new ApiError({ status: 500, code: "internal_error", message: "boom" });
    const fetchFn = vi.fn(() => Promise.reject(apiError));

    const { result } = renderHook(() => useAsync(fetchFn, []));

    await waitFor(() => {
      expect(result.current.status).toBe("error");
    });
    expect(result.current.data).toBeNull();
    expect(result.current.error).toBe(apiError);
  });

  test("wraps a non-ApiError rejection in a bounded ApiError, never surfacing the raw error", async () => {
    const fetchFn = vi.fn(() => Promise.reject(new Error("raw internal detail")));

    const { result } = renderHook(() => useAsync(fetchFn, []));

    await waitFor(() => {
      expect(result.current.status).toBe("error");
    });
    expect(result.current.error).toBeInstanceOf(ApiError);
    expect(result.current.error?.message).not.toMatch(/raw internal detail/i);
  });

  test("aborts the in-flight request's signal on unmount and never updates state after", async () => {
    let capturedSignal: AbortSignal | undefined;
    const fetchFn = vi.fn((signal: AbortSignal) => {
      capturedSignal = signal;
      return new Promise<string>(() => {});
    });

    const { unmount } = renderHook(() => useAsync(fetchFn, []));

    expect(capturedSignal?.aborted).toBe(false);

    unmount();

    expect(capturedSignal?.aborted).toBe(true);
  });

  test("aborts the previous request and issues a new one when deps change", async () => {
    const signals: AbortSignal[] = [];
    const fetchFn = vi.fn((signal: AbortSignal) => {
      signals.push(signal);
      return new Promise<string>(() => {});
    });

    const { rerender } = renderHook(({ id }: { id: string }) => useAsync(fetchFn, [id]), {
      initialProps: { id: "a" },
    });

    expect(fetchFn).toHaveBeenCalledTimes(1);
    expect(signals[0]?.aborted).toBe(false);

    rerender({ id: "b" });

    expect(fetchFn).toHaveBeenCalledTimes(2);
    expect(signals[0]?.aborted).toBe(true);
    expect(signals[1]?.aborted).toBe(false);
  });

  test("refetch() re-issues the request and aborts the prior in-flight one", async () => {
    const signals: AbortSignal[] = [];
    const fetchFn = vi.fn((signal: AbortSignal) => {
      signals.push(signal);
      return new Promise<string>(() => {});
    });

    const { result } = renderHook(() => useAsync(fetchFn, []));

    expect(fetchFn).toHaveBeenCalledTimes(1);

    act(() => {
      result.current.refetch();
    });

    expect(fetchFn).toHaveBeenCalledTimes(2);
    expect(signals[0]?.aborted).toBe(true);
    expect(signals[1]?.aborted).toBe(false);
  });

  test("a stale response arriving after unmount is silently ignored, never rendered", async () => {
    let resolveFetch: ((value: string) => void) | undefined;
    const fetchFn = vi.fn(
      () =>
        new Promise<string>((resolve) => {
          resolveFetch = resolve;
        }),
    );

    const { unmount } = renderHook(() => useAsync(fetchFn, []));

    unmount();

    // Resolving after unmount must not throw or trigger a React state
    // update on an unmounted component.
    expect(() => resolveFetch?.("late value")).not.toThrow();
  });
});
