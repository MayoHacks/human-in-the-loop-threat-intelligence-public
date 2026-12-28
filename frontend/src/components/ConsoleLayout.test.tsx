import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useScanStatus } from "../hooks/useScanStatus";
import { AppShell } from "./AppShell";
import { QueueSummary } from "./QueueSummary";
import { RailContent } from "./RailContent";

vi.mock("../hooks/useScanStatus", () => ({ useScanStatus: vi.fn() }));

function mockMode(mode: "off" | "passive" | "active" | null) {
  vi.mocked(useScanStatus).mockReturnValue({ mode, job: null, ready: true, error: false, announcement: "" });
}

/** Media queries as a test sets them; anything unnamed does not match. */
function stubMedia(matching: readonly string[]) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: matching.some((part) => query.includes(part)),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
}

function renderShell(path = "/") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route element={<AppShell />}>
          <Route
            path="*"
            element={
              <>
                <h2>Operator dashboard</h2>
                <QueueSummary assessments={[]} reviewStates={{}} />
              </>
            }
          />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

/** jsdom has no PointerEvent: a mouse event that carries the pointer type stands in for it. */
function pointer(target: Element, pointerType: string, type = "pointermove") {
  const event = new MouseEvent(type, { bubbles: true, clientX: 12, clientY: 8 });
  Object.defineProperty(event, "pointerType", { value: pointerType });
  fireEvent(target, event);
}

beforeEach(() => mockMode("off"));
afterEach(() => vi.unstubAllGlobals());

describe("side rail", () => {
  test.each(["passive", "active"] as const)("offers the network view in %s mode", (mode) => {
    mockMode(mode);
    renderShell();

    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(within(nav).getByRole("link", { name: "Network" })).toHaveAttribute("href", "/network");
  });

  test.each(["off", null] as const)("has no network link when the mode is %s", (mode) => {
    mockMode(mode);
    renderShell();

    expect(screen.queryByRole("link", { name: "Network" })).not.toBeInTheDocument();
  });

  test.each([
    ["/", "Queue", "page"],
    ["/assessments/synthetic", "Queue", "true"],
    ["/network", "Network", "page"],
    ["/network/synthetic", "Network", "true"],
  ])("marks the section for %s", (path, name, current) => {
    mockMode("passive");
    renderShell(path);

    expect(screen.getByRole("link", { name })).toHaveAttribute("aria-current", current);
  });

  test("holds the risk tier counts on a wide screen, with no accessibility violations", async () => {
    stubMedia(["min-width"]);
    const { container } = renderShell();

    const rail = screen.getByRole("complementary", { name: "Sidebar" });
    expect(within(rail).getByRole("group", { name: "By risk tier" })).toBeInTheDocument();
    expect(screen.getByRole("main")).toContainElement(screen.getByRole("group", { name: "By review state" }));
    expect(await axe(container)).toHaveNoViolations();
  });

  test("leaves the risk tier counts in the page on a narrow screen", () => {
    stubMedia([]);
    renderShell();

    expect(screen.getByRole("main")).toContainElement(screen.getByRole("group", { name: "By risk tier" }));
  });
});

test("keeps a link focused when the width moves it out of the rail and back", () => {
  let wide = true;
  const listeners = new Set<() => void>();
  vi.stubGlobal("matchMedia", (query: string) => ({
    get matches() {
      return wide && query.includes("min-width");
    },
    media: query,
    addEventListener: (_: string, listener: () => void) => listeners.add(listener),
    removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
  }));
  const resize = (next: boolean) =>
    act(() => {
      wide = next;
      listeners.forEach((listener) => listener());
    });
  render(
    <MemoryRouter>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="*" element={<RailContent>{() => <a href="#section">Section</a>}</RailContent>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  const link = screen.getByRole("link", { name: "Section" });
  const rail = screen.getByRole("complementary", { name: "Sidebar" });
  expect(rail).toContainElement(link);
  link.focus();

  resize(false);
  expect(screen.getByRole("main")).toContainElement(link);
  expect(link).toHaveFocus();

  resize(true);
  expect(rail).toContainElement(link);
  expect(link).toHaveFocus();
});

describe("pointer light", () => {
  function panel() {
    return screen.getByText("Awaiting review").closest(".counts-strip__item") as HTMLElement;
  }

  test("lights the panel under a mouse and clears when the pointer moves off it", () => {
    renderShell();

    pointer(screen.getByText("Awaiting review"), "mouse");
    expect(panel()).toHaveAttribute("data-lit");
    expect(panel().style.getPropertyValue("--lx")).toBe("12px");

    pointer(screen.getByRole("main"), "mouse");
    expect(panel()).not.toHaveAttribute("data-lit");
  });

  test("stays off for touch", () => {
    renderShell();

    pointer(screen.getByText("Awaiting review"), "touch");
    expect(panel()).not.toHaveAttribute("data-lit");
  });

  test("clears when a finger taps, before it moves", () => {
    renderShell();
    pointer(screen.getByText("Awaiting review"), "mouse");

    pointer(screen.getByRole("main"), "touch", "pointerdown");
    expect(panel()).not.toHaveAttribute("data-lit");
  });

  test("stays off when reduced motion is requested", () => {
    stubMedia(["prefers-reduced-motion", "min-width"]);
    renderShell();

    pointer(screen.getByText("Awaiting review"), "mouse");
    expect(panel()).not.toHaveAttribute("data-lit");
  });
});
