import { useEffect, useId, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import type { NetworkDiscoveryMode } from "../../api/network";
import { cancelScan, detectScan, getScanAttempts, isScanActive, scanErrorMessage, startScan, type ScanStartRequest } from "../../api/networkScan";
import { useAsync } from "../../hooks/useAsync";
import { requestScanStatus, retryScanStatus, setScanJob, useScanStatus } from "../../hooks/useScanStatus";
import { formatTimestampLocal } from "../../utils/format";
import { ExpandableList } from "../ExpandableList";
import { ScanConfirmDialog } from "./ScanConfirmDialog";
import { ScanProgress } from "./ScanProgress";

const OUTCOMES: Readonly<Record<string, string>> = {
  done: "finished", failed: "failed", cancelled: "cancelled", timed_out: "timed out",
  imported_not_assessed: "saved; assessment unfinished", running: "running", interrupted: "interrupted (the server stopped)",
};
export function ScanPanel({ mode }: { mode: NetworkDiscoveryMode }) {
  const heading = useId();
  const reasonId = useId();
  const status = useScanStatus();
  const enabled = mode === "active" && status.mode === "active";
  const detected = useAsync((signal) => enabled ? detectScan(signal) : Promise.resolve(null), [enabled]);
  const attempts = useAsync((signal) => enabled ? getScanAttempts(signal) : Promise.resolve(null), [enabled, status.job?.scan_id, status.job?.state]);
  const [confirming, setConfirming] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [savingJob, setSavingJob] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const request = useRef<AbortController | null>(null);
  const startButton = useRef<HTMLButtonElement>(null);
  useEffect(() => () => request.current?.abort(), []);
  const busy = isScanActive(status.job);
  const loadFailed = status.error || detected.status === "error";
  let reason: string | null = null;
  if (mode !== "active") reason = "Scanning is off. Start the server with NETWORK_DISCOVERY_MODE=active to turn it on. Steps are in the README under “Turn on scanning”.";
  else if (busy) reason = "A scan is already running."; // before any error: the server is busy with the scan itself
  else if (loadFailed) reason = "Scan unavailable. Could not load scan settings or status.";
  else if (!status.ready || detected.status === "loading" || detected.data === null) reason = "Checking scan availability…";
  else if (!detected.data.nmap_available) reason = detected.data.unavailable_reason === "nmap_too_old" ? "The installed Nmap is older than this feature supports." : "Nmap was not found.";
  else if (detected.data.targets.length === 0) reason = "No private network attached to this computer was found";

  async function beginScan(value: ScanStartRequest) {
    if (!enabled || busy || request.current !== null) return;
    const current = new AbortController();
    request.current = current;
    try {
      const job = await startScan(value, current.signal);
      if (current.signal.aborted) return;
      setScanJob(job);
      setConfirming(false);
      setError(null);
    } catch (failure: unknown) {
      if (failure instanceof ApiError && failure.code === "scan_already_running") requestScanStatus();
      throw failure;
    } finally {
      if (request.current === current) request.current = null;
    }
  }
  async function stopScan() {
    if (!enabled || !status.job || status.job.state !== "running" || request.current !== null) return;
    const current = new AbortController();
    request.current = current;
    setCancelling(true);
    setError(null);
    try {
      const job = await cancelScan(current.signal);
      if (!current.signal.aborted) setScanJob(job);
    } catch (failure: unknown) {
      if (current.signal.aborted) return;
      if (failure instanceof ApiError && failure.code === "scan_not_cancellable") setSavingJob(status.job.scan_id);
      else setError(scanErrorMessage(failure));
      requestScanStatus();
    } finally {
      if (request.current === current) request.current = null;
      if (!current.signal.aborted) setCancelling(false);
    }
  }
  // Only what failed is read again, so a list that already loaded stays on the page.
  function tryAgain() {
    if (detected.status === "error") detected.refetch();
    if (attempts.status === "error") attempts.refetch();
    retryScanStatus();
  }
  function closeDialog() {
    setConfirming(false);
    startButton.current?.focus();
  }

  return <section className="scan-panel" aria-labelledby={heading}>
    <h3 id={heading}>Scan your network</h3>
    <button type="button" ref={startButton} disabled={reason !== null} aria-describedby={reason !== null ? reasonId : undefined} onClick={() => setConfirming(true)}>Scan my network</button>
    {reason !== null && <p id={reasonId}>{reason}{enabled && detected.data?.nmap_available === false && <> <a href="https://nmap.org/download.html">Download Nmap</a></>}</p>}
    {mode === "active" && !busy && loadFailed && <button type="button" onClick={tryAgain}>Try again</button>}
    {error !== null && <p role="alert">{error}</p>}
    {enabled && status.job !== null && <ScanProgress job={status.job} onCancel={() => { void stopScan(); }} cancelling={cancelling} alreadySaving={savingJob === status.job.scan_id} />}
    {confirming && enabled && !busy && detected.data !== null && <ScanConfirmDialog detected={detected.data} onClose={closeDialog} onStart={beginScan} />}
    {attempts.status === "success" && attempts.data !== null && attempts.data.attempts.length > 0 && <section aria-label="Recent scans">
      <h4>Recent scans</h4>
      <ExpandableList name="recent-scans" noun="scans" items={attempts.data.attempts}>
        {(shown) => <ul>{shown.map((attempt) => <li key={attempt.scan_id}>
          {formatTimestampLocal(attempt.started_at)} · {attempt.profile === "quick" ? "Quick" : attempt.profile === "standard" ? "Standard" : "Unknown profile"} · {attempt.target} · {Object.hasOwn(OUTCOMES, attempt.outcome) ? OUTCOMES[attempt.outcome] : "unknown outcome"}
        </li>)}</ul>}
      </ExpandableList>
    </section>}
  </section>;
}
