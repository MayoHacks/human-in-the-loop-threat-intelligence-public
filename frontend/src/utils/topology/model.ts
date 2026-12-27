import type { NetworkImportDetail } from "../../api/network";

export type AddressFamily = "ipv4" | "ipv6";
export type TopologyEdgeKind = "recorded" | "inferred";
export type TopologyNodeType = string;
export type TopologyNodeStatus = string;

export interface TopologyNode {
  id: string;
  address: string;
  family: AddressFamily;
  assetId: string | null;
  hostnames: string[];
  userLabel?: string | null;
  observedOnly: boolean;
  subnet: string;
  type: TopologyNodeType;
  status: TopologyNodeStatus;
  serviceCount: number;
}

export interface TopologyEdge {
  id: string;
  from: string;
  to: string;
  kind: TopologyEdgeKind;
}

export interface TopologyGroup {
  key: string;
  label: string;
  headId: string | null;
  memberIds: string[];
}

export interface TopologyModel {
  nodes: TopologyNode[];
  edges: TopologyEdge[];
  groups: TopologyGroup[];
  rootId: string | null;
  totalAssets: number;
  truncated: boolean;
}

interface ParsedAddress {
  family: AddressFamily;
  subnet: string;
  ipv4Octets?: number[];
}

interface MutableNode {
  address: string;
  parsed: ParsedAddress;
  assetIds: Set<string>;
  hostnames: Set<string>;
  serviceCount: number;
}

function parseIpv4(address: string): number[] | null {
  const parts = address.split(".");
  if (parts.length !== 4) return null;

  const octets: number[] = [];
  for (const part of parts) {
    if (!/^(0|[1-9][0-9]{0,2})$/.test(part)) return null;
    const value = Number(part);
    if (value > 255) return null;
    octets.push(value);
  }
  return octets;
}

function ipv4TailToHextets(value: string): string[] | null {
  const octets = parseIpv4(value);
  if (!octets) return null;
  return [
    ((octets[0]! << 8) | octets[1]!).toString(16),
    ((octets[2]! << 8) | octets[3]!).toString(16),
  ];
}

function expandIpv6Side(side: string): string[] | null {
  if (!side) return [];
  const parts = side.split(":");
  const expanded: string[] = [];

  for (let index = 0; index < parts.length; index += 1) {
    const part = parts[index]!;
    if (part.includes(".")) {
      if (index !== parts.length - 1) return null;
      const tail = ipv4TailToHextets(part);
      if (!tail) return null;
      expanded.push(...tail);
      continue;
    }
    if (!/^[0-9a-f]{1,4}$/i.test(part)) return null;
    expanded.push(Number.parseInt(part, 16).toString(16));
  }
  return expanded;
}

function parseIpv6(address: string): number[] | null {
  if (!address || address.includes("%")) return null;
  const lowered = address.toLowerCase();
  const compression = lowered.indexOf("::");
  if (compression !== lowered.lastIndexOf("::")) return null;

  let hextets: string[];
  if (compression === -1) {
    const full = expandIpv6Side(lowered);
    if (!full || full.length !== 8) return null;
    hextets = full;
  } else {
    const left = expandIpv6Side(lowered.slice(0, compression));
    const right = expandIpv6Side(lowered.slice(compression + 2));
    if (!left || !right || left.length + right.length >= 8) return null;
    hextets = [...left, ...Array<string>(8 - left.length - right.length).fill("0"), ...right];
  }
  return hextets.map((part) => Number.parseInt(part, 16));
}

function formatIpv6(hextets: readonly number[]): string {
  const parts = hextets.map((part) => part.toString(16));
  let bestStart = -1;
  let bestLength = 1;

  for (let index = 0; index < parts.length; ) {
    if (parts[index] !== "0") {
      index += 1;
      continue;
    }
    let end = index;
    while (end < parts.length && parts[end] === "0") end += 1;
    if (end - index > bestLength) {
      bestStart = index;
      bestLength = end - index;
    }
    index = end;
  }

  if (bestStart === -1) return parts.join(":");
  const left = parts.slice(0, bestStart).join(":");
  const right = parts.slice(bestStart + bestLength).join(":");
  return `${left}::${right}`;
}

/** The importers accept a scoped IPv6 address (``fe80::1%eth0``) and store it with its zone. The zone names
 * an interface on the scanning machine, not a network, so grouping uses the address without it while the
 * node keeps the full stored string as its identity. */
function withoutZone(address: string): string {
  const index = address.indexOf("%");
  return index === -1 ? address : address.slice(0, index);
}

function parseAddress(address: string): ParsedAddress | null {
  const ipv4 = parseIpv4(address);
  if (ipv4) {
    return {
      family: "ipv4",
      subnet: `${ipv4[0]!}.${ipv4[1]!}.${ipv4[2]!}.0/24`,
      ipv4Octets: ipv4,
    };
  }

  const ipv6 = parseIpv6(withoutZone(address));
  if (!ipv6) return null;
  const network = [...ipv6.slice(0, 4), 0, 0, 0, 0];
  return { family: "ipv6", subnet: `${formatIpv6(network)}/64` };
}

function compareText(left: string, right: string): number {
  return left < right ? -1 : left > right ? 1 : 0;
}

