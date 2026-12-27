import { apiFetch, apiUrl } from "./client";
import type {
  NetworkAssetStatus,
  NetworkDeviceType,
  NetworkFinding,
  NetworkFindingCategory,
} from "./networkAssessment";

/**
 * The local report routes (`backend/app/api/v1/routes/network.py`; ADR-0018 amendment 2026-11-24,
 * 18H). One `POST` creates a report, two `GET` routes list and read them. A report is a human act
 * that records a person's observation for follow-up; it approves, rejects, escalates, and decides
 * nothing, and nothing is sent anywhere. The request carries only the device, the categories the
 * person chose, and a note: the server copies the evidence from the saved assessment itself.
 *
 * This is the second production file allowed to contain the quoted `POST` verb (the first is
 * `reviews.ts`); `approved-mutation-boundary.test.ts` enforces that, and that no other mutating
 * verb exists anywhere. Every string is displayed as text only (ADR-0018 D11).
 */

export const MAX_REPORT_NOTE_CHARS = 2000;

export interface CreateNetworkReportRequest {
  asset_id: string;
  categories: NetworkFindingCategory[];
  note: string;
  include_label?: boolean;
}

export interface NetworkReportAsset {
  asset_id: string;
  address: string;
  hostnames: string[];
  subnet: string;
}

export interface NetworkReportAssessmentInfo {
  generated_at: string;
  baseline_import_id: string | null;
  snapshot_kev: string | null;
  snapshot_nvd: string | null;
  snapshot_epss: string | null;
  rule_versions: Record<string, string>;
  inputs_missing: string[];
}

export interface NetworkReport {
  data_origin: "local_network_observation";
  data_label: string;
  assessment_label: string;
  report_id: string;
  created_at: string;
  import_id: string;
  asset: NetworkReportAsset;
  device_type: NetworkDeviceType | null;
  statuses: NetworkAssetStatus[];
  display_status: NetworkAssetStatus;
  /** The status in the required wording: "possible match" and "no known issues as of <date>",
   * never "vulnerable" or "safe". */
  status_words: string;
  findings: NetworkFinding[];
  assessment: NetworkReportAssessmentInfo;
  note: string;
  label?: { name: string; as_of: string } | null;
  /** The whole data notice when the report holds KEV, NVD, or EPSS content, else null. */
  data_notice: string | null;
}

export interface NetworkReportSummary {
  report_id: string;
  created_at: string;
  asset_id: string;
  categories: NetworkFindingCategory[];
  has_note: boolean;
}

function reportsPath(importId: string): string {
  return `/api/v1/network/imports/${encodeURIComponent(importId)}/reports`;
}

/** Creates one report. Errors: `404 assessment_not_found`, `422 report_invalid`, `409
 * report_limit_reached`, `413 report_too_large`, `415 report_unsupported_media_type`. */
export function createNetworkReport(
  importId: string,
  request: CreateNetworkReportRequest,
  signal?: AbortSignal,
): Promise<NetworkReport> {
  return apiFetch<NetworkReport>(reportsPath(importId), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
    signal,
  });
}

/** The import's reports, newest first. */
export function listNetworkReports(
  importId: string,
  signal?: AbortSignal,
): Promise<NetworkReportSummary[]> {
  return apiFetch<NetworkReportSummary[]>(reportsPath(importId), { method: "GET", signal });
}

/** One report. */
export function getNetworkReport(
  importId: string,
  reportId: string,
  signal?: AbortSignal,
): Promise<NetworkReport> {
  return apiFetch<NetworkReport>(`${reportsPath(importId)}/${encodeURIComponent(reportId)}`, {
    method: "GET",
    signal,
  });
}

/** The address the browser follows to download a report as Markdown (the server answers with a
 * file attachment). The page writes no file itself. */
export function networkReportMarkdownUrl(importId: string, reportId: string): string {
  return apiUrl(`${reportsPath(importId)}/${encodeURIComponent(reportId)}?format=markdown`);
}
