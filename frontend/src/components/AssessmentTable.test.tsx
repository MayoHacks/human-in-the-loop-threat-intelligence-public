import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, test, vi } from "vitest";

import type { AssessmentSummary } from "../api/assessments";
import { readAllStyles } from "../test/readStyles";
import { DEFAULT_QUEUE_FILTERS, DEFAULT_QUEUE_SORT, getQueueView, type QueueSort, type ReviewQueueState } from "../utils/queueView";
import { AssessmentTable } from "./AssessmentTable";

const { reviewBadgeStates } = vi.hoisted(() => ({ reviewBadgeStates: [] as string[] }));

vi.mock("./ReviewStatusBadge", async () => {
  const actual = await vi.importActual<typeof import("./ReviewStatusBadge")>("./ReviewStatusBadge");
  return {
    ...actual,
    ReviewStatusBadge: (props: { state: ReviewQueueState }) => {
      reviewBadgeStates.push(props.state);
      return actual.ReviewStatusBadge(props);
    },
  };
});

function summary(overrides: Partial<AssessmentSummary>): AssessmentSummary {
  return {
    assessment_id: "11111111-1111-1111-1111-111111111111",
    risk_score: 0.62,
    risk_tier: "high",
    review_status: "pending",
    human_approved: false,
    is_synthetic: true,
    generated_at: "2026-09-01T12:00:00Z",
    model_version: "rule-based-v1",
    ...overrides,
  };
}

function renderTable(
  assessments: readonly AssessmentSummary[],
  reviewStates: Readonly<Record<string, ReviewQueueState>> = {},
  sort: QueueSort = { key: "risk_score", direction: "descending" },
  onSortChange = () => {},
) {
  return render(
    <MemoryRouter>
      <AssessmentTable
        assessments={assessments}
        reviewStates={reviewStates}
        sort={sort}
        onSortChange={onSortChange}
      />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  reviewBadgeStates.length = 0;
});

