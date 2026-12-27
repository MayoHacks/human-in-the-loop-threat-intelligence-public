import { render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, test } from "vitest";

import { makeHumanReviewPacket } from "../test/factories";
import { ReviewPacketSection } from "./ReviewPacketSection";

describe("ReviewPacketSection", () => {
  test("renders all three subsections (Evidence, Analyst Narrative, Verification)", () => {
    render(<ReviewPacketSection packet={makeHumanReviewPacket()} />);

    expect(screen.getByRole("heading", { name: /machine-generated review packet composition/i })).toBeInTheDocument();
    expect(screen.getByText(/evidence \(/i)).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: /machine-generated analyst narrative/i }),
    ).toBeInTheDocument();
    expect(screen.getByText(/deterministic verification \(/i)).toBeInTheDocument();
  });

  test("NEVER renders the frozen snapshot fields (decision/reviewer_id/rationale/decided_at) even when populated", () => {
    const packet = makeHumanReviewPacket({
      decision: "approved",
      reviewer_id: "some-reviewer",
      rationale: "some rationale",
      decided_at: "2026-01-01T00:00:00Z",
      current_human_review: null,
    });

    const { container } = render(<ReviewPacketSection packet={packet} />);

    expect(screen.queryByText(/some-reviewer/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/some rationale/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/2026-01-01t00:00:00z/i)).not.toBeInTheDocument();
    const text = container.textContent ?? "";
    expect(text).not.toContain("some-reviewer");
    expect(text).not.toContain("some rationale");
    expect(text).not.toContain("2026-01-01T00:00:00Z");
  });

  test("renders the packet-level should_abstain caveat and abstention_reason_codes when true", () => {
    const packet = makeHumanReviewPacket({
      should_abstain: true,
      abstention_reason_codes: ["low_confidence"],
    });

    render(<ReviewPacketSection packet={packet} />);

    expect(
      screen.getByText(/this packet's composition abstained from full analysis/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/low_confidence/)).toBeInTheDocument();
  });

  test("hides the packet-level abstention caveat when should_abstain is false", () => {
    const packet = makeHumanReviewPacket({ should_abstain: false });

    render(<ReviewPacketSection packet={packet} />);

    expect(
      screen.queryByText(/this packet's composition abstained from full analysis/i),
    ).not.toBeInTheDocument();
  });

  test("renders packet.disclosure verbatim", () => {
    const packet = makeHumanReviewPacket({
      disclosure: "Synthetic disclosure text unique-marker-12345.",
    });

    render(<ReviewPacketSection packet={packet} />);

    expect(screen.getByText(/unique-marker-12345/i)).toBeInTheDocument();
  });

  test("has no detectable automated accessibility violations", async () => {
    const { container } = render(<ReviewPacketSection packet={makeHumanReviewPacket()} />);

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });
});