function compareAddresses(left: string, right: string): number {
  const parsedLeft = parseAddress(left);
  const parsedRight = parseAddress(right);
  if (!parsedLeft || !parsedRight) return compareText(left, right);
  if (parsedLeft.family !== parsedRight.family) {
    return parsedLeft.family === "ipv4" ? -1 : 1;
  }
  if (parsedLeft.family === "ipv4" && parsedRight.family === "ipv4") {
    for (let index = 0; index < 4; index += 1) {
      const difference = parsedLeft.ipv4Octets![index]! - parsedRight.ipv4Octets![index]!;
      if (difference !== 0) return difference;
    }
  }
  return compareText(left, right);
}

function edgePairKey(from: string, to: string): string {
  return JSON.stringify([from, to]);
}

export function buildTopologyModel(detail: NetworkImportDetail): TopologyModel {
  const mutableNodes = new Map<string, MutableNode>();
  const addressForAsset = new Map<string, string>();

  const ensureNode = (address: string): MutableNode | null => {
    const parsed = parseAddress(address);
    if (!parsed) return null;
    const existing = mutableNodes.get(address);
    if (existing) return existing;
    const created: MutableNode = {
      address,
      parsed,
      assetIds: new Set(),
      hostnames: new Set(),
      serviceCount: 0,
    };
    mutableNodes.set(address, created);
    return created;
  };

  for (const asset of detail.assets) {
    const node = ensureNode(asset.address);
    if (!node) continue;
    node.assetIds.add(asset.asset_id);
    for (const hostname of asset.hostnames) {
      if (hostname) node.hostnames.add(hostname);
    }
    addressForAsset.set(asset.asset_id, asset.address);
  }

  for (const service of detail.services) {
    const address = addressForAsset.get(service.asset_id);
    if (address) mutableNodes.get(address)!.serviceCount += 1;
  }

  const recordedByPair = new Map<string, TopologyEdge>();
  for (const link of detail.links) {
    ensureNode(link.from_address);
    ensureNode(link.to_address);
    if (!mutableNodes.has(link.from_address) || !mutableNodes.has(link.to_address)) continue;
    const key = edgePairKey(link.from_address, link.to_address);
    const candidate: TopologyEdge = {
      id: link.link_id,
      from: link.from_address,
      to: link.to_address,
      kind: "recorded",
    };
    const previous = recordedByPair.get(key);
    if (!previous || compareText(candidate.id, previous.id) < 0) recordedByPair.set(key, candidate);
  }

  const nodes: TopologyNode[] = [...mutableNodes.values()]
    .sort((left, right) => compareAddresses(left.address, right.address))
    .map((node) => ({
      id: node.address,
      address: node.address,
      family: node.parsed.family,
      assetId: [...node.assetIds].sort(compareText)[0] ?? null,
      hostnames: [...node.hostnames].sort(compareText),
      observedOnly: node.assetIds.size === 0,
      subnet: node.parsed.subnet,
      type: "unknown",
      status: "unknown",
      serviceCount: node.serviceCount,
    }));

  const recordedEdges = [...recordedByPair.values()].sort(
    (left, right) =>
      compareAddresses(left.from, right.from) ||
      compareAddresses(left.to, right.to) ||
      compareText(left.id, right.id),
  );
  const outgoing = new Map<string, number>();
  const touched = new Set<string>();
  for (const edge of recordedEdges) {
    outgoing.set(edge.from, (outgoing.get(edge.from) ?? 0) + 1);
    touched.add(edge.from);
    touched.add(edge.to);
  }

  const rootId = [...outgoing.entries()]
    .sort((left, right) => right[1] - left[1] || compareAddresses(left[0], right[0]))[0]?.[0] ?? null;

  const nodesBySubnet = new Map<string, TopologyNode[]>();
  for (const node of nodes) {
    const members = nodesBySubnet.get(node.subnet) ?? [];
    members.push(node);
    nodesBySubnet.set(node.subnet, members);
  }

  const groups: TopologyGroup[] = [...nodesBySubnet.entries()]
    .sort(([left], [right]) => compareText(left, right))
    .map(([key, members]) => {
      const outgoingMembers = members
        .filter((node) => (outgoing.get(node.id) ?? 0) > 0)
        .sort((left, right) => compareAddresses(left.id, right.id));
      const headId = outgoingMembers[0]?.id ?? rootId;
      return {
        key,
        label: key,
        headId,
        memberIds: members.map((node) => node.id),
      };
    });

  const groupByAddress = new Map<string, TopologyGroup>();
  for (const group of groups) {
    for (const memberId of group.memberIds) groupByAddress.set(memberId, group);
  }

  const inferredEdges: TopologyEdge[] = [];
  for (const node of nodes) {
    if (node.id === rootId || touched.has(node.id)) continue;
    const headId = groupByAddress.get(node.id)?.headId;
    if (!headId || headId === node.id) continue;
    inferredEdges.push({
      id: `inferred:${node.id}->${headId}`,
      from: node.id,
      to: headId,
      kind: "inferred",
    });
  }

  const edges = [...recordedEdges, ...inferredEdges].sort(
    (left, right) =>
      compareAddresses(left.from, right.from) ||
      compareAddresses(left.to, right.to) ||
      compareText(left.kind, right.kind) ||
      compareText(left.id, right.id),
  );

  return {
    nodes,
    edges,
    groups,
    rootId,
    totalAssets: detail.total_assets,
    truncated: detail.truncated,
  };
}
