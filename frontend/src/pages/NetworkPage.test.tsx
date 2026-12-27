import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { ApiError } from "../api/client";
import { getNetworkMode, listNetworkImports, type NetworkImportSummary } from "../api/network";
import { NetworkPage } from "./NetworkPage";

vi.mock("../api/network", () => ({
  getNetworkMode: vi.fn(),
  listNetworkImports: vi.fn(),
}));
const scan = vi.hoisted(() => ({ job: null as unknown }));
vi.mock("../hooks/useScanStatus", () => ({
  useScanStatus: () => ({ mode: "active", ready: true, error: false, job: scan.job, announcement: "" }),
  setScanJob: vi.fn(), requestScanStatus: vi.fn(),
}));
vi.mock("../api/networkScan", async (original) => ({
  ...await original<typeof import("../api/networkScan")>(),
  detectScan: vi.fn().mockResolvedValue({ nmap_available: true, targets: [], profiles: [] }),
  getScanAttempts: vi.fn().mockResolvedValue({ attempts: [] }),
}));

function item(overrides: Partial<NetworkImportSummary> = {}): NetworkImportSummary {
  return {
    import_id: "a".repeat(64),
    source_format: "nmap_xml",
    source_file_name: "synthetic.xml",
    source_size_bytes: 1234,
    tool_name: "nmap",
    tool_version: "7.94",
    scan_started_at: null,
    imported_at: "2026-11-22T12:00:00Z",
    mac_addresses_kept: false,
    host_count: 4,
    service_count: 7,
    link_count: 3,
    ...overrides,
  };
}

function renderPage() {
  return render(
    <MemoryRouter>
      <NetworkPage />
    </MemoryRouter>,
  );
}

