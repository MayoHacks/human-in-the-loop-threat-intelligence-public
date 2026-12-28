import { ApiError, apiFetch } from "./client";

export type ScanProfile = "quick" | "standard";
export type ScanJobState = "running" | "importing" | "assessing" | "done" | "failed" | "cancelled" | "timed_out" | "imported_not_assessed";
export type ScanTask = "discovering_hosts" | "resolving_names" | "scanning_ports" | "detecting_services" | "tracing_routes";
export type ScanFailure = "nmap_start_failed" | "nmap_exit_error" | "no_result_file" | "import_failed" | "stop_failed" | "internal_error";
export interface ScanJob {
  scan_id: string;
  state: ScanJobState;
  profile: ScanProfile;
  elapsed_seconds: number;
  task: ScanTask | null;
  task_percent: number | null;
  remaining_seconds: number | null;
  hosts_found: number | null;
  import_id: string | null;
  cancel_requested: boolean;
  /** For a failed scan, the step that failed; fixed words from the server, never scan content. */
  failure?: ScanFailure | null;
  /** Nmap's own exit code, only with `nmap_exit_error`. */
  exit_code?: number | null;
}
export interface ScanDetectResponse {
  nmap_available: boolean;
  nmap_version: string | null;
  unavailable_reason: "nmap_missing" | "nmap_too_old" | null;
  targets: string[];
  uses_configured_ranges: boolean;
  profiles: { name: ScanProfile; top_ports: number; overall_timeout_minutes: number }[];
}
export interface ScanAttempt {
  scan_id: string;
  started_at: string;
  finished_at: string | null;
  profile: string;
  target: string;
  nmap_version: string;
  outcome: string;
  import_id: string | null;
}
export interface ScanStatusResponse { job: ScanJob | null }
export interface ScanAttemptsResponse { attempts: ScanAttempt[] }
export interface ScanStartRequest { profile: ScanProfile; target: string; attested: true }

const ERROR_WORDS: Readonly<Record<string, string>> = {
  scan_disabled: "Scanning is off. Start the server with NETWORK_DISCOVERY_MODE=active to turn it on. Steps are in the README under “Turn on scanning”.",
  peer_not_loopback: "Scan unavailable. Open this machine's own dashboard.",
  host_not_local: "Scan unavailable. Open this machine's own dashboard.",
  origin_not_allowed: "Scan unavailable. Open this machine's own dashboard.",
  token_invalid: "Scan unavailable. Reload this machine's own dashboard.",
  content_type_not_json: "The scan request could not be sent.",
  body_too_large: "The scan request could not be sent.",
  body_invalid: "The scan request could not be sent.",
  attestation_missing: "A scan requires the attestation that the network is one you own or are authorized to scan.",
  unknown_profile: "The scan profile must be quick or standard.",
  target_malformed: "The network must be written like 192.0.2.0/24 (a /24 or smaller).",
  target_not_private: "Only private networks (10.x, 172.16-31.x, 192.168.x) can be scanned.",
  target_too_large: "The network is larger than a /24 (256 addresses).",
  target_outside_allowed_range: "That network is not one this computer is attached to.",
  no_allowed_range: "No private network attached to this computer was found.",
  nmap_missing: "Nmap was not found.",
  nmap_too_old: "The installed Nmap is older than this feature supports.",
  scan_shutting_down: "The application is shutting down, so no scan can start.",
  scan_already_running: "A scan is already running.",
  no_scan_running: "No scan is running.",
  scan_not_cancellable: "Already being saved",
};

export function scanErrorMessage(error: unknown): string {
  return error instanceof ApiError && error.code !== null && Object.hasOwn(ERROR_WORDS, error.code)
    ? ERROR_WORDS[error.code] ?? "Scan unavailable. Please try again later."
    : "Scan unavailable. Please try again later.";
}

// Discard server text and details, even from errors, so a token can never escape in a message.
async function scanFetch<T>(path: string, init: RequestInit): Promise<T> {
  try {
    return await apiFetch<T>(path, init);
  } catch (error: unknown) {
    throw new ApiError({
      status: error instanceof ApiError ? error.status : null,
      code: error instanceof ApiError && error.code !== null && Object.hasOwn(ERROR_WORDS, error.code) ? error.code : null,
      message: scanErrorMessage(error),
    });
  }
}

