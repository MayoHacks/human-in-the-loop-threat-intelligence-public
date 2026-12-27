import { apiFetch } from "./client";

/**
 * Hand-written response types mirroring the backend's read-only network routes
 * (`backend/app/api/v1/schemas/network.py`; ADR-0018 amendment 2026-11-22, ADR-0030). Three `GET`
 * requests, no body, no mutation. Every string here comes from a local import and is displayed as
 * text only (ADR-0018 D11).
 */

export type NetworkDiscoveryMode = "off" | "passive" | "active";

export interface NetworkModeResponse {
  mode: NetworkDiscoveryMode;
}

export interface NetworkImportSummary {
  import_id: string;
  source_format: "nmap_xml" | "csv_asset_list";
  source_file_name: string;
  source_size_bytes: number;
  tool_name: string;
  tool_version: string | null;
  scan_started_at: string | null;
  imported_at: string;
  mac_addresses_kept: boolean;
  host_count: number;
  service_count: number;
  link_count: number;
}

export interface NetworkAsset {
  asset_id: string;
  address: string;
  address_family: "ipv4" | "ipv6";
  hostnames: string[];
  mac_address: string | null;
  mac_vendor: string | null;
}

export interface NetworkService {
  observation_id: string;
  asset_id: string;
  protocol: "tcp" | "udp" | "sctp" | "ip";
  port: number;
  state: string;
  service_name: string | null;
  product: string | null;
  version: string | null;
  extra_info: string | null;
  identification_method: "table" | "probed" | null;
  identification_confidence: number | null;
  cpes: string[];
}

export interface NetworkLink {
  link_id: string;
  from_address: string;
  to_address: string;
  kind: "traceroute_hop";
}

export interface NetworkImportDetail {
  data_origin: "local_network_observation";
  manifest: NetworkImportSummary;
  assets: NetworkAsset[];
  services: NetworkService[];
  links: NetworkLink[];
  total_assets: number;
  truncated: boolean;
}

/** The discovery mode. Always answers, so the dashboard can label itself. */
export function getNetworkMode(signal?: AbortSignal): Promise<NetworkModeResponse> {
  return apiFetch<NetworkModeResponse>("/api/v1/network/mode", { method: "GET", signal });
}

/** The stored imports, newest first. `404 network_discovery_disabled` when the mode is off. */
export function listNetworkImports(signal?: AbortSignal): Promise<NetworkImportSummary[]> {
  return apiFetch<NetworkImportSummary[]>("/api/v1/network/imports", { method: "GET", signal });
}

/** One import by its SHA-256 identifier. */
export function getNetworkImport(
  importId: string,
  signal?: AbortSignal,
): Promise<NetworkImportDetail> {
  return apiFetch<NetworkImportDetail>(
    `/api/v1/network/imports/${encodeURIComponent(importId)}`,
    { method: "GET", signal },
  );
}
