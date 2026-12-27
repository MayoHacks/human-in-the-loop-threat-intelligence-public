import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { readAllStyles } from "../test/readStyles";
import { AppShell } from "./AppShell";
import { useScanStatus } from "../hooks/useScanStatus";

vi.mock("../hooks/useScanStatus", () => ({ useScanStatus: vi.fn() }));
beforeEach(() => vi.mocked(useScanStatus).mockReturnValue({ mode: "off", job: null, ready: true, error: false, announcement: "" }));

function renderAppShell() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<p>Routed child content</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

describe("AppShell", () => {
  test.each(["/", "/network", "/network/synthetic", "/assessments/synthetic", "/not-found"])("ACTIVE SCAN remains in the shell on %s", (path) => {
    vi.mocked(useScanStatus).mockReturnValue({ mode: "active", ready: true, error: false, announcement: "Scan started.", job: {
      scan_id: "synthetic", state: "running", profile: "quick", elapsed_seconds: 0, task: null,
      task_percent: null, remaining_seconds: null, hosts_found: null, import_id: null, cancel_requested: false,
    } });
    render(<MemoryRouter initialEntries={[path]}><Routes><Route element={<AppShell />}><Route path="*" element={<p>Routed page</p>} /></Route></Routes></MemoryRouter>);
    expect(screen.getByText("ACTIVE SCAN")).toBeVisible();
    expect(screen.getByRole("banner")).toContainElement(screen.getByText("ACTIVE SCAN"));
    expect(screen.getByText(/non-operational/i)).toBeVisible();
    if (path.startsWith("/network")) expect(screen.getByText("LOCAL NETWORK DATA")).toBeVisible();
  });
  test("renders the persistent safety banner and the routed child via Outlet", () => {
    renderAppShell();

    expect(screen.getByText(/synthetic data/i)).toBeInTheDocument();
    expect(screen.getByText(/non-operational/i)).toBeInTheDocument();
    expect(screen.getByText("Routed child content")).toBeInTheDocument();
  });

  test("renders an accessible page heading", () => {
    renderAppShell();

    expect(
      screen.getByRole("heading", { name: /synthetic threat intelligence research dashboard/i }),
    ).toBeInTheDocument();
  });

  test("puts the theme control in the header, after the banner, on every route", () => {
    renderAppShell();

    const header = screen.getByRole("banner");
    expect(header).toContainElement(screen.getByRole("group", { name: "Theme" }));
    expect(screen.getByRole("button", { name: "System" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("status")).toHaveTextContent(/synthetic data/i);
  });

  test("puts a skip link first in the tab order and points it at the main landmark", async () => {
    const user = userEvent.setup();
    renderAppShell();

    const skipLink = screen.getByRole("link", { name: "Skip to main content" });
    expect(skipLink).toHaveAttribute("href", "#main-content");
    expect(screen.getAllByRole("link")[0]).toBe(skipLink);
    expect(document.getElementById("main-content")).toBeInTheDocument();

    await user.tab();
    expect(skipLink).toHaveFocus();
  });

  test("keeps the skip link offscreen until it receives focus", async () => {
    const globalStyles = await readAllStyles();

    expect(globalStyles).toMatch(/\.skip-link\s*\{[^}]*transform:\s*translateY\(-200%\)/s);
    expect(globalStyles).toMatch(/\.skip-link:focus\s*\{[^}]*transform:\s*translateY\(0\)/s);
  });

  test("has no detectable automated accessibility violations", async () => {
    const { container } = renderAppShell();

    const results = await axe(container);

    expect(results).toHaveNoViolations();
  });
});
