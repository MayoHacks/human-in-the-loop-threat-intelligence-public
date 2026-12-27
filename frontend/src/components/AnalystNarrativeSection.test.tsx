import { render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, test } from "vitest";

import { makeAnalystNarrativeSegment, makeAnalystOutput } from "../test/factories";
import { AnalystNarrativeSection } from "./AnalystNarrativeSection";

describe("AnalystNarrativeSection", () => {
  test('renders the "not_generated" bounded copy', () => {
    render(<AnalystNarrativeSection analystOutput={null} availability="not_generated" />);

    expect(
      screen.getByText(/no analyst narrative has been generated for this packet yet/i),
    ).toBeInTheDocument();
  });

  test('renders the "agent_narrative_unavailable" bounded copy without attempting to reconstruct content', () => {
    render(
      <AnalystNarrativeSection analystOutput={null} availability="agent_narrative_unavailable" />,
    );

    expect(
      screen.getByText(
        /an analyst narrative was attempted for this packet but is not available for display/i,
      ),
    ).toBeInTheDocument();
  });

  test('renders multiple segments in given order, grouped/labeled by segment_kind, when "available"', () => {
    const output = makeAnalystOutput({
      segments: [
        makeAnalystNarrativeSegment({
          segment_id: "segment-1",
          segment_kind: "summary",
          text: "First segment text.",
        }),
        makeAnalystNarrativeSegment({
          segment_id: "segment-2",
          segment_kind: "detail",
          text: "Second segment text.",
        }),
      ],
    });

    render(<AnalystNarrativeSection analystOutput={output} availability="available" />);

    const headings = screen.getAllByRole("heading", { level: 4 });
    expect(headings[0]).toHaveTextContent("Summary");
    expect(headings[0]).toHaveAttribute("title", "summary");
    expect(headings[1]).toHaveTextContent("Detail");
    expect(headings[1]).toHaveAttribute("title", "detail");
    expect(screen.getByText(/first segment text/i)).toBeInTheDocument();
    expect(screen.getByText(/second segment text/i)).toBeInTheDocument();
  });

  test("turns machine token headings into readable labels while preserving the raw token", () => {
    const output = makeAnalystOutput({
      segments: [makeAnalystNarrativeSegment({ segment_kind: "supporting_synthesis" })],
    });

    render(<AnalystNarrativeSection analystOutput={output} availability="available" />);

    const heading = screen.getByRole("heading", { name: "Supporting synthesis" });
    expect(heading).toHaveAttribute("title", "supporting_synthesis");
  });

  test("always renders the fixed non-authoritative caption", () => {
    render(<AnalystNarrativeSection analystOutput={null} availability="not_generated" />);

    expect(
      screen.getByText(/machine-generated analysis\. non-authoritative\. synthetic research content\./i),
    ).toBeInTheDocument();
  });

  test("a hostile segment.text string renders as inert text, never an executed element", () => {
    const hostile = '<img src=x onerror=alert(1)>';
    const output = makeAnalystOutput({
      segments: [makeAnalystNarrativeSegment({ text: hostile })],
    });

    const { container } = render(<AnalystNarrativeSection analystOutput={output} availability="available" />);

    expect(screen.getByText(hostile)).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });

  test("shows the abstention caveat with reason codes when should_abstain is true", () => {
    const output = makeAnalystOutput({
      should_abstain: true,
      abstention_reason_codes: ["insufficient_evidence"],
    });

    render(<AnalystNarrativeSection analystOutput={output} availability="available" />);

    expect(screen.getByText(/this analysis abstained from a full narrative/i)).toBeInTheDocument();
    expect(screen.getByText(/insufficient_evidence/)).toBeInTheDocument();
  });

  test("hides the abstention caveat when should_abstain is false", () => {
    const output = makeAnalystOutput({ should_abstain: false });

    render(<AnalystNarrativeSection analystOutput={output} availability="available" />);

    expect(screen.queryByText(/abstained from a full narrative/i)).not.toBeInTheDocument();
  });

  test('the "available" state has no detectable automated accessibility violations', async () => {
    const { container } = render(
      <AnalystNarrativeSection analystOutput={makeAnalystOutput()} availability="available" />,
    );

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  test('the "agent_narrative_unavailable" state has no detectable automated accessibility violations', async () => {
    const { container } = render(
      <AnalystNarrativeSection analystOutput={null} availability="agent_narrative_unavailable" />,
    );

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });
});
