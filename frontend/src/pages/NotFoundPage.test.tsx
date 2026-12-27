import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, test } from "vitest";

import { AppShell } from "../components/AppShell";
import { NotFoundPage } from "./NotFoundPage";

function renderNotFound() {
  return render(
    <MemoryRouter initialEntries={["/some/unknown/path"]}>
      <Routes>
        <Route path="/" element={<p>Home</p>} />
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

// Task 10F.3 accessibility closeout: `NotFoundPage` is an independently
// reachable page (`routes.tsx`'s `*` fallback) with no prior direct axe
// coverage of its own -- `routes.test.tsx` proves it renders under this
// exact unmatched-path condition, but asserts no accessibility result.
// Rendered here wrapped in `AppShell` (mirroring `routes.tsx`'s real layout
// route) rather than the bare `renderNotFound()` helper above, so the
// checked render matches the page's actual routing context.
function renderNotFoundInAppShell() {
  return render(
    <MemoryRouter initialEntries={["/some/unknown/path"]}>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/" element={<p>Home</p>} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

describe("NotFoundPage", () => {
  beforeEach(() => {
    document.title = "Synthetic Threat Intelligence Research Dashboard";
  });

  test("renders a 404 heading and a keyboard-reachable link back to home", async () => {
    const user = userEvent.setup();
    renderNotFound();

    expect(screen.getByRole("heading", { name: /page not found/i })).toBeInTheDocument();
    const homeLink = screen.getByRole("link", { name: /return to the dashboard home/i });
    expect(homeLink).toHaveAttribute("href", "/");

    homeLink.focus();
    expect(homeLink).toHaveFocus();
    await user.keyboard("{Enter}");
  });

  test("sets a not-found document title", async () => {
    renderNotFound();

    await waitFor(() => {
      expect(document.title).toBe(
        "Not found | Synthetic Threat Intelligence Research Dashboard",
      );
    });
  });

  test("the unmatched-route render, wrapped in AppShell, has no detectable automated accessibility violations", async () => {
    const { container } = renderNotFoundInAppShell();

    expect(screen.getByRole("heading", { name: /page not found/i })).toBeInTheDocument();

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });
});