describe("NetworkPage", () => {
  beforeEach(() => {
    vi.mocked(getNetworkMode).mockReset();
    vi.mocked(listNetworkImports).mockReset();
    scan.job = null;
    window.localStorage.clear();
  });

  test("shows the newest imported file until the earlier ones are asked for", async () => {
    const user = userEvent.setup();
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });
    vi.mocked(listNetworkImports).mockResolvedValue(
      Array.from({ length: 8 }, (_, index) =>
        item({ import_id: String(index).repeat(64), source_file_name: `synthetic-${index}.xml` }),
      ),
    );
    renderPage();
    const earlier = await screen.findByRole("button", { name: "Previous files (7)" });
    expect(screen.getAllByRole("link", { name: "Open map and table" })).toHaveLength(1);
    await user.click(earlier);
    expect(screen.getAllByRole("link", { name: "Open map and table" })).toHaveLength(6);
    await user.selectOptions(screen.getByRole("combobox", { name: "Previous files shown" }), "all");
    expect(screen.getAllByRole("link", { name: "Open map and table" })).toHaveLength(8);
  });

  test("a scan that finishes while the page is open refreshes the imports list", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "active" });
    vi.mocked(listNetworkImports).mockResolvedValueOnce([]).mockResolvedValueOnce([item()]);
    const view = render(<MemoryRouter><NetworkPage /></MemoryRouter>);
    expect(await screen.findByText(/no imports yet/i)).toBeInTheDocument();

    scan.job = {
      scan_id: "s1", state: "done", profile: "quick", elapsed_seconds: 60, task: null,
      task_percent: null, remaining_seconds: null, hosts_found: 4, import_id: "a".repeat(64),
      cancel_requested: false,
    };
    view.rerender(<MemoryRouter><NetworkPage /></MemoryRouter>);

    expect(await screen.findByText("synthetic.xml")).toBeInTheDocument();
    expect(screen.queryByText(/no imports yet/i)).not.toBeInTheDocument();
    expect(listNetworkImports).toHaveBeenCalledTimes(2);
  });

  test("a running scan does not refresh the list; only a saved one does", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "active" });
    vi.mocked(listNetworkImports).mockResolvedValue([]);
    const view = render(<MemoryRouter><NetworkPage /></MemoryRouter>);
    await screen.findByText(/no imports yet/i);

    for (const state of ["running", "importing", "assessing", "failed", "cancelled", "timed_out"]) {
      scan.job = {
        scan_id: "s2", state, profile: "quick", elapsed_seconds: 1, task: null, task_percent: null,
        remaining_seconds: null, hosts_found: null, import_id: null, cancel_requested: false,
      };
      view.rerender(<MemoryRouter><NetworkPage /></MemoryRouter>);
    }

    expect(listNetworkImports).toHaveBeenCalledTimes(1);
  });

  test("with the mode off it shows the not-found page and never asks for imports", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "off" });

    renderPage();

    expect(await screen.findByRole("heading", { name: /page not found/i })).toBeInTheDocument();
    expect(listNetworkImports).not.toHaveBeenCalled();
  });

  test("passive with no imports shows the empty state and how to import", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });
    vi.mocked(listNetworkImports).mockResolvedValue([]);

    renderPage();

    expect(await screen.findByText(/no imports yet/i)).toBeInTheDocument();
    expect(screen.getByText(/import_network_observations\.py/)).toBeInTheDocument();
    expect(screen.getByText(/NETWORK_DISCOVERY_MODE=passive/)).toBeInTheDocument();
  });

  test("active shows the imports like passive and mounts the scan panel", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "active" });
    vi.mocked(listNetworkImports).mockResolvedValue([]);

    renderPage();

    expect(await screen.findByText(/no imports yet/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Scan my network" })).toBeInTheDocument();
    expect(screen.getByText(/start and confirm a scan below/i)).toBeInTheDocument();
    expect(screen.queryByText(/nothing is scanned by this dashboard/i)).not.toBeInTheDocument();
  });

  test("passive lists the imports with their counts and a link to each map", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });
    vi.mocked(listNetworkImports).mockResolvedValue([item(), item({ import_id: "b".repeat(64), source_file_name: "assets.csv", source_format: "csv_asset_list" })]);

    renderPage();

    expect(await screen.findByRole("table", { name: /local network imports/i })).toBeInTheDocument();
    expect(screen.getByText("synthetic.xml")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Previous files (1)" }));
    expect(screen.getByText("CSV asset list")).toBeInTheDocument();
    const links = screen.getAllByRole("link", { name: /open map and table/i });
    expect(links[0]).toHaveAttribute("href", `/network/${"a".repeat(64)}`);
    expect(links).toHaveLength(2);
  });

  test("renders imported strings as text, never as markup", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });
    vi.mocked(listNetworkImports).mockResolvedValue([item({ source_file_name: "<img src=x onerror=alert(1)>.xml" })]);

    const { container } = renderPage();

    expect(await screen.findByText("<img src=x onerror=alert(1)>.xml")).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });

  test("an unreachable API shows the bounded error state", async () => {
    vi.mocked(getNetworkMode).mockRejectedValue(
      new ApiError({ status: null, code: null, message: "network down" }),
    );

    renderPage();

    await waitFor(() => expect(screen.getByRole("alert")).toBeInTheDocument());
    expect(screen.queryByText(/network down/i)).not.toBeInTheDocument();
  });

  test("a failure listing imports shows the bounded error state", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });
    vi.mocked(listNetworkImports).mockRejectedValue(
      new ApiError({ status: 503, code: "network_data_unavailable", message: "boom" }),
    );

    renderPage();

    await waitFor(() => expect(screen.getByRole("alert")).toBeInTheDocument());
  });

  test("has no automated accessibility violations (empty and listed states)", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });
    vi.mocked(listNetworkImports).mockResolvedValue([item()]);

    const { container } = renderPage();
    await screen.findByRole("table", { name: /local network imports/i });

    expect(await axe(container)).toHaveNoViolations();
  });
});