// A page-session value, never persisted. A failed/aborted fetch is not cached.
let token: string | null = null;
let tokenRequest: { controller: AbortController; promise: Promise<string>; users: number } | null = null;
function unavailable() {
  return new ApiError({ status: null, code: null, message: "Scan unavailable. Please try again later." });
}
export function getScanToken(signal?: AbortSignal): Promise<string> {
  if (signal?.aborted) return Promise.reject(unavailable());
  if (token !== null) return Promise.resolve(token);
  if (tokenRequest === null) {
    const controller = new AbortController();
    const pending = { controller, users: 0, promise: Promise.resolve("") };
    pending.promise = scanFetch<{ token: string }>("/api/v1/network/scan/token", { method: "GET", signal: controller.signal })
      .then((response) => {
        if (controller.signal.aborted || typeof response.token !== "string" || response.token.length === 0) throw unavailable();
        token = response.token;
        return token;
      }).finally(() => { if (tokenRequest === pending) tokenRequest = null; });
    tokenRequest = pending;
  }
  const pending = tokenRequest;
  pending.users += 1;
  return new Promise<string>((resolve, reject) => {
    let finished = false;
    const finish = () => {
      if (finished) return false;
      finished = true;
      signal?.removeEventListener("abort", abort);
      pending.users -= 1;
      if (pending.users === 0 && tokenRequest === pending) {
        pending.controller.abort();
        tokenRequest = null;
      }
      return true;
    };
    const abort = () => { if (finish()) reject(unavailable()); };
    signal?.addEventListener("abort", abort, { once: true });
    pending.promise.then((value) => { if (finish()) resolve(value); }, (error: unknown) => { if (finish()) reject(error); });
  });
}

async function withToken<T>(path: string, init: RequestInit): Promise<T> {
  const signal = init.signal ?? undefined;
  const firstToken = await getScanToken(signal);
  const send = (value: string) => signal?.aborted ? Promise.reject(unavailable()) : scanFetch<T>(path, { ...init, headers: { ...init.headers, "X-Scan-Token": value } });
  try {
    return await send(firstToken);
  } catch (error: unknown) {
    if (!(error instanceof ApiError) || error.status !== 403 || error.code !== "token_invalid" || signal?.aborted) throw error;
    // A concurrent caller may already have refreshed this same rejected token.
    if (token === firstToken) token = null;
    return send(await getScanToken(signal));
  }
}

export function detectScan(signal?: AbortSignal): Promise<ScanDetectResponse> {
  return withToken("/api/v1/network/scan/detect", { method: "GET", signal });
}
export function startScan(request: ScanStartRequest, signal?: AbortSignal): Promise<ScanJob> {
  return withToken("/api/v1/network/scan/start", {
    method: "POST", headers: { "Content-Type": "application/json" }, signal,
    body: JSON.stringify({ profile: request.profile, target: request.target, attested: request.attested }),
  });
}
export function cancelScan(signal?: AbortSignal): Promise<ScanJob> {
  return withToken("/api/v1/network/scan/cancel", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: "{}", signal,
  });
}
export function getScanStatus(signal?: AbortSignal): Promise<ScanStatusResponse> {
  return scanFetch("/api/v1/network/scan/status", { method: "GET", signal });
}
export function getScanAttempts(signal?: AbortSignal): Promise<ScanAttemptsResponse> {
  return scanFetch("/api/v1/network/scan/attempts", { method: "GET", signal });
}
/** Fixed words for why a scan failed. Nothing from the server's text is shown, only these. */
export function failureMessage(job: ScanJob): string | null {
  switch (job.failure) {
    case "nmap_exit_error":
      return `Nmap reported an error${typeof job.exit_code === "number" ? ` (exit code ${job.exit_code})` : ""}. This often means the chosen network is a virtual one with no usable connection from this computer. Try another network.`;
    case "nmap_start_failed":
      return "Nmap could not be started.";
    case "no_result_file":
      return "Nmap finished but wrote no result.";
    case "import_failed":
      return "Nmap finished, but its result could not be saved.";
    case "stop_failed":
      return "The scan could not be stopped cleanly. Check that no Nmap process is still running.";
    case "internal_error":
      return "The scan stopped unexpectedly.";
    default:
      return null;
  }
}
export function isScanActive(job: ScanJob | null): boolean {
  return job !== null && ["running", "importing", "assessing"].includes(job.state);
}
