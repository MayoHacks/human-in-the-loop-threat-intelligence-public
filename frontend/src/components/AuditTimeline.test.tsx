import { render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, test } from "vitest";

import { makeAuditEvent } from "../test/factories";
import { AuditTimeline } from "./AuditTimeline";

describe("AuditTimeline", () => {
  test('renders "No audit history recorded for this assessment." when events is empty', () => {
    render(<AuditTimeline events={[]} />);

    expect(
      screen.getByText(/no audit history recorded for this assessment/i),
    ).toBeInTheDocument();
  });

  test("renders events in the given order without re-sorting, with action/timestamp/actor text present", () => {
    const events = [
      makeAuditEvent({
        event_id: "event-1",
        action: "assessment_created",
        occurred_at: "2026-09-01T10:00:00Z",
        actor: "ingestion-service",
        actor_type: "system",
      }),
      makeAuditEvent({
        event_id: "event-2",
        action: "assessment_reviewed",
        occurred_at: "2026-09-01T11:00:00Z",
        actor: "analyst-1",
        actor_type: "human",
      }),
      makeAuditEvent({
        event_id: "event-3",
        action: "packet_composed",
        occurred_at: "2026-09-01T12:00:00Z",
        actor: "packet-builder",
        actor_type: "system",
      }),
    ];

    render(<AuditTimeline events={events} />);

    const items = screen.getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent(/assessment_created/);
    expect(items[1]).toHaveTextContent(/assessment_reviewed/);
    expect(items[2]).toHaveTextContent(/packet_composed/);
    expect(items[0]).toHaveTextContent(/ingestion-service/);
    expect(items[0]).toHaveTextContent(/2026-09-01 10:00 UTC/);
  });

  test("renders a null previous_state/new_state/reason event without the arrow or reason line", () => {
    const event = makeAuditEvent({
      previous_state: null,
      new_state: null,
      reason: null,
    });

    render(<AuditTimeline events={[event]} />);

    expect(screen.queryByText(/reason:/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/→/)).not.toBeInTheDocument();
  });

  test("renders the reason line and previous/new state arrow when present", () => {
    const event = makeAuditEvent({
      previous_state: "pending",
      new_state: "approved",
      reason: "Escalated for senior review",
    });

    render(<AuditTimeline events={[event]} />);

    expect(screen.getByText(/reason: escalated for senior review/i)).toBeInTheDocument();
    expect(screen.getByText(/pending/)).toBeInTheDocument();
    expect(screen.getByText(/approved/)).toBeInTheDocument();
  });

  test("the populated state has no detectable automated accessibility violations", async () => {
    const { container } = render(<AuditTimeline events={[makeAuditEvent()]} />);

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  test("the empty state has no detectable automated accessibility violations", async () => {
    const { container } = render(<AuditTimeline events={[]} />);

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });
});
