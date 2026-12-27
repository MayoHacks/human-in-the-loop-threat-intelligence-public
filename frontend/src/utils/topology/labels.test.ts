import { expect, test } from "vitest";
import { clipLabel, clipToCells, staleLabel, withDeviceLabels } from "./labels";
import { makeDeviceLabel, fourHostDetail } from "./fixtures";
import { buildTopologyModel } from "./model";
import { buildDeviceRows, matchesFilters, NO_FILTERS, sortDevices } from "./assessment";

test("clips by code points and leaves exactly 24 whole points", () => {
  const prefix = "Example".padEnd(22, "x");
  expect(clipLabel(prefix + "🧪tail")).toBe(prefix + "🧪…");
  expect(clipLabel(prefix + "🧪x")).toBe(prefix + "🧪x");
});

test("clips to a display-width budget so wide characters cannot overflow", () => {
  expect(clipToCells("Hallway printer", 14)).toBe("Hallway print…");
  expect(clipToCells("Short name", 14)).toBe("Short name");
  expect(clipToCells("一二三四五六七八九十一二三四", 14)).toBe("一二三四五六…");
  expect(clipToCells("一二三四五六七", 14)).toBe("一二三四五六七");
  expect(clipToCells("ab🧪🧪🧪🧪🧪🧪🧪", 14)).toBe("ab🧪🧪🧪🧪🧪…");
});

test("labels enrich only matched asset nodes, including without an assessment", () => {
  const detail = fourHostDetail();
  const model = buildTopologyModel(detail);
  const asset = detail.assets[1]!;
  const label = makeDeviceLabel(asset.asset_id, { name: "A spare camera" });
  const named = withDeviceLabels(model, { labels: [label], unmatched_labels: 1 });
  const rows = buildDeviceRows(named, detail, null);
  const found = rows.filter((row) => matchesFilters(row, { ...NO_FILTERS, search: "SPARE CAMERA" }));
  expect(found).toHaveLength(1);
  expect(found[0]!.asset?.asset_id).toBe(asset.asset_id);
  expect(sortDevices(rows, "name")[0]!.asset?.asset_id).toBe(asset.asset_id);
  expect(named.nodes).toEqual(model.nodes.map((node) => ({
    ...node, userLabel: node.assetId === asset.asset_id ? label.name : null,
  })));
  expect(named.edges).toBe(model.edges);
});

test("accepts a stale view only for the requested asset with the expected structure", () => {
  const view = makeDeviceLabel("asset-1");
  expect(staleLabel({ current: view }, "asset-1")).toEqual(view);
  expect(staleLabel({ current: view }, "asset-2")).toBeNull();
  expect(staleLabel({ current: { ...view, history: [null] } }, "asset-1")).toBeNull();
  expect(staleLabel({ current: { ...view, sequence: -1 } }, "asset-1")).toBeNull();
});
