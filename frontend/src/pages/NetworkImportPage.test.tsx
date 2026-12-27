import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { ApiError } from "../api/client";
import { getNetworkImport, getNetworkMode } from "../api/network";
import { getNetworkAssessment } from "../api/networkAssessment";
import { applyNetworkLabel, getNetworkLabels, type NetworkDeviceLabel } from "../api/networkLabels";
import { listNetworkReports } from "../api/networkReports";
import { DATA_NOTICE } from "../content/dataNotice";
import {
  fourHostAssessment,
  fourHostDetail,
  makeAsset,
  makeDeviceLabel,
  makeNetworkDetail,
} from "../utils/topology/fixtures";
import { NetworkImportPage } from "./NetworkImportPage";

vi.mock("../api/network", () => ({
  getNetworkMode: vi.fn(),
  getNetworkImport: vi.fn(),
}));
vi.mock("../api/networkAssessment", () => ({
  getNetworkAssessment: vi.fn(),
}));
vi.mock("../api/networkLabels", () => ({
  getNetworkLabels: vi.fn(),
  applyNetworkLabel: vi.fn(),
  MAX_LABEL_CODE_POINTS: 80,
}));
vi.mock("../api/networkReports", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/networkReports")>()),
  listNetworkReports: vi.fn(),
  createNetworkReport: vi.fn(),
  getNetworkReport: vi.fn(),
}));

const IMPORT_ID = "a".repeat(64);

function renderPage() {
  return render(
    <MemoryRouter initialEntries={[`/network/${IMPORT_ID}`]}>
      <Routes>
        <Route path="/network/:importId" element={<NetworkImportPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

function arrange(options: { assessed?: boolean } = {}) {
  const detail = fourHostDetail();
  vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });
  vi.mocked(getNetworkImport).mockResolvedValue(detail);
  if (options.assessed === false) {
    vi.mocked(getNetworkAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "assessment_not_found", message: "none" }),
    );
  } else {
    vi.mocked(getNetworkAssessment).mockResolvedValue(fourHostAssessment(detail));
  }
  return detail;
}

