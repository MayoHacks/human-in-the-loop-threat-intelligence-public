import { apiFetch } from "./client";

export const MAX_LABEL_CODE_POINTS = 80;

export type LabelAction = "set" | "lock" | "unlock" | "clear" | "link";
export type LabelEvent = LabelAction | "change" | "moved";

export interface NetworkLabelHistoryEntry {
  sequence: number;
  action: LabelEvent;
  name: string | null;
  at: string;
}

export interface NetworkDeviceLabel {
  asset_id: string;
  name: string | null;
  locked: boolean;
  sequence: number;
  set_at: string | null;
  locked_at: string | null;
  identified_by: "hardware_address" | "address";
  link_available: boolean;
  history: NetworkLabelHistoryEntry[];
}

export interface NetworkLabelSet {
  labels: NetworkDeviceLabel[];
  unmatched_labels: number;
}

type LabelCommand =
  | { action: "set"; name: string }
  | { action: "unlock"; confirm_unlock: true }
  | { action: "lock" | "clear" | "link" };

export type LabelActionRequest = LabelCommand & {
  import_id: string;
  asset_id: string;
  based_on: number;
};

export function getNetworkLabels(
  importId: string,
  signal?: AbortSignal,
): Promise<NetworkLabelSet> {
  return apiFetch(`/api/v1/network/imports/${encodeURIComponent(importId)}/labels`, {
    method: "GET",
    signal,
  });
}

export function applyNetworkLabel(request: LabelActionRequest): Promise<NetworkDeviceLabel> {
  return apiFetch("/api/v1/network/labels", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      import_id: request.import_id,
      asset_id: request.asset_id,
      action: request.action,
      name: request.action === "set" ? request.name : null,
      based_on: request.based_on,
      confirm_unlock: request.action === "unlock" && request.confirm_unlock === true,
    }),
  });
}