describe("AssessmentTable", () => {
  test("renders a semantic table with a visually-hidden caption and column headers", () => {
    renderTable([summary({})]);

    const table = screen.getByRole("table");
    expect(table).toBeInTheDocument();
    expect(screen.getByText("Assessment queue")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /assessment id/i })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /review/i })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /risk tier/i })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /risk score/i })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /generated at/i })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /model version/i })).toBeInTheDocument();
  });

  test("renders one row per assessment with a link to its detail page", () => {
    const a = summary({ assessment_id: "11111111-1111-1111-1111-111111111111" });
    const b = summary({ assessment_id: "22222222-2222-2222-2222-222222222222" });

    renderTable([a, b]);

    const rows = screen.getAllByRole("row");
    // 1 header row + 2 data rows.
    expect(rows).toHaveLength(3);

    const linkA = screen.getByRole("link", { name: /11111111/i });
    expect(linkA).toHaveAttribute("href", `/assessments/${a.assessment_id}`);
    expect(linkA).toHaveAttribute("title", a.assessment_id);

    const linkB = screen.getByRole("link", { name: /22222222/i });
    expect(linkB).toHaveAttribute("href", `/assessments/${b.assessment_id}`);
  });

  test("renders risk score as a fixed 2-decimal plain number, never a percentage", () => {
    renderTable([summary({ risk_score: 0.6 })]);

    expect(screen.getByText("0.60")).toBeInTheDocument();
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();
  });

  test("renders zero rows for an empty assessments array, still with headers present", () => {
    renderTable([]);

    expect(screen.getByRole("table")).toBeInTheDocument();
    const rows = screen.getAllByRole("row");
    expect(rows).toHaveLength(1); // header row only
    expect(screen.queryAllByRole("link")).toHaveLength(0);
  });

  test("renders statuses from authoritative review data, including loading, escalation, and failure", () => {
    const rows = [
      summary({ assessment_id: "11111111-1111-1111-1111-111111111111" }),
      summary({ assessment_id: "22222222-2222-2222-2222-222222222222" }),
      summary({ assessment_id: "33333333-3333-3333-3333-333333333333" }),
      summary({ assessment_id: "44444444-4444-4444-4444-444444444444" }),
    ];
    renderTable(rows, {
      [rows[0]!.assessment_id]: "awaiting",
      [rows[1]!.assessment_id]: "approved",
      [rows[2]!.assessment_id]: "escalated",
      [rows[3]!.assessment_id]: "unavailable",
    });

    expect(screen.getByText("Awaiting review")).toBeInTheDocument();
    expect(screen.getByText("Approved")).toBeInTheDocument();
    expect(screen.getByText("Escalated (needs a further round)")).toBeInTheDocument();
    expect(screen.getByText("Unavailable")).toBeInTheDocument();
  });

  test("uses the shared badge and preserves its visible review label", () => {
    const row = summary({});
    renderTable([row], { [row.assessment_id]: "modified" });

    expect(reviewBadgeStates).toEqual(["modified"]);
    expect(screen.getByText("Modified (final)")).toBeInTheDocument();
  });

  test("shows an initial loading label when a row has no review result yet", () => {
    renderTable([summary({})]);

    expect(screen.getByText("Loading...")).toBeInTheDocument();
  });

  test("marks the active sort column and delegates sort-button clicks", async () => {
    const onSortChange = vi.fn();
    const user = userEvent.setup();
    renderTable([summary({})], {}, { key: "risk_score", direction: "descending" }, onSortChange);

    expect(screen.getByRole("columnheader", { name: /risk score/i })).toHaveAttribute("aria-sort", "descending");
    expect(screen.getByRole("columnheader", { name: /generated at/i })).toHaveAttribute("aria-sort", "none");
    await user.click(screen.getByRole("button", { name: /generated at/i }));
    expect(onSortChange).toHaveBeenCalledWith("generated_at");
  });

  test("labels every cell for the responsive card layout", () => {
    renderTable([summary({})]);

    const cells = screen.getAllByRole("cell");
    expect(cells.map((cell) => cell.getAttribute("data-label"))).toEqual([
      "Assessment ID",
      "Review",
      "Risk Tier",
      "Risk Score",
      "Generated At",
      "Model Version",
    ]);
  });

  test("stacks labeled rows as cards below 40rem instead of scrolling the table sideways", async () => {
    const globalStyles = await readAllStyles();

    expect(globalStyles).toMatch(
      /@media \(max-width: 40rem\)[\s\S]*?\.assessment-table tbody tr\s*\{[^}]*display:\s*grid/s,
    );
    expect(globalStyles).toMatch(
      /\.assessment-table tbody td::before\s*\{[^}]*content:\s*attr\(data-label\)/s,
    );
  });

  test("uses mono table identifiers and numeric values, row hover, and desktop sticky headers", async () => {
    const globalStyles = await readAllStyles();

    expect(globalStyles).toMatch(/\.assessment-table tbody td:first-child[\s\S]*?font-family:\s*var\(--font-mono\)/);
    expect(globalStyles).toMatch(/\.assessment-table tbody td:nth-child\(4\)[\s\S]*?font-variant-numeric:\s*tabular-nums/);
    expect(globalStyles).toMatch(/\.assessment-table thead th[\s\S]*?font-size:\s*0\.6875rem[\s\S]*?text-transform:\s*uppercase/);
    expect(globalStyles).toMatch(/\.assessment-table tbody tr:hover,[\s\S]*?\.assessment-table tbody tr:focus-within/);
    expect(globalStyles).toMatch(/@media \(min-width:\s*64rem\)[\s\S]*?\.assessment-table thead th\s*\{[^}]*position:\s*sticky/s);
  });

  test("renders rows by score descending by default (input order is presentation-only)", () => {
    const oldest = summary({
      assessment_id: "11111111-1111-1111-1111-111111111111",
      generated_at: "2026-08-01T00:00:00Z",
      risk_score: 0.2,
    });
    const middle = summary({
      assessment_id: "22222222-2222-2222-2222-222222222222",
      generated_at: "2026-08-15T00:00:00Z",
      risk_score: 0.5,
    });
    const newest = summary({
      assessment_id: "33333333-3333-3333-3333-333333333333",
      generated_at: "2026-09-01T00:00:00Z",
      risk_score: 0.9,
    });

    // Deliberately supplied out of order to prove the parent view can render
    // the requested risk-first ordering.
    renderTable(getQueueView([oldest, newest, middle], {}, DEFAULT_QUEUE_FILTERS, DEFAULT_QUEUE_SORT));

    const rows = screen.getAllByRole("row").slice(1); // drop header row
    const idCellsInOrder = rows.map((row) => within(row).getAllByRole("cell")[0]?.textContent);

    expect(idCellsInOrder).toEqual(["33333333", "22222222", "11111111"]);
  });

  test("never renders the frozen review_status/human_approved fields", () => {
    renderTable([summary({})]);

    expect(screen.queryByText(/pending/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/human.approved/i)).not.toBeInTheDocument();
  });
});
