import type {
  NetworkAsset,
  NetworkImportDetail,
  NetworkLink,
  NetworkService,
} from "../../api/network";
import type {
  NetworkAssessment,
  NetworkAssetAssessment,
  NetworkAssetStatus,
  NetworkFinding,
  NetworkFindingCategory,
} from "../../api/networkAssessment";
import type { TopologyModel, TopologyNode } from "./model";

/** Worst first: the order a person should read the devices in. */
export const STATUS_ORDER: readonly NetworkAssetStatus[] = [
  "bad",
  "suspicious",
  "unknown",
  "normal",
  "good",
];

export const STATUS_LABELS: Readonly<Record<NetworkAssetStatus, string>> = {
  bad: "Bad",
  suspicious: "Suspicious",
  unknown: "Unknown",
  normal: "Normal",
  good: "Good",
};

export const STATUS_MEANINGS: Readonly<Record<NetworkAssetStatus, string>> = {
  bad: "a possible match to a known-exploited vulnerability, with the version checked",
  suspicious: "differs from the accepted baseline (new host, port, service, or version)",
  unknown: "could not be assessed (the reason is in the device notes)",
  normal: "matches the accepted baseline; its software could not be identified well enough to check",
  good: "matches the baseline and no known issue was found as of the snapshot dates",
};

export const TYPE_LABELS: Readonly<Record<string, string>> = {
  router_gateway: "Router or gateway",
  network_device: "Network device",
  server: "Server",
  workstation: "Workstation",
  printer: "Printer",
  camera: "Camera",
  other_iot: "Other IoT or embedded",
  unknown: "Unknown",
};

export const CATEGORY_LABELS: Readonly<Record<NetworkFindingCategory, string>> = {
  legacy_service: "Exposed legacy service",
  baseline_deviation: "Deviation from baseline",
  kev_version_match: "Possible known-exploited match (version checked)",
  kev_name_match: "Possible known-exploited match (version not checked)",
  epss_high: "High exploit-probability score",
  unidentified_software: "Software not identified",
};

/**
 * Plain words for one evidence line of a baseline deviation (`new-host`, `new-port:tcp/49152`,
 * `version-changed:tcp/80`), or null for any other line. The raw line is always shown beside it.
 */
export function describeDeviation(item: string): string | null {
  if (item === "new-host") return "Not in the baseline: the baseline scan did not find this device";
  const match = /^(new-port|version-changed):([a-z]+\/\d+)$/.exec(item);
  if (match === null) return null;
  return match[1] === "new-port"
    ? `New open port ${match[2]}, not open in the baseline`
    : `Product or version changed on ${match[2]} since the baseline`;
}

/** The plain-words lines for one finding; empty unless it is a baseline deviation. */
export function describeFinding(finding: NetworkFinding): string[] {
  if (finding.category !== "baseline_deviation") return [];
  return finding.evidence.flatMap((item) => describeDeviation(item) ?? []);
}

const MAKER_HINT_PRODUCTS = new Map([
  ["maker-hint:camera", "cameras"],
  ["maker-hint:printer", "printers"],
  ["maker-hint:router_gateway", "internet gateways and set-top boxes"],
  ["maker-hint:network_device", "network equipment"],
]);

export function describeMakerHint(item: string): string | null {
  const products = MAKER_HINT_PRODUCTS.get(item);
  return products === undefined
    ? null
    : `A weak clue only: the maker Nmap reported usually makes ${products}.`;
}

export function clipMaker(maker: string): string {
  const points = Array.from(maker);
  return points.length > 60 ? `${points.slice(0, 59).join("")}…` : maker;
}

export function typeLabel(type: string): string {
  return TYPE_LABELS[type] ?? "Unknown";
}

export function statusLabel(status: string): string {
  return STATUS_LABELS[status as NetworkAssetStatus] ?? STATUS_LABELS.unknown;
}

export function worstStatus(statuses: readonly string[]): NetworkAssetStatus {
  for (const status of STATUS_ORDER) {
    if (statuses.includes(status)) return status;
  }
  return "unknown";
}

/** The model's nodes carry their assessed type and status. Without an assessment every node is
 * `unknown`; a node seen only in a traceroute (no asset) stays `unknown` too. */
export function enrichModel(
  model: TopologyModel,
  assessment: NetworkAssessment | null,
): TopologyModel {
  if (assessment === null) return model;
  const byAsset = new Map(assessment.assessments.map((item) => [item.asset_id, item]));
  const nodes = model.nodes.map((node): TopologyNode => {
    const found = node.assetId === null ? undefined : byAsset.get(node.assetId);
    if (found === undefined) return node;
    return {
      ...node,
      type: found.device_type?.device_type ?? "unknown",
      status: found.display_status,
    };
  });
  return { ...model, nodes };
}

