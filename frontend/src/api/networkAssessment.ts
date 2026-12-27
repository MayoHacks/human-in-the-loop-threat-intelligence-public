import { apiFetch } from "./client";

/**
 * Hand-written response types mirroring the saved-assessment route
 * (`backend/app/api/v1/schemas/network.py`; ADR-0018 amendment 2026-11-23, ADR-0030). One `GET`,
 * no body, no mutation. Every string is displayed as text only (ADR-0018 D11). The assessment is a
 * machine assessment for a human reviewer, not a determination, and it shows content from KEV, NVD
 * and EPSS, so any view of it carries the whole data notice.
 */

export type NetworkConfidence = "high" | "medium" | "low";
export type NetworkAssetStatus = "bad" | "suspicious" | "good" | "normal" | "unknown";
export type NetworkFindingCategory =
  | "legacy_service"
  | "baseline_deviation"
  | "kev_name_match"
  | "kev_version_match"
  | "epss_high"
  | "unidentified_software";

export interface NetworkFinding {
  category: NetworkFindingCategory;
  rule: string;
  confidence: NetworkConfidence;
  evidence: string[];
}

export interface NetworkDeviceType {
  device_type: string;
  confidence: NetworkConfidence;
  evidence: string[];
  rule: string;
}

export interface NetworkAssetAssessment {
  asset_id: string;
  address: string;
  device_type: NetworkDeviceType | null;
  statuses: NetworkAssetStatus[];
  display_status: NetworkAssetStatus;
  findings: NetworkFinding[];
  notes: string[];
}

/** A saved assessment can be older than the public-data snapshots, so it carries when it was made
 * and the snapshot dates, and lists the inputs that were missing. */
export interface NetworkAssessment {
  data_origin: "local_network_observation";
  import_id: string;
  generated_at: string;
  baseline_import_id: string | null;
  snapshot_kev: string | null;
  snapshot_nvd: string | null;
  snapshot_epss: string | null;
  inputs_missing: string[];
  rule_versions: Record<string, string>;
  coverage: Record<string, number>;
  assessments: NetworkAssetAssessment[];
}

/** The assessment saved for one import. `404 assessment_not_found` when none was saved. */
export function getNetworkAssessment(
  importId: string,
  signal?: AbortSignal,
): Promise<NetworkAssessment> {
  return apiFetch<NetworkAssessment>(
    `/api/v1/network/imports/${encodeURIComponent(importId)}/assessment`,
    { method: "GET", signal },
  );
}
