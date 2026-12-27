import { describe, expect, test } from "vitest";

import {
  fourHostDetail,
  makeAsset,
  makeLink,
  makeNetworkDetail,
  makeService,
} from "./fixtures";
import layoutSource from "./layout.ts?raw";
import { buildTopologyModel } from "./model";
import modelSource from "./model.ts?raw";

describe("buildTopologyModel", () => {
  test("models the synthetic four-host fixture and its hop-only gateway", () => {
    const model = buildTopologyModel(fourHostDetail());

    expect(model.nodes.map((node) => node.address)).toEqual([
      "192.0.2.1",
      "192.0.2.10",
      "192.0.2.20",
      "192.0.2.30",
      "2001:db8:1::40",
    ]);
    expect(model.rootId).toBe("192.0.2.1");
    expect(model.nodes[0]!).toMatchObject({ assetId: null, observedOnly: true, serviceCount: 0 });
    expect(model.nodes[1]!).toMatchObject({ assetId: "asset:192.0.2.10", serviceCount: 2 });
    expect(model.groups.map((group) => group.key)).toEqual([
      "192.0.2.0/24",
      "2001:db8:1::/64",
    ]);
    expect(model.groups[0]!.headId).toBe(model.rootId);
    expect(model.nodes.find((node) => node.address === "2001:db8:1::40")?.family).toBe("ipv6");
    expect(model.edges.filter((edge) => edge.from === "192.0.2.30" && edge.kind === "inferred")).toEqual([
      {
        id: "inferred:192.0.2.30->192.0.2.1",
        from: "192.0.2.30",
        to: "192.0.2.1",
        kind: "inferred",
      },
    ]);
  });

  test("deduplicates recorded directed pairs and never infers an edge for a touched host", () => {
    const detail = fourHostDetail();
    detail.links.push(makeLink("192.0.2.1", "192.0.2.10", "link-z"));
    const model = buildTopologyModel(detail);

    expect(model.edges.filter((edge) => edge.from === "192.0.2.1" && edge.to === "192.0.2.10"))
      .toEqual([{ id: "link-a", from: "192.0.2.1", to: "192.0.2.10", kind: "recorded" }]);
    expect(model.edges.filter((edge) => edge.from === "192.0.2.10" && edge.kind === "inferred"))
      .toEqual([]);
  });

  test("creates a hop-only node for a link destination that is not an asset or source", () => {
    const detail = fourHostDetail();
    detail.links.push(makeLink("192.0.2.10", "203.0.113.77", "link-c"));
    const model = buildTopologyModel(detail);
    const destination = model.nodes.find((node) => node.id === "203.0.113.77");

    expect(destination).toMatchObject({ assetId: null, observedOnly: true, subnet: "203.0.113.0/24" });
    expect(model.edges).toContainEqual({
      id: "link-c",
      from: "192.0.2.10",
      to: "203.0.113.77",
      kind: "recorded",
    });
  });

  test("sorts deterministically by numeric IPv4 address and carries truncation metadata", () => {
    const assets = [makeAsset("192.0.2.200"), makeAsset("192.0.2.9"), makeAsset("192.0.2.10")];
    const detail = makeNetworkDetail({ assets, total_assets: 20, truncated: true });
    const first = buildTopologyModel(detail);
    const second = buildTopologyModel(detail);

    expect(first.nodes.map((node) => node.id)).toEqual([
      "192.0.2.9",
      "192.0.2.10",
      "192.0.2.200",
    ]);
    expect(second).toEqual(first);
    expect(first).toMatchObject({ totalAssets: 20, truncated: true });
  });

  test("is independent of asset, service, and link input order", () => {
    const detail = fourHostDetail();
    const reversed = {
      ...detail,
      assets: [...detail.assets].reverse(),
      services: [...detail.services].reverse(),
      links: [...detail.links].reverse(),
    };

    expect(buildTopologyModel(reversed)).toEqual(buildTopologyModel(detail));
  });

  test("returns an empty model for an empty import", () => {
    expect(buildTopologyModel(makeNetworkDetail())).toEqual({
      nodes: [],
      edges: [],
      groups: [],
      rootId: null,
      totalAssets: 0,
      truncated: false,
    });
  });

  test("contains no browser or network access in either pure module", () => {
    for (const source of [modelSource, layoutSource]) {
      expect(source).not.toMatch(/\b(fetch|window|document|localStorage)\b/);
    }
  });

  test("counts services by asset and groups IPv6 addresses by their /64", () => {
    const asset = makeAsset("2001:db8:2:3::10");
    const detail = makeNetworkDetail({
      assets: [asset],
      services: [makeService(asset.asset_id, "s1"), makeService(asset.asset_id, "s2")],
    });
    const model = buildTopologyModel(detail);

    expect(model.nodes[0]!).toMatchObject({ subnet: "2001:db8:2:3::/64", serviceCount: 2 });
    expect(model.groups[0]!.label).toBe("2001:db8:2:3::/64");
  });

  test("keeps a scoped IPv6 asset the importers accept, grouped by its address without the zone", () => {
    const scoped = makeAsset("fe80::1%eth0");
    const plain = makeAsset("fe80::2");
    const model = buildTopologyModel(makeNetworkDetail({ assets: [scoped, plain] }));

    expect(model.nodes.map((node) => node.id).sort()).toEqual(["fe80::1%eth0", "fe80::2"]);
    expect(model.groups).toHaveLength(1);
    expect(model.groups[0]!.label).toBe("fe80::/64");
    const node = model.nodes.find((item) => item.id === "fe80::1%eth0")!;
    expect(node).toMatchObject({ address: "fe80::1%eth0", family: "ipv6", assetId: scoped.asset_id });
  });

  test("a link to a scoped IPv6 address creates its node and edge instead of vanishing", () => {
    const scoped = makeAsset("fe80::1%eth0");
    const model = buildTopologyModel(
      makeNetworkDetail({
        assets: [scoped],
        links: [makeLink("fe80::ff", "fe80::1%eth0", "l1")],
      }),
    );

    expect(model.nodes.map((node) => node.id).sort()).toEqual(["fe80::1%eth0", "fe80::ff"]);
    expect(model.edges.map((edge) => [edge.from, edge.to, edge.kind])).toEqual([
      ["fe80::ff", "fe80::1%eth0", "recorded"],
    ]);
  });

  test("never drops an asset silently: every asset address in the detail becomes a node or is reported", () => {
    const detail = makeNetworkDetail({ assets: [makeAsset("192.0.2.5"), makeAsset("fe80::9%en0")] });
    const model = buildTopologyModel(detail);
    expect(model.nodes).toHaveLength(2);
    expect(model.totalAssets).toBe(detail.total_assets);
  });
});
