import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { getNetworkMode } from "../api/network";
import { getScanStatus, type ScanJob } from "../api/networkScan";
import { requestScanStatus, retryScanStatus, setScanJob, useScanStatus } from "./useScanStatus";

vi.mock("../api/network", () => ({ getNetworkMode: vi.fn() }));
vi.mock("../api/networkScan", async (original) => ({ ...await original<typeof import("../api/networkScan")>(), getScanStatus: vi.fn() }));
const job: ScanJob = { scan_id: "synthetic", state: "running", profile: "quick", elapsed_seconds: 3,
  task: null, task_percent: null, remaining_seconds: null, hosts_found: null, import_id: null, cancel_requested: false };
let clock = 2_000_000_000_000;
beforeEach(() => {
  vi.useFakeTimers();
  clock += 1_000_000;
  vi.setSystemTime(clock);
  vi.mocked(getNetworkMode).mockReset().mockResolvedValue({ mode: "active" });
  vi.mocked(getScanStatus).mockReset().mockResolvedValue({ job: null });
  Object.defineProperty(document, "hidden", { configurable: true, value: false });
});
afterEach(() => { cleanup(); vi.useRealTimers(); });
async function advance(ms = 0) { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); }
function hidden(value: boolean) {
  Object.defineProperty(document, "hidden", { configurable: true, value });
  act(() => document.dispatchEvent(new Event("visibilitychange")));
}

test.each(["off", "passive"] as const)("%s reads mode once and never polls scan routes", async (mode) => {
  vi.mocked(getNetworkMode).mockResolvedValue({ mode });
  const hook = renderHook(useScanStatus);
  await advance(60_000);
  expect(hook.result.current.mode).toBe(mode);
  expect(getNetworkMode).toHaveBeenCalledTimes(1);
  expect(getScanStatus).not.toHaveBeenCalled();
});

test("multiple consumers share one poller, idle every 15 seconds and active every 2 seconds", async () => {
  const first = renderHook(useScanStatus);
  const second = renderHook(useScanStatus);
  await advance();
  expect(getNetworkMode).toHaveBeenCalledTimes(1);
  expect(getScanStatus).toHaveBeenCalledTimes(1);
  await advance(14_999);
  expect(getScanStatus).toHaveBeenCalledTimes(1);
  vi.mocked(getScanStatus).mockResolvedValue({ job });
  await advance(1);
  expect(first.result.current.job).toEqual(job);
  expect(second.result.current.announcement).toBe("Scan started.");
  await advance(1_999);
  expect(getScanStatus).toHaveBeenCalledTimes(2);
  await advance(1);
  expect(getScanStatus).toHaveBeenCalledTimes(3);
  vi.mocked(getScanStatus).mockResolvedValue({ job: { ...job, state: "done" } });
  await advance(2000);
  expect(first.result.current.announcement).toBe("Scan finished.");
  first.unmount();
  await advance(15_000);
  expect(getScanStatus).toHaveBeenCalledTimes(5);
  second.unmount();
  await advance(60_000);
  expect(getScanStatus).toHaveBeenCalledTimes(5);
});

test("hidden pages pause, abort in-flight status, ignore late responses, and resume at a bounded rate", async () => {
  let finish!: (value: { job: ScanJob }) => void;
  vi.mocked(getScanStatus).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  const hook = renderHook(useScanStatus);
  await advance();
  const signal = vi.mocked(getScanStatus).mock.calls[0]?.[0];
  hidden(true);
  expect(signal?.aborted).toBe(true);
  await act(async () => finish({ job }));
  expect(hook.result.current.job).toBeNull();
  await advance(10_000);
  expect(getScanStatus).toHaveBeenCalledTimes(1);
  hidden(false);
  await advance();
  expect(getScanStatus).toHaveBeenCalledTimes(2);
  hidden(true); hidden(false); hidden(true); hidden(false);
  await advance(999);
  expect(getScanStatus).toHaveBeenCalledTimes(2);
  await advance(1);
  expect(getScanStatus).toHaveBeenCalledTimes(3);
});

test("starts hidden without polling and aborts mode lookup on final unmount", async () => {
  hidden(true);
  const hook = renderHook(useScanStatus);
  await advance(20_000);
  expect(getScanStatus).not.toHaveBeenCalled();
  hook.unmount();
  expect(vi.mocked(getNetworkMode).mock.calls[0]?.[0]?.aborted).toBe(true);
  hidden(false);
  await advance(20_000);
  expect(getScanStatus).not.toHaveBeenCalled();
});

test("unmount aborts status, and late completion cannot revive the poller", async () => {
  let finish!: (value: { job: null }) => void;
  vi.mocked(getScanStatus).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  const hook = renderHook(useScanStatus);
  await advance();
  hook.unmount();
  expect(vi.mocked(getScanStatus).mock.calls[0]?.[0]?.aborted).toBe(true);
  await act(async () => finish({ job: null }));
  await advance(60_000);
  expect(getScanStatus).toHaveBeenCalledTimes(1);
});

test("user mutation result wins over stale status and conflict refresh stays rate limited", async () => {
  let finish!: (value: { job: null }) => void;
  vi.mocked(getScanStatus).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  const hook = renderHook(useScanStatus);
  await advance();
  act(() => setScanJob(job));
  await act(async () => finish({ job: null }));
  expect(hook.result.current.job).toEqual(job);
  act(() => { requestScanStatus(); requestScanStatus(); });
  await advance(999);
  expect(getScanStatus).toHaveBeenCalledTimes(1);
  await advance(1);
  expect(getScanStatus).toHaveBeenCalledTimes(2);
});

test("status errors retain an active job and recover on the next bounded poll", async () => {
  vi.mocked(getScanStatus).mockResolvedValueOnce({ job }).mockRejectedValueOnce(new Error("synthetic"));
  const hook = renderHook(useScanStatus);
  await advance();
  await advance(2000);
  expect(hook.result.current.error).toBe(true);
  expect(hook.result.current.job).toEqual(job);
  await advance(2000);
  expect(hook.result.current.error).toBe(false);
});

test("trying again reads the mode that failed, and afterwards only the status", async () => {
  vi.mocked(getNetworkMode).mockRejectedValueOnce(new Error("synthetic"));
  const hook = renderHook(useScanStatus);
  await advance(60_000);
  expect(hook.result.current.error).toBe(true);
  expect(getScanStatus).not.toHaveBeenCalled();
  act(() => retryScanStatus());
  await advance();
  expect(hook.result.current).toMatchObject({ mode: "active", ready: true, error: false });
  expect(getNetworkMode).toHaveBeenCalledTimes(2);
  expect(getScanStatus).toHaveBeenCalledTimes(1);
  act(() => retryScanStatus());
  await advance(1000);
  expect(getNetworkMode).toHaveBeenCalledTimes(2);
  expect(getScanStatus).toHaveBeenCalledTimes(2);
});
