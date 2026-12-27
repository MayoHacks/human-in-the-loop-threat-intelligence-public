import { describe, expect, test } from "vitest";

import type { NetworkAsset, NetworkLink } from "../../api/network";
import { fourHostDetail, makeAsset, makeLink, makeNetworkDetail } from "./fixtures";
import { layoutLayered, NODE_BOX_SIZE, NODE_LABEL_HEIGHT, PADDING, ROW_WIDTH } from "./layout";
import { buildTopologyModel } from "./model";
import type { LayeredLayout } from "./layout";

function generatedDetail(hostCount: number, subnetCount = 1) {
  const assets: NetworkAsset[] = [];
  const links: NetworkLink[] = [];
  const firstAssetBySubnet = new Map<number, string>();
  const secondAssetBySubnet = new Map<number, string>();

  for (let index = 0; index < hostCount; index += 1) {
    const subnet = index % subnetCount;
    const host = Math.floor(index / subnetCount) + 10;
    const address = `10.99.${subnet}.${host}`;
    assets.push(makeAsset(address));
    if (!firstAssetBySubnet.has(subnet)) firstAssetBySubnet.set(subnet, address);
    else if (!secondAssetBySubnet.has(subnet)) secondAssetBySubnet.set(subnet, address);
  }

  const root = "10.99.0.1";
  for (let subnet = 0; subnet < subnetCount; subnet += 1) {
    const first = firstAssetBySubnet.get(subnet);
    if (first) links.push(makeLink(root, first, `gateway-${subnet}`));
    const second = secondAssetBySubnet.get(subnet);
    if (first && second) links.push(makeLink(first, second, `local-${subnet}`));
  }

  return makeNetworkDetail({ assets, links, total_assets: hostCount });
}

function overlaps(layout: LayeredLayout): boolean {
  return layout.nodes.some((left, index) =>
    layout.nodes.slice(index + 1).some((right) => {
      const horizontal = Math.abs(left.x - right.x) < NODE_BOX_SIZE;
      const leftTop = left.y - NODE_BOX_SIZE / 2;
      const leftBottom = left.y + NODE_BOX_SIZE / 2 + NODE_LABEL_HEIGHT;
      const rightTop = right.y - NODE_BOX_SIZE / 2;
      const rightBottom = right.y + NODE_BOX_SIZE / 2 + NODE_LABEL_HEIGHT;
      return horizontal && leftTop < rightBottom && rightTop < leftBottom;
    }),
  );
}

function pathEndpoints(path: string): [{ x: number; y: number }, { x: number; y: number }] {
  const values = path.match(/-?\d+(?:\.\d+)?/g)?.map(Number) ?? [];
  return [
    { x: values[0]!, y: values[1]! },
    { x: values[values.length - 2]!, y: values[values.length - 1]! },
  ];
}

function isOnNodeEdge(point: { x: number; y: number }, layout: LayeredLayout): boolean {
  const half = NODE_BOX_SIZE / 2;
  return layout.nodes.some((node) => {
    const onVerticalEdge = Math.abs(Math.abs(point.x - node.x) - half) < 0.001;
    const onHorizontalEdge = Math.abs(Math.abs(point.y - node.y) - half) < 0.001;
    return (
      (onVerticalEdge && point.y >= node.y - half && point.y <= node.y + half) ||
      (onHorizontalEdge && point.x >= node.x - half && point.x <= node.x + half)
    );
  });
}

function isOnGroupTop(point: { x: number; y: number }, layout: LayeredLayout): boolean {
  return layout.boxes.some(
    (box) => point.y === box.y && point.x >= box.x && point.x <= box.x + box.w,
  );
}

function assertContained(layout: LayeredLayout) {
  for (const box of layout.boxes) {
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.y).toBeGreaterThanOrEqual(0);
    expect(box.x + box.w).toBeLessThanOrEqual(layout.width);
    expect(box.y + box.h).toBeLessThanOrEqual(layout.height);
  }
  for (const node of layout.nodes) {
    expect(node.x - NODE_BOX_SIZE / 2).toBeGreaterThanOrEqual(0);
    expect(node.y - NODE_BOX_SIZE / 2).toBeGreaterThanOrEqual(0);
    expect(node.x + NODE_BOX_SIZE / 2).toBeLessThanOrEqual(layout.width);
    expect(node.y + NODE_BOX_SIZE / 2 + NODE_LABEL_HEIGHT).toBeLessThanOrEqual(layout.height);
  }
}

