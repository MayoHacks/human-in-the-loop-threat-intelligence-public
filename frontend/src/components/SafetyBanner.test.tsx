import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { SafetyBanner } from "./SafetyBanner";

describe("SafetyBanner", () => {
  test("carries all four required synthetic/non-operational labels", () => {
    render(<SafetyBanner />);

    const banner = screen.getByRole("status");
    expect(banner).toHaveTextContent(/synthetic data/i);
    expect(banner).toHaveTextContent(/research \/ capstone/i);
    expect(banner).toHaveTextContent(/non-operational/i);
    expect(banner).toHaveTextContent(/no real-world targeting or decision authority/i);
  });

  test("shows one chip per label, with spaces between them for assistive technology", () => {
    render(<SafetyBanner />);

    const banner = screen.getByRole("status");
    const chips = banner.querySelectorAll(".safety-banner__chip");
    expect(Array.from(chips).map((chip) => chip.textContent)).toEqual([
      "SYNTHETIC DATA",
      "RESEARCH / CAPSTONE",
      "NON-OPERATIONAL",
    ]);
    expect(banner.textContent).toBe(
      "SYNTHETIC DATA RESEARCH / CAPSTONE NON-OPERATIONAL no real-world targeting or decision authority.",
    );
  });

  test("never claims an authenticated/signed-in identity", () => {
    render(<SafetyBanner />);

    const banner = screen.getByRole("status");
    expect(banner).not.toHaveTextContent(/signed in/i);
    expect(banner).not.toHaveTextContent(/logged in/i);
    expect(banner).not.toHaveTextContent(/authenticated as/i);
    expect(banner).not.toHaveTextContent(/verified reviewer/i);
  });
});

describe("SafetyBanner, local network variant", () => {
  test("carries its own labels and never the synthetic ones", () => {
    render(<SafetyBanner variant="local-network" />);

    const banner = screen.getByRole("status");
    const chips = banner.querySelectorAll(".safety-banner__chip");
    expect(Array.from(chips).map((chip) => chip.textContent)).toEqual([
      "LOCAL NETWORK DATA",
      "RESEARCH / CAPSTONE",
      "NON-OPERATIONAL",
    ]);
    expect(banner).toHaveTextContent(/stays on this machine/i);
    expect(banner).not.toHaveTextContent(/synthetic/i);
  });
});
