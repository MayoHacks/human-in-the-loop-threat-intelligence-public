import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "../../api/client";
import { cancelScan, detectScan, getScanAttempts, startScan, type ScanDetectResponse, type ScanJob } from "../../api/networkScan";
import { requestScanStatus, retryScanStatus, setScanJob, useScanStatus } from "../../hooks/useScanStatus";
import { ScanPanel } from "./ScanPanel";
vi.mock("../../api/networkScan", async (original) => ({ ...await original<typeof import("../../api/networkScan")>(),
  cancelScan: vi.fn(), detectScan: vi.fn(), getScanAttempts: vi.fn(), startScan: vi.fn() }));
vi.mock("../../hooks/useScanStatus", () => ({ requestScanStatus: vi.fn(), retryScanStatus: vi.fn(), setScanJob: vi.fn(), useScanStatus: vi.fn() }));
const detected: ScanDetectResponse = { nmap_available: true, nmap_version: "synthetic", unavailable_reason: null,
  targets: ["192.0.2.0/24"], uses_configured_ranges: false,
  profiles: [{ name: "quick", top_ports: 100, overall_timeout_minutes: 10 }, { name: "standard", top_ports: 1000, overall_timeout_minutes: 90 }] };
const job: ScanJob = { scan_id: "synthetic", state: "running", profile: "quick", elapsed_seconds: 1, task: null,
  task_percent: null, remaining_seconds: null, hosts_found: null, import_id: null, cancel_requested: false };
function status(value: Partial<ReturnType<typeof useScanStatus>> = {}) {
  vi.mocked(useScanStatus).mockReturnValue({ mode: "active", job: null, ready: true, error: false, announcement: "", ...value });
}
function panel(mode: "off" | "passive" | "active" = "active") { return <MemoryRouter><ScanPanel mode={mode} /></MemoryRouter>; }
beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  status();
  vi.mocked(detectScan).mockReset().mockResolvedValue(detected);
  vi.mocked(getScanAttempts).mockReset().mockResolvedValue({ attempts: [] });
  vi.mocked(startScan).mockReset().mockResolvedValue(job);
  vi.mocked(cancelScan).mockReset().mockResolvedValue({ ...job, cancel_requested: true });
});
async function ready() { await waitFor(() => expect(screen.getByRole("button", { name: "Scan my network" })).toBeEnabled()); }