describe("layoutLayered", () => {
  test("keeps 16-node and expanded 60-host shapes free of node and label overlap", () => {
    const sixteenModel = buildTopologyModel(generatedDetail(15));
    const sixteen = layoutLayered(sixteenModel, {
      expandedGroups: new Set(sixteenModel.groups.map((group) => group.key)),
    });
    const sixtyModel = buildTopologyModel(generatedDetail(60, 4));
    const sixty = layoutLayered(sixtyModel, {
      expandedGroups: new Set(sixtyModel.groups.map((group) => group.key)),
    });

    expect(sixteen.nodes).toHaveLength(16);
    expect(overlaps(sixteen)).toBe(false);
    expect(sixty.nodes).toHaveLength(61);
    expect(overlaps(sixty)).toBe(false);
    assertContained(sixteen);
    assertContained(sixty);
  });

  test("naming a device never changes the map's size or any position", () => {
    const model = buildTopologyModel(generatedDetail(16, 2));
    const named = {
      ...model,
      nodes: model.nodes.map((node, index) => (index === 3 ? { ...node, userLabel: "A name that is long, but only the label is long" } : node)),
    };
    expect(layoutLayered(named)).toEqual(layoutLayered(model));
  });

  test("collapses groups above the threshold and expands them when selected", () => {
    const model = buildTopologyModel(generatedDetail(15));
    const group = model.groups[0]!;
    const memberIds = group.memberIds.filter((id) => id !== model.rootId);
    const collapsed = layoutLayered(model);
    const aggregate = collapsed.nodes.find((node) => node.id === `group:${group.key}`);

    expect(aggregate).toMatchObject({ count: 15, status: "unknown" });
    expect(collapsed.nodes.some((node) => memberIds.includes(node.id))).toBe(false);

    const expanded = layoutLayered(model, { expandedGroups: new Set([group.key]) });
    expect(expanded.nodes.some((node) => node.id === `group:${group.key}`)).toBe(false);
    expect(expanded.nodes.filter((node) => memberIds.includes(node.id))).toHaveLength(15);
  });

  test("draws a root that is also each group's head once and ends headless paths at group tops", () => {
    const model = buildTopologyModel(fourHostDetail());
    const layout = layoutLayered(model);
    const root = model.rootId!;
    const rootEntries = layout.nodes.filter((node) => node.id === root);

    expect(rootEntries).toHaveLength(1);
    expect(new Set(layout.nodes.map((node) => node.id)).size).toBe(layout.nodes.length);
    for (const group of model.groups) {
      expect(group.headId).toBe(root);
      const groupBox = layout.boxes.find((box) => box.key === group.key)!;
      const path = layout.paths.find((item) => item.from === root && item.to === group.key)!;
      const [, endpoint] = pathEndpoints(path.d);
      expect(endpoint).toEqual({ x: groupBox.x + groupBox.w / 2, y: groupBox.y });
    }
  });

  test("wraps groups before exceeding the configured row width", () => {
    const model = buildTopologyModel(generatedDetail(15, 5));
    const layout = layoutLayered(model);
    const rows = new Set(layout.boxes.map((box) => box.y));

    expect(layout.boxes).toHaveLength(5);
    expect(rows.size).toBeGreaterThan(1);
    expect(Math.max(...layout.boxes.map((box) => box.x + box.w)) - PADDING).toBeLessThanOrEqual(
      ROW_WIDTH,
    );
  });

  test("keeps every path endpoint on a node edge or a group top", () => {
    const model = buildTopologyModel(generatedDetail(16, 3));
    const layout = layoutLayered(model, {
      expandedGroups: new Set(model.groups.map((group) => group.key)),
    });

    for (const path of layout.paths) {
      const endpoints = pathEndpoints(path.d);
      for (const endpoint of endpoints) {
        expect(isOnNodeEdge(endpoint, layout) || isOnGroupTop(endpoint, layout)).toBe(true);
      }
    }
  });

  test("produces deterministic geometry and dimensions containing all content", () => {
    const model = buildTopologyModel(fourHostDetail());
    const first = layoutLayered(model);
    const second = layoutLayered(model);

    expect(second).toEqual(first);
    assertContained(first);
  });

  test("retains recorded and inferred connection kinds on paths", () => {
    const model = buildTopologyModel(fourHostDetail());
    const layout = layoutLayered(model);

    expect(layout.paths.find((path) => path.id === "link-a")?.kind).toBe("recorded");
    expect(layout.paths.find((path) => path.id === "inferred:192.0.2.30->192.0.2.1")?.kind).toBe(
      "inferred",
    );
  });

  test("supports an import with no assets, links, or groups", () => {
    const layout = layoutLayered(buildTopologyModel(makeNetworkDetail()));
    expect(layout).toEqual({
      width: 100,
      height: 56,
      nodes: [],
      boxes: [],
      paths: [],
    });
  });

  test("a layout tie that is not a model edge is a group tie, never a recorded or inferred link", () => {
    const model = buildTopologyModel(fourHostDetail());
    const layout = layoutLayered(model);
    const edgeIds = new Set(model.edges.map((edge) => edge.id));
    for (const path of layout.paths) {
      if (path.kind === "group") {
        expect(edgeIds.has(path.id)).toBe(false);
      } else {
        expect(edgeIds.has(path.id)).toBe(true);
        expect(model.edges.find((edge) => edge.id === path.id)?.kind).toBe(path.kind);
      }
    }
  });
});
