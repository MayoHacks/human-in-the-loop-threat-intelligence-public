import { describe, expect, test } from "vitest";

import {
  NO_FILTERS,
  buildDeviceRows,
  countByStatus,
  describeDeviation,
  describeMakerHint,
  enrichModel,
  matchesFilters,
  sortDevices,
  worstStatus,
} from "./assessment";
import { fourHostAssessment, fourHostDetail } from "./fixtures";
import { buildTopologyModel } from "./model";

function setup() {
  const detail = fourHostDetail();
  const assessment = fourHostAssessment(detail);
  const model = enrichModel(buildTopologyModel(detail), assessment);
  return { detail, assessment, model, rows: buildDeviceRows(model, detail, assessment) };
}

describe("assessment helpers", () => {
  test("enrichModel sets type and status from the assessment and leaves the rest unknown", () => {
    const { model } = setup();
    const byAddress = new Map(model.nodes.map((node) => [node.address, node]));
    expect(byAddress.get("192.0.2.10")).toMatchObject({ type: "server", status: "bad" });
    expect(byAddress.get("192.0.2.20")).toMatchObject({ type: "printer", status: "suspicious" });
    expect(byAddress.get("192.0.2.30")).toMatchObject({ type: "unknown", status: "normal" });
    expect(byAddress.get("192.0.2.1")).toMatchObject({ type: "unknown", status: "unknown" });
    expect(byAddress.get("2001:db8:1::40")).toMatchObject({ type: "unknown", status: "unknown" });
  });

  test("without an assessment nothing is enriched", () => {
    const model = buildTopologyModel(fourHostDetail());
    expect(enrichModel(model, null)).toBe(model);
  });

  test("rows carry services, the assessment, and the recorded links of each device", () => {
    const { rows } = setup();
    const first = rows.find((row) => row.node.address === "192.0.2.10")!;
    expect(first.services).toHaveLength(2);
    expect(first.assessment?.findings).toHaveLength(2);
    expect(first.links.map((link) => link.link_id)).toEqual(["link-a"]);
    const hop = rows.find((row) => row.node.address === "192.0.2.1")!;
    expect(hop.asset).toBeNull();
    expect(hop.assessment).toBeNull();
  });

  test("filters combine search, type, status, and category", () => {
    const { rows } = setup();
    const ids = (filters: Partial<typeof NO_FILTERS>) =>
      rows.filter((row) => matchesFilters(row, { ...NO_FILTERS, ...filters })).map((row) => row.node.address);
    expect(ids({})).toHaveLength(rows.length);
    expect(ids({ status: "bad" })).toEqual(["192.0.2.10"]);
    expect(ids({ type: "printer" })).toEqual(["192.0.2.20"]);
    expect(ids({ category: "legacy_service" })).toEqual(["192.0.2.10"]);
    expect(ids({ search: "BASELINE" })).toEqual(["192.0.2.20"]); // matches the category label, any case
    expect(ids({ search: "https", status: "bad" })).toEqual(["192.0.2.10"]);
    expect(ids({ search: "https", status: "good" })).toEqual([]);
  });

  test("search never matches a MAC address, which is shown only in a device's recorded details", () => {
    const detail = fourHostDetail();
    const base = detail.assets[0]!;
    detail.assets[0] = { ...base, mac_address: "02:00:00:00:00:10" };
    const assessment = fourHostAssessment(detail);
    const model = enrichModel(buildTopologyModel(detail), assessment);
    const rows = buildDeviceRows(model, detail, assessment);
    const withMac = rows.find((row) => row.node.address === base.address)!;

    expect(matchesFilters(withMac, { ...NO_FILTERS, search: "02:00:00:00:00:10" })).toBe(false);
    expect(matchesFilters(withMac, { ...NO_FILTERS, search: "02-00-00-00-00-10" })).toBe(false);
    expect(matchesFilters(withMac, { ...NO_FILTERS, search: withMac.node.address })).toBe(true);
  });

  test("search finds a maker case-insensitively, including beyond the display limit", () => {
    const { rows } = setup();
    const [first] = rows;
    first!.asset = {
      ...first!.asset!,
      mac_address: "02:00:00:00:00:10",
      mac_vendor: `${"Example Devices".padEnd(65, "x")} Laboratory`,
    };
    const search = (query: string) =>
      rows.filter((row) => matchesFilters(row, { ...NO_FILTERS, search: query }));

    expect(search("  EXAMPLE DEVICES  ")).toEqual([first]);
    expect(search("laboratory")).toEqual([first]);
    expect(search("Example Optics")).toEqual([]);
  });

  test("sorting is stable and never changes the input", () => {
    const { rows } = setup();
    const before = rows.map((row) => row.node.id);
    const byStatus = sortDevices(rows, "status").map((row) => row.node.status);
    expect(byStatus.slice(0, 2)).toEqual(["bad", "suspicious"]);
    expect(byStatus.at(-1)).toBe("normal");
    expect(sortDevices(rows, "issues")[0]!.node.address).toBe("192.0.2.10");
    expect(sortDevices(rows, "address").map((row) => row.node.id)).toEqual(before);
    expect(rows.map((row) => row.node.id)).toEqual(before);
  });

  test("counts use the worst-first statuses and unknown for anything unrecognized", () => {
    const { rows } = setup();
    expect(countByStatus(rows)).toEqual({ bad: 1, suspicious: 1, unknown: 2, normal: 1, good: 0 });
    expect(worstStatus(["good", "suspicious", "normal"])).toBe("suspicious");
    expect(worstStatus([])).toBe("unknown");
  });
});

describe("describeMakerHint", () => {
  test.each([
    ["maker-hint:camera", "cameras"],
    ["maker-hint:printer", "printers"],
    ["maker-hint:router_gateway", "internet gateways and set-top boxes"],
    ["maker-hint:network_device", "network equipment"],
  ])("explains %s as a weak clue", (item, products) => {
    expect(describeMakerHint(item)).toBe(
      `A weak clue only: the maker Nmap reported usually makes ${products}.`,
    );
  });

  test("leaves unfamiliar hints and other evidence alone", () => {
    expect(describeMakerHint("maker-hint:server")).toBeNull();
    expect(describeMakerHint("port:554")).toBeNull();
  });
});

describe("describeDeviation", () => {
  test("says in plain words what a baseline deviation line means", () => {
    expect(describeDeviation("new-host")).toMatch(/^Not in the baseline/);
    expect(describeDeviation("new-port:tcp/49152")).toBe(
      "New open port tcp/49152, not open in the baseline",
    );
    expect(describeDeviation("version-changed:udp/161")).toBe(
      "Product or version changed on udp/161 since the baseline",
    );
  });

  test("leaves any other line alone", () => {
    expect(describeDeviation("cve:CVE-0000-00001")).toBeNull();
    expect(describeDeviation("new-port:tcp/")).toBeNull();
    expect(describeDeviation("new-port:tcp/80 extra")).toBeNull();
  });
});
