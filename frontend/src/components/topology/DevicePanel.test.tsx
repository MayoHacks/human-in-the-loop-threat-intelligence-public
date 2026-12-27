import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";

import type { NetworkAssetAssessment } from "../../api/networkAssessment";
import { buildDeviceRows, enrichModel } from "../../utils/topology/assessment";
import { fourHostAssessment, fourHostDetail } from "../../utils/topology/fixtures";
import { buildTopologyModel } from "../../utils/topology/model";
import { DevicePanel } from "./DevicePanel";

vi.mock("../../api/networkReports", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/networkReports")>()),
  listNetworkReports: vi.fn().mockResolvedValue([]),
  getNetworkReport: vi.fn(),
  createNetworkReport: vi.fn(),
}));

const IMPORT_ID = "a".repeat(64);
const MAC = "02:00:00:00:00:10";
const MAKER = "Example Devices";

function panelFor(
  macAddress: string | null,
  maker: string | null = null,
  deviceType?: NetworkAssetAssessment["device_type"],
) {
  const detail = fourHostDetail();
  const base = detail.assets[0]!;
  detail.assets[0] = { ...base, mac_address: macAddress, mac_vendor: maker };
  const assessment = fourHostAssessment(detail);
  if (deviceType !== undefined) assessment.assessments[0]!.device_type = deviceType;
  const model = enrichModel(buildTopologyModel(detail), assessment);
  const row = buildDeviceRows(model, detail, assessment).find(
    (item) => item.node.address === base.address,
  )!;
  return render(<DevicePanel importId={IMPORT_ID} row={row} hasAssessment onClose={() => {}} />);
}

function recordedValue(label: string) {
  return screen.getByText(label, { selector: "dt" }).nextElementSibling;
}

const UNKNOWN: NonNullable<NetworkAssetAssessment["device_type"]> = {
  device_type: "unknown",
  confidence: "low",
  evidence: ["no-signal"],
  rule: "device-type-v3",
};

describe("DevicePanel hardware address and maker", () => {
  beforeEach(() => vi.clearAllMocks());

  test("says plainly when the import recorded no hardware address, so it does not look like a bug", () => {
    panelFor(null);
    expect(recordedValue("MAC address")).toHaveTextContent("no hardware address recorded");
    expect(recordedValue("Maker (reported by Nmap)")).toHaveTextContent(
      "no hardware address recorded",
    );
  });

  test("shows a kept MAC only in the recorded details", () => {
    panelFor(MAC);
    expect(recordedValue("MAC address")).toHaveTextContent(MAC);
    expect(screen.getByText(MAC).closest("details")).not.toBeNull();
    expect(recordedValue("Maker (reported by Nmap)")).toHaveTextContent("none reported");
    expect(screen.queryByText("no hardware address recorded")).not.toBeInTheDocument();
  });

  test("shows the reported maker as a clue beside an unknown type and in recorded details", () => {
    panelFor(MAC, MAKER, UNKNOWN);

    const clue = screen.getByText("Unknown device, made by");
    expect(clue).toHaveTextContent(`Unknown device, made by ${MAKER} as reported by Nmap`);
    expect(clue.querySelector("bdi")).toHaveTextContent(MAKER);
    expect(recordedValue("Maker (reported by Nmap)")?.querySelector("bdi")).toHaveTextContent(MAKER);
  });

  test("uses the usual unknown label when there is no reported maker", () => {
    panelFor(MAC, null, UNKNOWN);

    expect(screen.getByText("Unknown", { selector: ".topo-type" })).toBeInTheDocument();
    expect(screen.queryByText("Unknown device, made by")).not.toBeInTheDocument();
  });

  test("keeps a known type and explains the category hint without identifying the maker", () => {
    panelFor(MAC, MAKER, {
      device_type: "camera",
      confidence: "low",
      evidence: ["maker-hint:camera"],
      rule: "device-type-v3",
    });

    expect(screen.getByText("Camera", { selector: ".topo-type" })).toBeInTheDocument();
    expect(screen.queryByText("Unknown device, made by")).not.toBeInTheDocument();
    const evidence = screen.getByText("maker-hint:camera").closest("li");
    expect(evidence).toHaveTextContent("A weak clue only: the maker Nmap reported usually makes cameras.");
    expect(evidence).not.toHaveTextContent(MAKER);
  });

  test("clips the clue by code point and keeps the full maker in recorded details", () => {
    const prefix = MAKER.padEnd(58, "x");
    const maker = `${prefix}🧪tail`;
    panelFor(MAC, maker, UNKNOWN);

    expect(screen.getByText("Unknown device, made by").querySelector("bdi")).toHaveTextContent(
      `${prefix}🧪…`,
    );
    expect(recordedValue("Maker (reported by Nmap)")).toHaveTextContent(maker);
  });
});
