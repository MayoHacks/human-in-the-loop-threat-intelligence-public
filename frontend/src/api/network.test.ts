import { describe, expect, test, vi } from "vitest";

import { apiFetch } from "./client";
import { getNetworkImport, getNetworkMode, listNetworkImports } from "./network";

vi.mock("./client", () => ({
  apiFetch: vi.fn(),
}));

describe("network api", () => {
  test("getNetworkMode issues one GET to the mode route", async () => {
    vi.mocked(apiFetch).mockResolvedValue({ mode: "off" });

    await expect(getNetworkMode()).resolves.toEqual({ mode: "off" });

    expect(apiFetch).toHaveBeenCalledWith("/api/v1/network/mode", {
      method: "GET",
      signal: undefined,
    });
  });

  test("listNetworkImports issues one GET and forwards the abort signal", async () => {
    vi.mocked(apiFetch).mockResolvedValue([]);
    const controller = new AbortController();

    await listNetworkImports(controller.signal);

    expect(apiFetch).toHaveBeenCalledWith("/api/v1/network/imports", {
      method: "GET",
      signal: controller.signal,
    });
  });

  test("getNetworkImport encodes the identifier and never sends a body", async () => {
    vi.mocked(apiFetch).mockResolvedValue({});

    await getNetworkImport("a/b c");

    const [path, options] = vi.mocked(apiFetch).mock.calls.at(-1) ?? [];
    expect(path).toBe("/api/v1/network/imports/a%2Fb%20c");
    expect(options).toEqual({ method: "GET", signal: undefined });
  });
});
