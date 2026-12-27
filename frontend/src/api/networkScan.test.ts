import { beforeEach, expect, test, vi } from "vitest";
import { ApiError, apiFetch } from "./client";

vi.mock("./client", async (original) => ({ ...await original<typeof import("./client")>(), apiFetch: vi.fn() }));
let api: typeof import("./networkScan");
beforeEach(async () => {
  vi.resetModules();
  vi.mocked(apiFetch).mockReset();
  api = await import("./networkScan");
});
function failure(code: string, status = 403) {
  return new ApiError({ code, status, message: "synthetic-secret must never escape", details: "synthetic-secret" });
}

test("six routes use exact methods, bodies, headers and signals; one token is reused", async () => {
  vi.mocked(apiFetch).mockResolvedValue({ token: "synthetic-token" });
  const signal = new AbortController().signal;
  await api.getScanToken(signal);
  await api.detectScan(signal);
  await api.startScan({ profile: "quick", target: "192.0.2.0/24", attested: true, extra: "discard" } as Parameters<typeof api.startScan>[0], signal);
  await api.cancelScan(signal);
  await api.getScanStatus(signal);
  await api.getScanAttempts(signal);
  expect(apiFetch).toHaveBeenCalledTimes(6);
  const calls = vi.mocked(apiFetch).mock.calls;
  expect(calls[0]?.[0]).toBe("/api/v1/network/scan/token");
  expect(calls[0]?.[1]).toEqual({ method: "GET", signal: expect.any(AbortSignal) });
  expect(calls[1]).toEqual(["/api/v1/network/scan/detect", { method: "GET", signal, headers: { "X-Scan-Token": "synthetic-token" } }]);
  expect(calls[2]).toEqual(["/api/v1/network/scan/start", { method: "POST", signal, headers: { "Content-Type": "application/json", "X-Scan-Token": "synthetic-token" }, body: JSON.stringify({ profile: "quick", target: "192.0.2.0/24", attested: true }) }]);
  expect(calls[3]).toEqual(["/api/v1/network/scan/cancel", { method: "POST", signal, headers: { "Content-Type": "application/json", "X-Scan-Token": "synthetic-token" }, body: "{}" }]);
  expect(calls[4]).toEqual(["/api/v1/network/scan/status", { method: "GET", signal }]);
  expect(calls[5]).toEqual(["/api/v1/network/scan/attempts", { method: "GET", signal }]);
});

test.each(["detectScan", "cancelScan", "startScan"] as const)("%s refreshes only a rejected token and retries exactly once", async (name) => {
  vi.mocked(apiFetch).mockResolvedValueOnce({ token: "old" }).mockRejectedValueOnce(failure("token_invalid"))
    .mockResolvedValueOnce({ token: "new" }).mockResolvedValueOnce({ state: "running" });
  const invoke = () => name === "startScan" ? api.startScan({ profile: "standard", target: "192.0.2.0/24", attested: true }) : api[name]();
  await invoke();
  expect(apiFetch).toHaveBeenCalledTimes(4);
  expect(vi.mocked(apiFetch).mock.calls[3]?.[1]?.headers).toMatchObject({ "X-Scan-Token": "new" });
  vi.mocked(apiFetch).mockRejectedValueOnce(failure("token_invalid")).mockResolvedValueOnce({ token: "third" }).mockRejectedValueOnce(failure("token_invalid"));
  await expect(invoke()).rejects.toMatchObject({ code: "token_invalid", details: null });
  expect(apiFetch).toHaveBeenCalledTimes(7);
});

test.each([403, 422, 503])( "non-token failure %s never retries or leaks text/details", async (status) => {
  vi.mocked(apiFetch).mockResolvedValueOnce({ token: "synthetic-token" }).mockRejectedValue(failure("origin_not_allowed", status));
  await expect(api.detectScan()).rejects.toMatchObject({ message: "Scan unavailable. Open this machine's own dashboard.", details: null });
  expect(apiFetch).toHaveBeenCalledTimes(2);
});

test("a token failure never sends detect/start/cancel and is not cached", async () => {
  vi.mocked(apiFetch).mockRejectedValueOnce(failure("token_invalid"));
  await expect(api.detectScan()).rejects.toMatchObject({ code: "token_invalid" });
  expect(apiFetch).toHaveBeenCalledTimes(1);
  vi.mocked(apiFetch).mockResolvedValue({ token: "synthetic-token" });
  await api.detectScan();
  expect(apiFetch).toHaveBeenCalledTimes(3);
});

test("concurrent consumers share one token fetch; aborting one leaves the other intact", async () => {
  let finish!: (value: { token: string }) => void;
  vi.mocked(apiFetch).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  const controller = new AbortController();
  const cancelled = api.getScanToken(controller.signal);
  const other = api.getScanToken();
  const rejected = expect(cancelled).rejects.toMatchObject({ code: null });
  controller.abort();
  finish({ token: "shared" });
  await rejected;
  await expect(other).resolves.toBe("shared");
  expect(apiFetch).toHaveBeenCalledTimes(1);
});

test("aborting all token consumers aborts transport and permits a fresh request", async () => {
  let finish!: (value: { token: string }) => void;
  vi.mocked(apiFetch).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  const controller = new AbortController();
  const pending = api.detectScan(controller.signal);
  const rejected = expect(pending).rejects.toMatchObject({ code: null });
  controller.abort();
  expect(vi.mocked(apiFetch).mock.calls[0]?.[1]?.signal?.aborted).toBe(true);
  finish({ token: "stale" });
  await rejected;
  vi.mocked(apiFetch).mockResolvedValue({ token: "fresh" });
  await expect(api.getScanToken()).resolves.toBe("fresh");
  expect(apiFetch).toHaveBeenCalledTimes(2);
});

test.each(["__proto__", "constructor", "unrecognized"])("unexpected error code %s is fixed text", async (code) => {
  vi.mocked(apiFetch).mockRejectedValue(failure(code));
  await expect(api.getScanStatus()).rejects.toMatchObject({ code: null, message: "Scan unavailable. Please try again later." });
  expect(api.scanErrorMessage(failure(code))).toBe("Scan unavailable. Please try again later.");
});

test.each([
  "scan_disabled", "peer_not_loopback", "host_not_local", "origin_not_allowed", "token_invalid",
  "content_type_not_json", "body_too_large", "body_invalid", "attestation_missing", "unknown_profile",
  "target_malformed", "target_not_private", "target_too_large", "target_outside_allowed_range", "no_allowed_range",
  "nmap_missing", "nmap_too_old", "scan_shutting_down", "scan_already_running", "no_scan_running", "scan_not_cancellable",
])("contract error %s has fixed words independent of server text", (code) => {
  const words = api.scanErrorMessage(failure(code));
  expect(words).not.toContain("synthetic-secret");
  expect(words).not.toBe("Scan unavailable. Please try again later.");
});
