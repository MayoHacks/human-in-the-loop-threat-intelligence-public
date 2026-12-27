import { render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, expect, test, vi } from "vitest";
import type { ScanJob } from "../../api/networkScan";
import { useScanStatus } from "../../hooks/useScanStatus";
import { ActiveScanLabel } from "./ActiveScanLabel";
vi.mock("../../hooks/useScanStatus", () => ({ useScanStatus: vi.fn() }));
const job: ScanJob = { scan_id: "synthetic", state: "running", profile: "quick", elapsed_seconds: 0, task: null,
  task_percent: null, remaining_seconds: null, hosts_found: null, import_id: null, cancel_requested: false };
beforeEach(() => vi.mocked(useScanStatus).mockReturnValue({ mode: "active", job, ready: true, error: false, announcement: "Scan started." }));
test.each(["running", "importing", "assessing"] as const)("visible text for %s, with polite announcement and no axe violation", async (state) => {
  vi.mocked(useScanStatus).mockReturnValue({ mode: "active", job: { ...job, state }, ready: true, error: false, announcement: "Scan started." });
  const { container } = render(<ActiveScanLabel />);
  expect(screen.getByText("ACTIVE SCAN")).toBeVisible();
  expect(screen.getByText("Scan started.")).toHaveAttribute("aria-live", "polite");
  expect(await axe(container)).toHaveNoViolations();
});
test("completion removes the visible label but announces the finish", () => {
  const { rerender } = render(<ActiveScanLabel />);
  vi.mocked(useScanStatus).mockReturnValue({ mode: "active", job: { ...job, state: "done" }, ready: true, error: false, announcement: "Scan finished." });
  rerender(<ActiveScanLabel />);
  expect(screen.queryByText("ACTIVE SCAN")).not.toBeInTheDocument();
  expect(screen.getByText("Scan finished.")).toHaveAttribute("aria-live", "polite");
});
