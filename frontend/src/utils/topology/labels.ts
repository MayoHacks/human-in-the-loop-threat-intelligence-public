import type { LabelEvent, NetworkDeviceLabel, NetworkLabelSet } from "../../api/networkLabels";
import type { TopologyModel } from "./model";

export const LABEL_EVENT_WORDS: Record<LabelEvent, string> = {
  set: "Set name",
  change: "Changed name",
  lock: "Locked name",
  unlock: "Unlocked name",
  clear: "Cleared name",
  link: "Linked to hardware address",
  moved: "Moved from address",
};

export function clipLabel(name: string): string {
  const points = Array.from(name);
  return points.length > 24 ? `${points.slice(0, 23).join("")}…` : name;
}

// Terminal-style display width: wide East Asian characters and emoji take two
// cells, combining marks none. It bounds how wide a name can draw in the
// map's fixed slot; the slot also clips, so an odd font can never overlap.
function cellWidth(point: number): number {
  if (point >= 0x300 && point <= 0x36f) return 0;
  if (point === 0x200d || (point >= 0xfe00 && point <= 0xfe0f)) return 0;
  if (
    (point >= 0x1100 && point <= 0x115f) ||
    (point >= 0x2e80 && point <= 0xa4cf) ||
    (point >= 0xac00 && point <= 0xd7a3) ||
    (point >= 0xf900 && point <= 0xfaff) ||
    (point >= 0xfe30 && point <= 0xfe6f) ||
    (point >= 0xff00 && point <= 0xff60) ||
    (point >= 0xffe0 && point <= 0xffe6) ||
    (point >= 0x1f300 && point <= 0x1faff) ||
    (point >= 0x20000 && point <= 0x3fffd)
  ) return 2;
  return 1;
}

export function clipToCells(name: string, cells: number): string {
  const points = Array.from(name);
  const widths = points.map((point) => cellWidth(point.codePointAt(0)!));
  if (widths.reduce((sum, width) => sum + width, 0) <= cells) return name;
  let used = 0;
  let kept = 0;
  while (kept < points.length && used + widths[kept]! <= cells - 1) {
    used += widths[kept]!;
    kept += 1;
  }
  return `${points.slice(0, kept).join("")}…`;
}

export function labelDate(value: string): string {
  return new Date(value).toLocaleDateString();
}

export function withDeviceLabels(model: TopologyModel, labels: NetworkLabelSet | null): TopologyModel {
  if (labels === null) return model;
  const byAsset = new Map(labels.labels.map((label) => [label.asset_id, label.name]));
  return {
    ...model,
    nodes: model.nodes.map((node) => ({
      ...node,
      userLabel: byAsset.get(node.assetId ?? "") ?? null,
    })),
  };
}

/** A conflict snapshot comes from an error envelope, so validate it before using it as a view. */
export function staleLabel(details: unknown, assetId: string): NetworkDeviceLabel | null {
  if (typeof details !== "object" || details === null || !("current" in details)) return null;
  const view = details.current;
  if (typeof view !== "object" || view === null) return null;
  const item = view as Partial<NetworkDeviceLabel>;
  const optionalText = (value: unknown) => value === null || typeof value === "string";
  if (
    item.asset_id !== assetId || !optionalText(item.name) || typeof item.locked !== "boolean" ||
    typeof item.sequence !== "number" || !Number.isSafeInteger(item.sequence) || item.sequence < 0 ||
    !optionalText(item.set_at) || !optionalText(item.locked_at) ||
    (item.identified_by !== "address" && item.identified_by !== "hardware_address") ||
    typeof item.link_available !== "boolean" || !Array.isArray(item.history) ||
    !item.history.every((event) =>
      typeof event === "object" && event !== null &&
      Number.isSafeInteger(event.sequence) && Object.hasOwn(LABEL_EVENT_WORDS, event.action) &&
      optionalText(event.name) && typeof event.at === "string",
    )
  ) return null;
  return item as NetworkDeviceLabel;
}