/** Everything the table, the map, and the panel know about one device. */
export interface DeviceRow {
  node: TopologyNode;
  asset: NetworkAsset | null;
  assessment: NetworkAssetAssessment | null;
  services: NetworkService[];
  links: NetworkLink[];
}

export function buildDeviceRows(
  model: TopologyModel,
  detail: NetworkImportDetail,
  assessment: NetworkAssessment | null,
): DeviceRow[] {
  const assets = new Map(detail.assets.map((asset) => [asset.asset_id, asset]));
  const assessed = new Map((assessment?.assessments ?? []).map((item) => [item.asset_id, item]));
  const servicesByAsset = new Map<string, NetworkService[]>();
  for (const service of detail.services) {
    const list = servicesByAsset.get(service.asset_id) ?? [];
    list.push(service);
    servicesByAsset.set(service.asset_id, list);
  }
  return model.nodes.map((node) => ({
    node,
    asset: node.assetId === null ? null : (assets.get(node.assetId) ?? null),
    assessment: node.assetId === null ? null : (assessed.get(node.assetId) ?? null),
    services: node.assetId === null ? [] : (servicesByAsset.get(node.assetId) ?? []),
    links: detail.links.filter(
      (link) => link.from_address === node.address || link.to_address === node.address,
    ),
  }));
}

export type DeviceSort = "status" | "name" | "type" | "address" | "issues";

export interface DeviceFilters {
  search: string;
  type: string;
  status: string;
  category: string;
}

export const NO_FILTERS: DeviceFilters = { search: "", type: "all", status: "all", category: "all" };

export function deviceName(row: DeviceRow): string {
  return row.node.hostnames[0] ?? row.node.address;
}

function haystack(row: DeviceRow): string {
  const parts = [
    row.node.address,
    ...row.node.hostnames,
    row.node.userLabel ?? "",
    row.asset?.mac_vendor ?? "",
    typeLabel(row.node.type),
    statusLabel(row.node.status),
    ...(row.assessment?.findings.map((f) => CATEGORY_LABELS[f.category]) ?? []),
    ...row.services.flatMap((s) => [s.service_name ?? "", s.product ?? "", String(s.port)]),
  ];
  return parts.join(" ").toLowerCase();
}

export function matchesFilters(row: DeviceRow, filters: DeviceFilters): boolean {
  if (filters.type !== "all" && row.node.type !== filters.type) return false;
  if (filters.status !== "all" && row.node.status !== filters.status) return false;
  if (
    filters.category !== "all" &&
    !(row.assessment?.findings.some((f) => f.category === filters.category) ?? false)
  ) {
    return false;
  }
  const query = filters.search.trim().toLowerCase();
  return query === "" || haystack(row).includes(query);
}

function statusRank(status: string): number {
  const index = STATUS_ORDER.indexOf(status as NetworkAssetStatus);
  return index === -1 ? STATUS_ORDER.length : index;
}

function compareText(left: string, right: string): number {
  return left < right ? -1 : left > right ? 1 : 0;
}

/** A stable sort that never changes the input; ties fall back to the model's own address order. */
export function sortDevices(rows: readonly DeviceRow[], sort: DeviceSort): DeviceRow[] {
  const position = new Map(rows.map((row, index) => [row.node.id, index]));
  const tiebreak = (a: DeviceRow, b: DeviceRow) =>
    position.get(a.node.id)! - position.get(b.node.id)!;
  const issues = (row: DeviceRow) => new Set(row.assessment?.findings.map((f) => f.category)).size;
  return [...rows].sort((a, b) => {
    switch (sort) {
      case "status":
        return statusRank(a.node.status) - statusRank(b.node.status) || tiebreak(a, b);
      case "name":
        return (
          Number(b.node.userLabel != null) - Number(a.node.userLabel != null) ||
          compareText((a.node.userLabel ?? deviceName(a)).toLowerCase(), (b.node.userLabel ?? deviceName(b)).toLowerCase()) ||
          compareText(deviceName(a).toLowerCase(), deviceName(b).toLowerCase()) || tiebreak(a, b)
        );
      case "type":
        return compareText(typeLabel(a.node.type), typeLabel(b.node.type)) || tiebreak(a, b);
      case "issues":
        return issues(b) - issues(a) || tiebreak(a, b);
      default:
        return tiebreak(a, b);
    }
  });
}

export function countByStatus(rows: readonly DeviceRow[]): Record<NetworkAssetStatus, number> {
  const counts: Record<NetworkAssetStatus, number> = {
    bad: 0,
    suspicious: 0,
    unknown: 0,
    normal: 0,
    good: 0,
  };
  for (const row of rows) counts[worstStatus([row.node.status])] += 1;
  return counts;
}