test.each(["off", "passive"] as const)("%s is disabled with reason and calls no scan route", async (mode) => {
  status({ mode });
  const { container } = render(panel(mode));
  expect(screen.getByRole("button", { name: "Scan my network" })).toBeDisabled();
  expect(screen.getByText(/Scanning is off/)).toBeInTheDocument();
  expect(await axe(container)).toHaveNoViolations();
  expect(detectScan).not.toHaveBeenCalled();
  expect(getScanAttempts).not.toHaveBeenCalled();
  expect(startScan).not.toHaveBeenCalled();
  expect(cancelScan).not.toHaveBeenCalled();
});
test.each(["nmap_missing", "nmap_too_old"] as const)("%s disables with download link", async (unavailable_reason) => {
  vi.mocked(detectScan).mockResolvedValue({ ...detected, nmap_available: false, unavailable_reason });
  render(panel());
  expect(await screen.findByRole("link", { name: "Download Nmap" })).toHaveAttribute("href", "https://nmap.org/download.html");
  expect(screen.getByRole("button", { name: "Scan my network" })).toBeDisabled();
  expect(screen.getByText(unavailable_reason === "nmap_missing" ? /Nmap was not found/ : /older than this feature/)).toBeInTheDocument();
});
test("no targets, unavailable detect/token, unreadable status, and pending status all disable with words", async () => {
  vi.mocked(detectScan).mockResolvedValue({ ...detected, targets: [] });
  const first = render(panel());
  expect(await screen.findByText("No private network attached to this computer was found")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Scan my network" })).toBeDisabled();
  first.unmount();
  vi.mocked(detectScan).mockRejectedValue(new Error("synthetic-secret"));
  const second = render(panel());
  expect(await screen.findByText("Scan unavailable. Could not load scan settings or status.")).toBeInTheDocument();
  expect(screen.queryByText("synthetic-secret")).not.toBeInTheDocument();
  second.unmount();
  status({ ready: false });
  vi.mocked(detectScan).mockResolvedValue(detected);
  const third = render(panel());
  expect(screen.getByText("Checking scan availability…")).toBeInTheDocument();
  third.unmount();
  status({ error: true });
  render(panel());
  expect(screen.getByText(/Could not load scan settings or status/)).toBeInTheDocument();
});
test("an active job replaces start with progress and cancel, and publishes cancellation", async () => {
  const user = userEvent.setup();
  status({ job });
  render(panel());
  expect(await screen.findByText("A scan is already running.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Scan my network" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Cancel scan" }));
  expect(cancelScan).toHaveBeenCalledTimes(1);
  expect(setScanJob).toHaveBeenCalledWith({ ...job, cancel_requested: true });
});
test("scan_not_cancellable replaces Cancel with already being saved", async () => {
  const user = userEvent.setup();
  status({ job });
  vi.mocked(cancelScan).mockRejectedValue(new ApiError({ status: 409, code: "scan_not_cancellable", message: "not shown" }));
  render(panel());
  await user.click(screen.getByRole("button", { name: "Cancel scan" }));
  expect(await screen.findByText("Already being saved")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Cancel scan" })).not.toBeInTheDocument();
  expect(requestScanStatus).toHaveBeenCalledTimes(1);
});
test("start requires explicit confirmation every time and publishes the job without an automatic request", async () => {
  const user = userEvent.setup();
  const { container } = render(panel());
  await ready();
  expect(startScan).not.toHaveBeenCalled();
  expect(await axe(container)).toHaveNoViolations();
  await user.click(screen.getByRole("button", { name: "Scan my network" }));
  await user.click(screen.getByRole("checkbox"));
  await user.click(screen.getByRole("button", { name: "Start scan" }));
  expect(startScan).toHaveBeenCalledWith({ profile: "quick", target: "192.0.2.0/24", attested: true }, expect.any(AbortSignal));
  expect(setScanJob).toHaveBeenCalledWith(job);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Scan my network" }));
  expect(screen.getByRole("checkbox")).not.toBeChecked();
  expect(startScan).toHaveBeenCalledTimes(1);
});
test("a start race requests current status, shows fixed error, and never retries start", async () => {
  const user = userEvent.setup();
  vi.mocked(startScan).mockRejectedValue(new ApiError({ status: 409, code: "scan_already_running", message: "not shown" }));
  render(panel()); await ready();
  await user.click(screen.getByRole("button", { name: "Scan my network" }));
  await user.click(screen.getByRole("checkbox"));
  await user.click(screen.getByRole("button", { name: "Start scan" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("A scan is already running.");
  expect(requestScanStatus).toHaveBeenCalledTimes(1);
  expect(startScan).toHaveBeenCalledTimes(1);
});
test("the newest attempt shows with five earlier ones on request, use words, and render API text without markup", async () => {
  vi.mocked(getScanAttempts).mockResolvedValue({ attempts: Array.from({ length: 6 }, (_, i) => ({
    scan_id: String(i), started_at: "2026-11-28T12:00:00Z", finished_at: null, profile: "quick",
    target: i === 0 ? "<img src=x>" : "192.0.2.0/24", nmap_version: "synthetic", outcome: "interrupted", import_id: null,
  })) });
  const user = userEvent.setup();
  const { container } = render(panel());
  expect(await screen.findByRole("region", { name: "Recent scans" })).toBeInTheDocument();
  expect(screen.getAllByRole("listitem")).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "Previous scans (5)" }));
  expect(screen.getAllByRole("listitem")).toHaveLength(6);
  expect(screen.getAllByText(/interrupted \(the server stopped\)/)).toHaveLength(6);
  expect(screen.getByText(/<img src=x>/)).toBeInTheDocument();
  expect(container.querySelector("img")).toBeNull();
});
test("attempt-list failure is omitted without disabling a ready scan", async () => {
  vi.mocked(getScanAttempts).mockRejectedValue(new Error("synthetic"));
  render(panel()); await ready();
  expect(screen.queryByRole("region", { name: "Recent scans" })).not.toBeInTheDocument();
});

test("while a scan runs the reason is that a scan is running, even if a status request failed", async () => {
  status({ job, error: true });
  vi.mocked(detectScan).mockReset().mockRejectedValue(new ApiError({ status: null, code: null, message: "timeout" }));
  render(panel());
  expect(screen.getByText("A scan is already running.")).toBeInTheDocument();
  expect(screen.queryByText(/Could not load scan settings/)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Scan my network" })).toBeDisabled();
});

test("with no scan running, a failed status request is still reported", async () => {
  status({ error: true });
  render(panel());
  expect(screen.getByText(/Could not load scan settings or status/)).toBeInTheDocument();
});


test("a failed load offers Try again, which reads the settings and status again", async () => {
  const user = userEvent.setup();
  vi.mocked(detectScan).mockRejectedValueOnce(new Error("synthetic"));
  render(panel());
  await user.click(await screen.findByRole("button", { name: "Try again" }));
  await ready();
  expect(detectScan).toHaveBeenCalledTimes(2);
  expect(getScanAttempts).toHaveBeenCalledTimes(1);
  expect(retryScanStatus).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
});

test("Try again also reads the recent scans when they failed too", async () => {
  const user = userEvent.setup();
  vi.mocked(detectScan).mockRejectedValueOnce(new Error("synthetic"));
  vi.mocked(getScanAttempts).mockRejectedValueOnce(new Error("synthetic"));
  render(panel());
  await user.click(await screen.findByRole("button", { name: "Try again" }));
  await ready();
  expect(getScanAttempts).toHaveBeenCalledTimes(2);
});

test.each([{ error: false }, { error: true, job }])("Try again is not offered without a failed load (%#)", async (value) => {
  status(value);
  render(panel());
  await screen.findByRole("button", { name: "Scan my network" });
  expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
});

test("more of the recent scans can be shown", async () => {
  const user = userEvent.setup();
  vi.mocked(getScanAttempts).mockResolvedValue({ attempts: Array.from({ length: 12 }, (_, i) => ({
    scan_id: String(i), started_at: "2026-11-28T12:00:00Z", finished_at: null, profile: "quick",
    target: "192.0.2.0/24", nmap_version: "synthetic", outcome: "done", import_id: null,
  })) });
  render(panel());
  await user.click(await screen.findByRole("button", { name: "Previous scans (11)" }));
  await user.selectOptions(screen.getByRole("combobox", { name: "Previous scans shown" }), "10");
  expect(screen.getAllByRole("listitem")).toHaveLength(11);
});
