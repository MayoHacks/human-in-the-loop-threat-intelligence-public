import { render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { App } from "./App";

vi.mock("./api/health", () => ({
  getHealth: vi.fn(() => new Promise(() => {})),
}));

describe("App", () => {
  test("renders the safety banner and the home page at the default route", () => {
    render(<App />);

    expect(screen.getByText(/synthetic data/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /operator dashboard/i })).toBeInTheDocument();
  });
});
