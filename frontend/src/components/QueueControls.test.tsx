import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { DEFAULT_QUEUE_FILTERS } from "../utils/queueView";
import { readAllStyles } from "../test/readStyles";
import { QueueControls } from "./QueueControls";

describe("QueueControls", () => {
  test("offers labeled risk/review filters, announces the result count, and resets both filters", async () => {
    const user = userEvent.setup();
    const onFiltersChange = vi.fn();

    render(
      <QueueControls
        filters={{ riskTier: "high", reviewState: "escalated" }}
        totalCount={6}
        visibleCount={1}
        onFiltersChange={onFiltersChange}
      />,
    );

    expect(screen.getByLabelText(/risk tier/i)).toHaveValue("high");
    expect(screen.getByLabelText(/review state/i)).toHaveValue("escalated");
    expect(screen.getByText("Showing 1 of 6 assessments")).toHaveAttribute("aria-live", "polite");

    await user.click(screen.getByRole("button", { name: /reset/i }));
    expect(onFiltersChange).toHaveBeenCalledWith(DEFAULT_QUEUE_FILTERS);
  });

  test("styles filters and Reset as square, high-contrast outlined controls", async () => {
    const globalStyles = await readAllStyles();

    expect(globalStyles).toMatch(/\.queue-controls select,[\s\S]*?\.queue-controls__reset\s*\{[^}]*min-height:\s*2\.5rem[^}]*border:\s*1px solid var\(--border-strong\)[^}]*border-radius:\s*0/s);
    expect(globalStyles).toMatch(/\.queue-controls__reset:hover\s*\{[^}]*box-shadow:\s*0 0 14px -2px var\(--accent\)/s);
  });
});
