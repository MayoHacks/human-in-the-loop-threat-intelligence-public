import { render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { ApiError } from "../api/client";
import { getNetworkMode } from "../api/network";
import { NetworkDiscoveryLabel } from "./NetworkDiscoveryLabel";

vi.mock("../api/network", () => ({
  getNetworkMode: vi.fn(),
}));

function renderLabel() {
  return render(
    <MemoryRouter>
      <NetworkDiscoveryLabel />
    </MemoryRouter>,
  );
}

describe("NetworkDiscoveryLabel", () => {
  beforeEach(() => {
    vi.mocked(getNetworkMode).mockReset();
  });

  test("off: names the mode and offers no link", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "off" });

    renderLabel();

    expect(await screen.findByText("Off")).toBeInTheDocument();
    expect(screen.getByText(/no network data is read or shown/i)).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  test("passive: names the mode and links to the local network view", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });

    renderLabel();

    const link = await screen.findByRole("link", { name: /open the local network view/i });
    expect(link).toHaveAttribute("href", "/network");
    expect(screen.getByText(/passive \(imports only\)/i)).toBeInTheDocument();
  });

  test("active: names the mode, still links to the local network view, never says Off", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "active" });

    renderLabel();

    const link = await screen.findByRole("link", { name: /open the local network view/i });
    expect(link).toHaveAttribute("href", "/network");
    expect(screen.getByText(/active \(this application can scan your own network/i)).toBeInTheDocument();
    expect(screen.queryByText("Off")).not.toBeInTheDocument();
  });

  test("an unreadable mode shows nothing at all", async () => {
    vi.mocked(getNetworkMode).mockRejectedValue(
      new ApiError({ status: 404, code: null, message: "not found" }),
    );

    const { container } = renderLabel();

    await waitFor(() => expect(getNetworkMode).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  test("has no automated accessibility violations", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });

    const { container } = renderLabel();
    await screen.findByRole("link");

    expect(await axe(container)).toHaveNoViolations();
  });
});