describe("NetworkImportPage", () => {
  beforeEach(() => {
    vi.mocked(getNetworkMode).mockReset();
    vi.mocked(getNetworkImport).mockReset();
    vi.mocked(getNetworkAssessment).mockReset();
    vi.mocked(getNetworkLabels).mockReset().mockResolvedValue({ labels: [], unmatched_labels: 0 });
    vi.mocked(applyNetworkLabel).mockReset();
    vi.mocked(listNetworkReports).mockReset().mockResolvedValue([]);
  });

  test("with the mode off it is the not-found page and asks for no data", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "off" });
    renderPage();
    expect(await screen.findByRole("heading", { name: /page not found/i })).toBeInTheDocument();
    expect(getNetworkImport).not.toHaveBeenCalled();
    expect(getNetworkAssessment).not.toHaveBeenCalled();
    expect(getNetworkLabels).not.toHaveBeenCalled();
  });

  test("shows counts, how old the assessment is, what was not checked, and the whole data notice", async () => {
    arrange();
    renderPage();
    expect(await screen.findByRole("heading", { name: /local network map/i })).toBeInTheDocument();
    const counts = await screen.findByRole("list", { name: /devices by status/i });
    expect(within(counts).getByText("Bad").previousElementSibling).toHaveTextContent("1");
    expect(screen.getByText(/KEV 2026-11-01, NVD 2026-11-02, EPSS not loaded/)).toBeInTheDocument();
    expect(screen.getByText(/not checked, because the input was missing: baseline, epss snapshot/i)).toBeInTheDocument();
    expect(screen.getByText(/not safe/i)).toBeInTheDocument();
    expect(screen.getByTestId("data-notice-text").textContent).toBe(DATA_NOTICE);
  });

  test("says that a device that was off or asleep does not appear, so the count can be low", async () => {
    arrange();
    renderPage();
    expect(await screen.findByText(/lists the devices that answered when the data was collected/i)).toBeInTheDocument();
    expect(screen.getByText(/can be lower than the number of devices you own/i)).toBeInTheDocument();
  });

  test("says so when the pre-built index could not be read, and not otherwise", async () => {
    const detail = arrange();
    const assessment = fourHostAssessment(detail);
    vi.mocked(getNetworkAssessment).mockResolvedValue({
      ...assessment,
      coverage: { ...assessment.coverage, index_prebuilt: 0, index_unreadable: 1 },
    });
    const first = renderPage();
    expect(await screen.findByText(/could not be read on this computer/i)).toBeInTheDocument();
    expect(screen.getByText(/the result is the same/i)).toBeInTheDocument();
    first.unmount();

    vi.mocked(getNetworkAssessment).mockResolvedValue({
      ...assessment,
      coverage: { ...assessment.coverage, index_prebuilt: 1 },
    });
    renderPage();
    await screen.findByRole("heading", { name: /local network map/i });
    await screen.findByRole("list", { name: /devices by status/i });
    expect(screen.queryByText(/could not be read on this computer/i)).not.toBeInTheDocument();
  });

  test("the table lists each device with its inferred type, status, and categories, and no control acts on a device", async () => {
    arrange();
    renderPage();
    const table = await screen.findByRole("table", { name: /devices in this import/i });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(1 + 5); // header, three assessed devices, an unassessed one, and a hop
    expect(within(rows[1]!).getByText("Bad")).toBeInTheDocument();
    expect(within(rows[1]!).getByText(/possible known-exploited match \(version checked\)/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /scan|block|isolate|remediate|create report/i })).toBeNull();
  });

  test("a baseline deviation is described in plain words in the table and in the panel", async () => {
    arrange();
    const user = userEvent.setup();
    renderPage();
    const table = await screen.findByRole("table", { name: /devices in this import/i });
    const plain = /new open port tcp\/9100, not open in the baseline/i;
    const cell = within(table).getByText(plain);
    await user.click(
      within(cell.closest("tr") as HTMLElement).getByRole("button", { name: /open details for/i }),
    );
    const panel = await screen.findByRole("complementary");
    expect(within(panel).getByText(plain)).toBeInTheDocument();
    expect(within(panel).getByText("new-port:tcp/9100")).toBeInTheDocument(); // the raw line stays
  });

  test("selecting a device opens its panel with the rule, confidence, and evidence; Escape closes it and returns focus", async () => {
    arrange();
    const user = userEvent.setup();
    renderPage();
    const open = await screen.findByRole("button", { name: /open details for host-asset-192\.0\.2\.10\.example/i });
    await user.click(open);
    const panel = await screen.findByRole("complementary");
    expect(within(panel).getByRole("heading", { name: /host-asset-192\.0\.2\.10\.example/ })).toHaveFocus();
    expect(within(panel).getByText("kev-version-match-v1")).toBeInTheDocument();
    expect(within(panel).getByText("cve:CVE-0000-00001")).toBeInTheDocument();
    expect(within(panel).getByText(/machine assessment, not reviewed by a person/i)).toBeInTheDocument();
    expect(within(panel).getAllByText(/inferred/i).length).toBeGreaterThan(0);
    await user.click(within(panel).getByText(/everything the import recorded/i));
    expect(within(panel).getAllByText("https").length).toBeGreaterThan(0);

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(open).toHaveFocus();
  });

  test("a device with no signal says in words why its type is unknown", async () => {
    const detail = arrange();
    // A device the scan saw but that recorded no ports and no host name.
    const bare = detail.assets[0]!;
    bare.hostnames = [];
    detail.services = detail.services.filter((service) => service.asset_id !== bare.asset_id);
    const assessment = fourHostAssessment(detail);
    assessment.assessments[0]!.device_type = {
      device_type: "unknown",
      confidence: "low",
      evidence: ["no-signal"],
      rule: "device-type-v2",
    };
    vi.mocked(getNetworkAssessment).mockResolvedValue(assessment);
    const user = userEvent.setup();
    renderPage();
    await user.click(
      await screen.findByRole("button", { name: /open details for 192\.0\.2\.10$/i }),
    );
    const panel = await screen.findByRole("complementary");
    expect(within(panel).getByTestId("no-signal-reason")).toHaveTextContent(/nothing to infer a type from/i);
    expect(within(panel).queryByText("no-signal")).toBeNull();
  });

  test("a device that has recorded ports the rules did not match is not described as having none", async () => {
    const detail = arrange();
    const assessment = fourHostAssessment(detail);
    assessment.assessments[0]!.device_type = {
      device_type: "unknown",
      confidence: "low",
      evidence: ["no-signal"],
      rule: "device-type-v2",
    };
    detail.services.push({
      observation_id: "svc-ftp",
      asset_id: detail.assets[0]!.asset_id,
      protocol: "tcp",
      port: 21,
      state: "open",
      service_name: "ftp",
      product: "vsftpd",
      version: null,
      extra_info: null,
      identification_method: "probed",
      identification_confidence: 10,
      cpes: [],
    });
    vi.mocked(getNetworkAssessment).mockResolvedValue(assessment);
    const user = userEvent.setup();
    renderPage();
    await user.click(
      await screen.findByRole("button", { name: /open details for host-asset-192\.0\.2\.10\.example/i }),
    );
    const reason = within(await screen.findByRole("complementary")).getByTestId("no-signal-reason");
    expect(reason).toHaveTextContent(/did not match any of the rules/i);
    expect(reason).not.toHaveTextContent(/no open ports/i);
  });

  test("the panel of an assessed device offers a local report, and Escape in its form leaves the panel open", async () => {
    arrange();
    const user = userEvent.setup();
    renderPage();
    await user.click(
      await screen.findByRole("button", { name: /open details for host-asset-192\.0\.2\.10\.example/i }),
    );
    const panel = await screen.findByRole("complementary");
    expect(within(panel).getByRole("heading", { name: /reports on this device/i })).toBeInTheDocument();
    await user.click(within(panel).getByRole("button", { name: "Create report" }));
    expect(within(panel).getByRole("group", { name: /issue categories to record/i })).toBeInTheDocument();

    await user.keyboard("{Escape}");

    expect(within(panel).queryByRole("group", { name: /issue categories to record/i })).toBeNull();
    expect(screen.getByRole("complementary")).toBeInTheDocument(); // the panel itself stays
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("complementary")).toBeNull(); // a second Escape closes the panel
  });

  test("a device the saved assessment does not list cannot be reported on", async () => {
    arrange();
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: /open details for host-asset-2001-db8-1--40/i }));
    const panel = await screen.findByRole("complementary");
    expect(within(panel).getByText(/no report can be made for it/i)).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Create report" })).toBeNull();
  });

  test("with no saved assessment the panel offers no reports and asks the server for none", async () => {
    arrange({ assessed: false });
    const user = userEvent.setup();
    renderPage();
    await user.click(
      await screen.findByRole("button", { name: /open details for host-asset-192\.0\.2\.10\.example/i }),
    );
    const panel = await screen.findByRole("complementary");
    expect(within(panel).queryByRole("heading", { name: /reports on this device/i })).toBeNull();
    expect(listNetworkReports).not.toHaveBeenCalled();
  });

  test("search and filters narrow the table and say how many remain, and Reset restores them", async () => {
    arrange();
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("table");
    await user.selectOptions(screen.getByLabelText("Status"), "suspicious");
    expect(screen.getByText("1 of 5 devices")).toBeInTheDocument();
    expect(screen.getAllByRole("row")).toHaveLength(2);
    await user.clear(screen.getByRole("searchbox", { name: /search/i }));
    await user.type(screen.getByRole("searchbox", { name: /search/i }), "nothing-matches");
    expect(screen.getByText(/no device matches/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reset" }));
    expect(screen.getByText("5 of 5 devices")).toBeInTheDocument();
  });

  test("the map has a button per device, dims non-matches instead of hiding them, and moves with the arrow keys", async () => {
    arrange();
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Map" }));
    const map = screen.getByRole("group", { name: /network map, layered by subnet/i });
    const nodes = within(map).getAllByRole("button");
    expect(nodes).toHaveLength(5);
    expect(nodes[0]).toHaveAccessibleName(/inferred.*status/i);
    await user.selectOptions(screen.getByLabelText("Status"), "bad");
    expect(map.querySelectorAll(".is-dim")).toHaveLength(4);
    expect(within(map).getAllByRole("button")).toHaveLength(5);
    nodes[0]!.focus();
    await user.keyboard("{ArrowRight}");
    expect(nodes[0]).not.toHaveFocus();
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("complementary")).toBeInTheDocument();
  });

  test("loads labels once, shows unmatched count and label on table, map and panel, and searches by label", async () => {
    const detail = arrange();
    const asset = detail.assets[0]!;
    const prefix = "Hallway printer".padEnd(22, "x");
    const name = prefix + "🧪tail";
    vi.mocked(getNetworkLabels).mockResolvedValue({
      labels: [makeDeviceLabel(asset.asset_id, { name })], unmatched_labels: 2,
    });
    const user = userEvent.setup();
    renderPage();
    const rowButton = await screen.findByRole("button", { name: new RegExp("Open details for your label, Hallway printer") });
    expect(rowButton.querySelector("bdi")).toHaveTextContent(name);
    expect(within(rowButton.closest("tr")!).getByRole("cell", { name: asset.address })).toBeInTheDocument();
    expect(screen.getByText(/2 saved names are not matched in this import/)).toBeVisible();
    expect(getNetworkLabels).toHaveBeenCalledTimes(1);
    await user.click(rowButton);
    expect(screen.getByRole("heading", { name: new RegExp("your label, Hallway printer") })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Close" }));
    await user.type(screen.getByRole("searchbox", { name: /search/i }), "Hallway printer");
    expect(screen.getByText("1 of 5 devices")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Map" }));
    const map = screen.getByRole("group", { name: /network map/i });
    const named = within(map).getByRole("button", { name: /your label, Hallway printer/ });
    expect(named.querySelector(".topo-node__name--yours")).toHaveTextContent("Hallway print…");
    expect(named.querySelector(".topo-label-tag")).not.toBeNull();
    expect(named.getAttribute("aria-label")).toContain(asset.address);
    expect(named.getAttribute("aria-label")).toContain("Server (inferred)");
    expect(map.querySelectorAll(".is-dim")).toHaveLength(4);
    expect(await axe(map.parentElement!)).toHaveNoViolations();
  });

  test("a name of wide characters is cut to the slot's width on the map", async () => {
    const detail = arrange();
    const asset = detail.assets[0]!;
    vi.mocked(getNetworkLabels).mockResolvedValue({
      labels: [makeDeviceLabel(asset.asset_id, { name: "一二三四五六七八九十一二三四" })], unmatched_labels: 0,
    });
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Map" }));
    const map = screen.getByRole("group", { name: /network map/i });
    const named = within(map).getByRole("button", { name: /your label, 一二三四五六七八九十一二三四/ });
    expect(named.querySelector(".topo-node__name--yours")).toHaveTextContent("一二三四五六…");
    expect(named.querySelector("svg[overflow='hidden']")).not.toBeNull();
  });

  test("a label write refreshes the page and a stale refusal preserves the draft", async () => {
    const detail = arrange();
    const asset = detail.assets[0]!;
    const current = makeDeviceLabel(asset.asset_id, { name: "Spare camera", sequence: 3 });
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: new RegExp("Open details for " + asset.hostnames[0]) }));
    const input = screen.getByRole("textbox", { name: "Your name for this device" });
    await waitFor(() => expect(input).not.toHaveAttribute("readonly"));
    await user.type(input, "Hallway printer");
    vi.mocked(applyNetworkLabel).mockRejectedValue(new ApiError({ status: 409, code: "label_stale", message: "fixed", details: { current } }));
    vi.mocked(getNetworkLabels).mockResolvedValue({ labels: [current], unmatched_labels: 0 });
    await user.click(screen.getByRole("button", { name: "Save name" }));
    expect(await screen.findByText(/Showing the current name/)).toBeVisible();
    expect(input).toHaveValue("Hallway printer");
    expect(getNetworkLabels).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("heading", { name: /your label, Spare camera/ })).toBeVisible();
    const updated = makeDeviceLabel(asset.asset_id, { sequence: 4 });
    vi.mocked(applyNetworkLabel).mockResolvedValue(updated);
    vi.mocked(getNetworkLabels).mockResolvedValue({ labels: [updated], unmatched_labels: 0 });
    await user.click(screen.getByRole("button", { name: "Save name" }));
    expect(applyNetworkLabel).toHaveBeenLastCalledWith({
      import_id: IMPORT_ID, asset_id: asset.asset_id, based_on: 3, action: "set", name: "Hallway printer",
    });
    await waitFor(() => expect(getNetworkLabels).toHaveBeenCalledTimes(3));
    expect(await screen.findByRole("heading", { name: /your label, Hallway printer/ })).toBeVisible();
  });

  test("a failed refresh after a write can be retried without losing the draft", async () => {
    const detail = arrange();
    const asset = detail.assets[0]!;
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: new RegExp("Open details for " + asset.hostnames[0]) }));
    const input = screen.getByRole("textbox", { name: "Your name for this device" });
    await waitFor(() => expect(input).not.toHaveAttribute("readonly"));
    await user.type(input, "Hallway printer");
    vi.mocked(applyNetworkLabel).mockRejectedValue(new ApiError({ status: 503, code: "label_not_saved", message: "not saved" }));
    vi.mocked(getNetworkLabels).mockRejectedValue(new Error("offline"));
    await user.click(screen.getByRole("button", { name: "Save name" }));
    expect(await screen.findByText("The saved names could not be read.")).toBeVisible();
    expect(input).toHaveValue("Hallway printer");
    vi.mocked(getNetworkLabels).mockResolvedValue({ labels: [], unmatched_labels: 0 });
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByText("The saved names could not be read.")).not.toBeInTheDocument());
    await waitFor(() => expect(input).not.toHaveAttribute("readonly"));
    expect(input).toHaveValue("Hallway printer");
  });

  test("a pending write for one device refreshes its label without changing another device's editor", async () => {
    const detail = arrange();
    const [first, second] = detail.assets;
    const user = userEvent.setup();
    let finish!: (value: NetworkDeviceLabel) => void;
    vi.mocked(applyNetworkLabel).mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    renderPage();
    await user.click(await screen.findByRole("button", { name: `Open details for ${first!.hostnames[0]}` }));
    const input = screen.getByRole("textbox", { name: "Your name for this device" });
    await waitFor(() => expect(input).not.toHaveAttribute("readonly"));
    await user.type(input, "Hallway printer");
    await user.click(screen.getByRole("button", { name: "Save name" }));
    await user.click(screen.getByRole("button", { name: `Open details for ${second!.hostnames[0]}` }));
    const updated = makeDeviceLabel(first!.asset_id);
    vi.mocked(getNetworkLabels).mockResolvedValue({ labels: [updated], unmatched_labels: 0 });
    await act(async () => { finish(updated); });
    expect(await screen.findByRole("button", { name: /Open details for your label, Hallway printer/ })).toBeVisible();
    const panel = screen.getByRole("complementary");
    expect(within(panel).getByRole("heading", { name: second!.hostnames[0] })).toBeVisible();
    expect(within(panel).getByRole("textbox", { name: "Your name for this device" })).toHaveValue("");
  });

  test("inferred links can be hidden and a recorded link is never drawn dashed", async () => {
    arrange();
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Map" }));
    const map = screen.getByRole("group", { name: /network map/i });
    expect(map.querySelectorAll(".topo-link:not(.topo-link--inferred)").length).toBeGreaterThan(0);
    const dashed = map.querySelectorAll(".topo-link--inferred").length;
    expect(dashed).toBeGreaterThan(0);
    await user.click(screen.getByRole("checkbox", { name: /links inferred from the subnet/i }));
    expect(map.querySelectorAll(".topo-link--inferred")).toHaveLength(0);
    expect(map.querySelectorAll(".topo-link:not(.topo-link--inferred)").length).toBeGreaterThan(0);
  });

  test("a subnet with many devices collapses into one counted node that expands on activation", async () => {
    const assets = Array.from({ length: 14 }, (_, index) => makeAsset(`192.0.2.${10 + index}`));
    const detail = makeNetworkDetail({ assets });
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });
    vi.mocked(getNetworkImport).mockResolvedValue(detail);
    vi.mocked(getNetworkAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "assessment_not_found", message: "none" }),
    );
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Map" }));
    const map = screen.getByRole("group", { name: /network map/i });
    const aggregate = within(map).getByRole("button", { name: /14 devices, worst status unknown/i });
    expect(within(map).getAllByRole("button")).toHaveLength(1);
    await user.click(aggregate);
    expect(within(map).getAllByRole("button")).toHaveLength(14);
  });

  test("with no saved assessment it says how to make one, shows unknown, and shows no CVE notice", async () => {
    arrange({ assessed: false });
    renderPage();
    expect(await screen.findByText(/no assessment saved for this import/i)).toBeInTheDocument();
    expect(screen.getByText(/assess_network_observations\.py --save --import-id/)).toBeInTheDocument();
    expect(screen.queryByTestId("data-notice-text")).toBeNull();
    expect(screen.getAllByText("Unknown").length).toBeGreaterThan(0);
  });

  test("a backend without the assessment route (plain 404) still shows the map and table with unknown statuses", async () => {
    const detail = fourHostDetail();
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });
    vi.mocked(getNetworkImport).mockResolvedValue(detail);
    vi.mocked(getNetworkAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "not_found", message: "none" }),
    );
    renderPage();
    expect(await screen.findByRole("table", { name: /devices in this import/i })).toBeInTheDocument();
    expect(screen.getByText(/no assessment saved for this import/i)).toBeInTheDocument();
  });

  test("closing the panel returns focus to the map node that opened it", async () => {
    arrange();
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Map" }));
    const map = screen.getByRole("group", { name: /network map/i });
    const node = within(map).getAllByRole("button")[0]!;
    node.focus();
    await user.keyboard("{Enter}");
    await screen.findByRole("complementary");
    await user.keyboard("{Escape}");
    expect(node).toHaveFocus();
  });

  test("an import with no devices says so instead of drawing an empty map", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });
    vi.mocked(getNetworkImport).mockResolvedValue(makeNetworkDetail());
    vi.mocked(getNetworkAssessment).mockResolvedValue({
      ...fourHostAssessment(fourHostDetail()),
      assessments: [],
    });
    renderPage();
    expect(await screen.findByText(/this import has no devices/i)).toBeInTheDocument();
  });

  test("has no accessibility violations in the table or the map", async () => {
    arrange();
    const user = userEvent.setup();
    const { container } = renderPage();
    await screen.findByRole("table");
    expect(await axe(container)).toHaveNoViolations();
    await user.click(screen.getByRole("button", { name: "Map" }));
    await waitFor(() => expect(screen.getByRole("group", { name: /network map/i })).toBeInTheDocument());
    expect(await axe(container)).toHaveNoViolations();
  });
});
