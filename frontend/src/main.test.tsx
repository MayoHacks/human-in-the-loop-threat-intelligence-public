import { waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";

vi.mock("./api/health", () => ({
  getHealth: vi.fn(() => new Promise(() => {})),
}));

describe("main entry point", () => {
  beforeEach(() => {
    document.body.innerHTML = '<div id="root"></div>';
    vi.resetModules();
  });

  test("mounts App into #root and renders the persistent safety banner", async () => {
    await import("./main");

    await waitFor(() => {
      const root = document.getElementById("root");
      expect(root?.textContent ?? "").toMatch(/synthetic data/i);
    });
  });

  test("throws a clear, immediate error when #root is missing from the document", async () => {
    document.body.innerHTML = "";

    await expect(import("./main")).rejects.toThrow(/root element #root not found/i);
  });
});
