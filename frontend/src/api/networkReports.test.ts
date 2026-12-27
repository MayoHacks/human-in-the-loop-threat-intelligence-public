import { beforeEach, describe, expect, test, vi } from "vitest";

import { apiFetch } from "./client";
import {
  MAX_REPORT_NOTE_CHARS,
  createNetworkReport,
  getNetworkReport,
  listNetworkReports,
  networkReportMarkdownUrl,
} from "./networkReports";

vi.mock("./client", () => ({
  apiFetch: vi.fn(),
  apiUrl: (path: string) => `http://127.0.0.1:8000${path}`,
}));

const IMPORT_ID = "a".repeat(64);
const REPORT_ID = "b".repeat(64);

describe("network reports api", () => {
  beforeEach(() => {
    vi.mocked(apiFetch).mockReset();
  });

  test("createNetworkReport sends one JSON POST carrying only the device, the categories, and the note", async () => {
    vi.mocked(apiFetch).mockResolvedValue({ report_id: REPORT_ID });
    const request = {
      asset_id: "asset-1",
      categories: ["baseline_deviation" as const],
      note: "seen",
    };

    await createNetworkReport(IMPORT_ID, request);

    expect(apiFetch).toHaveBeenCalledTimes(1);
    const [path, options] = vi.mocked(apiFetch).mock.calls[0] ?? [];
    expect(path).toBe(`/api/v1/network/imports/${IMPORT_ID}/reports`);
    expect(options?.method).toBe("POST");
    expect(options?.headers).toEqual({ "Content-Type": "application/json" });
    expect(JSON.parse(String(options?.body))).toEqual(request);
  });

  test("the list and read routes are plain GETs with no body, and forward the abort signal", async () => {
    vi.mocked(apiFetch).mockResolvedValue([]);
    const controller = new AbortController();

    await listNetworkReports(IMPORT_ID, controller.signal);
    await getNetworkReport(IMPORT_ID, REPORT_ID);

    expect(apiFetch).toHaveBeenNthCalledWith(1, `/api/v1/network/imports/${IMPORT_ID}/reports`, {
      method: "GET",
      signal: controller.signal,
    });
    expect(apiFetch).toHaveBeenNthCalledWith(
      2,
      `/api/v1/network/imports/${IMPORT_ID}/reports/${REPORT_ID}`,
      { method: "GET", signal: undefined },
    );
  });

  test("a requested label is represented by the opt-in flag only", async () => {
    await createNetworkReport(IMPORT_ID, {
      asset_id: "asset-1", categories: [], note: "Example note", include_label: true,
    });
    const [, options] = vi.mocked(apiFetch).mock.calls[0]!;
    expect(JSON.parse(String(options?.body))).toEqual({
      asset_id: "asset-1", categories: [], note: "Example note", include_label: true,
    });
  });

  test("identifiers are encoded and the Markdown download is a link to the attachment route", () => {
    expect(networkReportMarkdownUrl("a/b c", "d e")).toBe(
      "http://127.0.0.1:8000/api/v1/network/imports/a%2Fb%20c/reports/d%20e?format=markdown",
    );
  });

  test("the note limit is the server's", () => {
    expect(MAX_REPORT_NOTE_CHARS).toBe(2000);
  });
});
