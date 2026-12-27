import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { afterEach, describe, expect, test } from "vitest";

import { THEME_STORAGE_KEY } from "../hooks/useTheme";
import { ThemeControl } from "./ThemeControl";

afterEach(() => {
  document.documentElement.removeAttribute("data-theme");
  window.localStorage.clear();
});

describe("ThemeControl", () => {
  test("is a labeled group of three toggle buttons with System pressed by default", () => {
    render(<ThemeControl />);

    expect(screen.getByRole("group", { name: "Theme" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "System" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Light" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "Dark" })).toHaveAttribute("aria-pressed", "false");
  });

  test("choosing Dark then Light then System updates the page and the pressed state", async () => {
    const user = userEvent.setup();
    render(<ThemeControl />);

    await user.click(screen.getByRole("button", { name: "Dark" }));
    expect(screen.getByRole("button", { name: "Dark" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "System" })).toHaveAttribute("aria-pressed", "false");
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");

    await user.click(screen.getByRole("button", { name: "Light" }));
    expect(document.documentElement).toHaveAttribute("data-theme", "light");

    await user.click(screen.getByRole("button", { name: "System" }));
    expect(document.documentElement).not.toHaveAttribute("data-theme");
    expect(screen.getByRole("button", { name: "System" })).toHaveAttribute("aria-pressed", "true");
  });

  test("is operable from the keyboard", async () => {
    const user = userEvent.setup();
    render(<ThemeControl />);

    await user.tab();
    await user.tab();
    expect(screen.getByRole("button", { name: "Light" })).toHaveFocus();
    await user.keyboard("{Enter}");

    expect(document.documentElement).toHaveAttribute("data-theme", "light");
  });

  test("has no detectable automated accessibility violations in either theme", async () => {
    const { container } = render(<ThemeControl />);
    expect(await axe(container)).toHaveNoViolations();

    document.documentElement.setAttribute("data-theme", "dark");
    expect(await axe(container)).toHaveNoViolations();
  });
});
