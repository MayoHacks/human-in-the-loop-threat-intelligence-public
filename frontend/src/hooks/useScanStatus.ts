import { useSyncExternalStore } from "react";
import { getNetworkMode, type NetworkDiscoveryMode } from "../api/network";
import { getScanStatus, isScanActive, type ScanJob } from "../api/networkScan";

interface ScanSnapshot {
  mode: NetworkDiscoveryMode | null;
  job: ScanJob | null;
  ready: boolean;
  error: boolean;
  announcement: string;
}
const INITIAL: ScanSnapshot = { mode: null, job: null, ready: false, error: false, announcement: "" };
let snapshot = INITIAL;
const listeners = new Set<() => void>();
let timer: ReturnType<typeof setTimeout> | undefined;
let controller: AbortController | undefined;
let modeController: AbortController | undefined;
let lastPoll = -Infinity;
let revision = 0;

function publish(next: ScanSnapshot) {
  snapshot = next;
  listeners.forEach((listener) => listener());
}
function announce(job: ScanJob | null): string {
  if (isScanActive(job) && !isScanActive(snapshot.job)) return "Scan started.";
  if (!isScanActive(job) && isScanActive(snapshot.job)) return "Scan finished.";
  return snapshot.announcement;
}
function stopPoll() {
  clearTimeout(timer);
  controller?.abort();
  controller = undefined;
}
function schedule(delay: number) {
  clearTimeout(timer);
  if (listeners.size === 0 || snapshot.mode !== "active" || document.hidden) return;
  timer = setTimeout(() => { void poll(); }, Math.max(delay, 1000 - (Date.now() - lastPoll)));
}
async function poll() {
  if (listeners.size === 0 || snapshot.mode !== "active" || document.hidden || controller) return;
  lastPoll = Date.now();
  const current = new AbortController();
  controller = current;
  const version = revision;
  try {
    const { job } = await getScanStatus(current.signal);
    if (!current.signal.aborted && version === revision) {
      publish({ ...snapshot, job, ready: true, error: false, announcement: announce(job) });
    }
  } catch {
    if (!current.signal.aborted) publish({ ...snapshot, error: true });
  } finally {
    if (controller === current) {
      controller = undefined;
      schedule(isScanActive(snapshot.job) ? 2000 : 15000);
    }
  }
}
function visibilityChanged() {
  stopPoll();
  if (!document.hidden) schedule(0);
}
function loadMode() {
  modeController?.abort();
  const current = new AbortController();
  modeController = current;
  void getNetworkMode(current.signal).then(({ mode }) => {
    if (current.signal.aborted) return;
    publish({ ...snapshot, mode, ready: mode !== "active", error: false });
    schedule(0);
  }).catch(() => {
    if (!current.signal.aborted) publish({ ...snapshot, error: true });
  });
}
function subscribe(listener: () => void) {
  listeners.add(listener);
  if (listeners.size === 1) {
    document.addEventListener("visibilitychange", visibilityChanged);
    loadMode();
  }
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) {
      stopPoll();
      modeController?.abort();
      document.removeEventListener("visibilitychange", visibilityChanged);
      snapshot = INITIAL;
      revision += 1;
      // Preserve lastPoll across rapid remounts to keep the rate bounded.
    }
  };
}
/** One browser-wide source: multiple consumers never create duplicate pollers. */
export function useScanStatus(): ScanSnapshot {
  return useSyncExternalStore(subscribe, () => snapshot);
}
/** Publish a user-requested mutation result immediately; disregard an older status response. */
export function setScanJob(job: ScanJob) {
  revision += 1;
  stopPoll();
  publish({ ...snapshot, job, ready: true, error: false, announcement: announce(job) });
  schedule(2000);
}
/** A conflict may mean another tab started a scan. Still obey the global rate limit. */
export function requestScanStatus() { schedule(0); }
/** A person asked again after a failure. A mode that was never read is read; otherwise the status is. */
export function retryScanStatus() {
  if (snapshot.mode === null) loadMode();
  else schedule(0);
}
