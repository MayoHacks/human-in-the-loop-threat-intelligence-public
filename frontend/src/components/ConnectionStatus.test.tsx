import { render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, test, vi } from "vitest";

import { ApiError } from "../api/client";
import { getHealth } from "../api/health";
import { readAllStyles } from "../test/readStyles";
import { ConnectionStatus } from "./ConnectionStatus";

vi.mock("../api/health", () => ({
  getHealth: vi.fn(),
}));

describe("ConnectionStatus", () => {
  test("uses the theme border token for its panel", async () => {
    const globalStyles = await readAllStyles();

    expect(globalStyles).toMatch(/\.connection-status\s*\{[^}]*border:\s*1px solid var\(--border\)/s);
  });

  test("renders a loading state before the health check resolves", () => {
    vi.mocked(getHealth).mockReturnValue(new Promise(() => {}));

    render(<ConnectionStatus />);

    expect(screen.getByText(/checking api connection/i)).toBeInTheDocument();
  });

  test("aborts the in-flight request's AbortSignal when the component unmounts", () => {
    // This mock's call history is not reset between tests in this file (no
    // `clearMocks`/`restoreMocks` configured), so clear it here to get an
    // accurate per-test call count for the assertion below.
    vi.mocked(getHealth).mockClear();
    let capturedSignal: AbortSignal | undefined;
    vi.mocked(getHealth).mockImplementation((signal?: AbortSignal) => {
      capturedSignal = signal;
      // Simulates a still-pending health check at unmount time -- never
      // resolves or rejects on its own.
      return new Promise(() => {});
    });

    const { unmount } = render(<ConnectionStatus />);

    expect(getHealth).toHaveBeenCalledTimes(1);
    expect(capturedSignal).toBeInstanceOf(AbortSignal);
    expect(capturedSignal?.aborted).toBe(false);

    unmount();

    expect(capturedSignal?.aborted).toBe(true);
  });

  test("renders an ok state once the health check resolves", async () => {
    vi.mocked(getHealth).mockResolvedValue({ status: "ok" });

    render(<ConnectionStatus />);

    await waitFor(() => {
      expect(screen.getByText(/api connected/i)).toBeInTheDocument();
    });
  });

  test("renders a bounded error state when the health check fails", async () => {
    vi.mocked(getHealth).mockRejectedValue(
      new ApiError({ status: null, code: null, message: "network failure" }),
    );

    render(<ConnectionStatus />);

    await waitFor(() => {
      expect(screen.getByText(/api unreachable/i)).toBeInTheDocument();
    });
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  test("the error-rendered state has no detectable automated accessibility violations", async () => {
    vi.mocked(getHealth).mockRejectedValue(
      new ApiError({ status: null, code: null, message: "network failure" }),
    );

    const { container } = render(<ConnectionStatus />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });

    const results = await axe(container);

    expect(results).toHaveNoViolations();
  });
});
