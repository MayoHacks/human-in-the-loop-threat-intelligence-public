import { render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, test } from "vitest";
import { buildRailSections } from "../utils/detailSections";
import { SectionRail } from "./SectionRail";

describe("SectionRail", () => {
  test("lists every section as an in-page link, the first marked current", () => {
    render(<SectionRail sections={buildRailSections(true)} />);
    const nav = screen.getByRole("navigation", { name: "On this page" });
    expect(nav).toBeInTheDocument();
    const links = screen.getAllByRole("link");
    expect(links.length).toBe(buildRailSections(true).length);
    expect(links[0]).toHaveAttribute("href", "#section-assessment");
    expect(links[0]).toHaveAttribute("aria-current", "true");
    expect(links[1]).not.toHaveAttribute("aria-current");
  });

  test("omits the packet sections when there is no packet", () => {
    render(<SectionRail sections={buildRailSections(false)} />);
    expect(screen.queryByRole("link", { name: "Evidence" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Audit" })).toBeInTheDocument();
  });

  test("has no accessibility violations", async () => {
    const { container } = render(<SectionRail sections={buildRailSections(true)} />);
    expect(await axe(container)).toHaveNoViolations();
  });
});
