import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, onTestFinished, test, vi } from "vitest";

import type { AssessmentSummary, HumanReview } from "../api/assessments";
import { ApiError } from "../api/client";
import { listAssessmentReviews, listAssessments } from "../api/assessments";
import { getHealth } from "../api/health";
import { CLEAR_AFTER_MS } from "../hooks/useRouteEntrance";
import { readAllStyles } from "../test/readStyles";
import { HomePage } from "./HomePage";

vi.mock("../api/health", () => ({
  getHealth: vi.fn(() => new Promise(() => {})),
}));

vi.mock("../api/assessments", () => ({
  listAssessments: vi.fn(),
  listAssessmentReviews: vi.fn(),
}));

function summary(overrides: Partial<AssessmentSummary> = {}): AssessmentSummary {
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

function review(decision: HumanReview["decision"]): HumanReview {
  return {
    review_id: `review-${decision}`,
    assessment_id: "11111111-1111-1111-1111-111111111111",
    reviewer_id: "synthetic-reviewer",
    decision,
    rationale: "Synthetic test rationale.",
    reviewed_at: "2026-10-21T00:00:00Z",
    revised_assessment: null,
    escalation_reason: null,
    is_synthetic: true,
    reviewed_packet_id: null,
  };
}

function renderHomePage() {
  return render(
    <MemoryRouter>
      <HomePage />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  // `listAssessments`'s mock call history is not reset between tests in
  // this file (no global `clearMocks`/`restoreMocks` configured, mirroring
  // `ConnectionStatus.test.tsx`'s own documented note on the same
  // behavior) -- reset it here so each test's `toHaveBeenCalledTimes`
  // assertion reflects only its own calls, and so a queued `...Once` value a failed test
  // never consumed cannot leak into the next test.
  vi.mocked(listAssessments).mockReset();
  vi.mocked(listAssessmentReviews).mockReset();
  vi.mocked(listAssessmentReviews).mockResolvedValue([]);
  vi.mocked(getHealth).mockReset().mockReturnValue(new Promise(() => {}));
  document.title = "Synthetic Threat Intelligence Research Dashboard";
});

describe("HomePage", () => {
  test("sets the queue page width to the design-system main width", async () => {
    const globalStyles = await readAllStyles();

    expect(globalStyles).toMatch(/body:has\(\.home-page\)\s*\{\s*--main-w:\s*80rem;/);
  });

  test("renders the queue heading and the live connection status", () => {
    vi.mocked(listAssessments).mockReturnValue(new Promise(() => {}));

    renderHomePage();

    expect(screen.getByRole("heading", { name: /operator dashboard/i })).toBeInTheDocument();
    expect(screen.getByText(/checking api connection/i)).toBeInTheDocument();
  });

  test("explains that a human can record a decision while preserving the synthetic, non-operational disclosure", () => {
    vi.mocked(listAssessments).mockReturnValue(new Promise(() => {}));

    renderHomePage();

    expect(
      screen.getByText(
        /synthetic-data research dashboard lists stored assessments and lets a human record a review decision on each assessment page/i,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/non-operational.*synthetic research/i)).toBeInTheDocument();
    expect(screen.queryByText(/read-only/i)).not.toBeInTheDocument();
  });

  test("sets the queue-specific document title", async () => {
    vi.mocked(listAssessments).mockReturnValue(new Promise(() => {}));

    renderHomePage();

    await waitFor(() => {
      expect(document.title).toBe(
        "Assessment queue | Synthetic Threat Intelligence Research Dashboard",
      );
    });
  });

  test("renders a loading status while assessments are being fetched", () => {
    vi.mocked(listAssessments).mockReturnValue(new Promise(() => {}));

    renderHomePage();

    expect(screen.getByText(/loading assessments/i)).toBeInTheDocument();
  });

  test("shows the first-time evidence and decision hint", () => {
    vi.mocked(listAssessments).mockReturnValue(new Promise(() => {}));

    renderHomePage();

    expect(
      screen.getByText("Open an assessment, read the evidence, then record your decision on its page."),
    ).toBeInTheDocument();
  });

  test("renders the assessment table once assessments resolve", async () => {
    vi.mocked(listAssessments).mockResolvedValue([summary({})]);

    renderHomePage();

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeInTheDocument();
    });
    expect(screen.getByRole("link", { name: /11111111/i })).toBeInTheDocument();
  });

  test("marks at most eight queue items once after load, without replaying on sort, filter, or refresh", async () => {
    const user = userEvent.setup();
    const assessments = Array.from({ length: 10 }, (_, index) =>
      summary({
        assessment_id: `00000000-0000-0000-0000-${String(index + 1).padStart(12, "0")}`,
        risk_score: 0.9 - index * 0.05,
        risk_tier: index % 2 === 0 ? "critical" : "low",
      }),
    );
    vi.mocked(listAssessments)
      .mockResolvedValueOnce(assessments)
      .mockResolvedValueOnce(assessments);
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    // The page drops the entrance marks after a safety delay. A busy test runner can stall for
    // longer than that between the render and the assertions, so keep that timer from running here;
    // the test fires `animationend` itself.
    const realSetTimeout = window.setTimeout.bind(window);
    const timers = vi.spyOn(window, "setTimeout").mockImplementation(((
      handler: TimerHandler,
      timeout?: number,
      ...args: unknown[]
    ) =>
      timeout === CLEAR_AFTER_MS
        ? 0
        : realSetTimeout(handler, timeout, ...args)) as typeof window.setTimeout);
    onTestFinished(() => timers.mockRestore());

    const { container } = renderHomePage();

    // The marks are added in an effect that runs just after the table first renders, so wait for
    // the marks themselves: checking the instant the table appears can run in the gap between the
    // two on a slow machine (this test failed on a loaded CI runner and a loaded laptop).
    await waitFor(() => expect(screen.getByRole("table")).toBeInTheDocument());
    await waitFor(() => expect(container.querySelectorAll("[data-enter-i]")).toHaveLength(8));
    const marked = Array.from(container.querySelectorAll<HTMLElement>("[data-enter-i]"));
    expect(marked.map((element) => element.getAttribute("data-enter-i"))).toEqual(
      Array.from({ length: 8 }, (_, index) => String(index)),
    );

    act(() => {
      marked.forEach((element) => element.dispatchEvent(new Event("animationend")));
    });
    expect(container.querySelectorAll("[data-enter-i]")).toHaveLength(0);

    await user.click(screen.getByRole("button", { name: /generated at/i }));
    await user.selectOptions(screen.getByLabelText(/risk tier/i, { selector: "select" }), "critical");
    expect(container.querySelectorAll("[data-enter-i]")).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: /^reset$/i }));
    await user.click(screen.getByRole("button", { name: /refresh assessment queue/i }));

    await waitFor(() => expect(screen.getByRole("table")).toBeInTheDocument());
    expect(container.querySelectorAll("[data-enter-i]")).toHaveLength(0);
  });

  test("renders the bounded empty-state message when no assessments exist", async () => {
    vi.mocked(listAssessments).mockResolvedValue([]);

    renderHomePage();

    await waitFor(() => {
      expect(
        screen.getByText(/no assessments are currently available in this synthetic research dataset/i),
      ).toBeInTheDocument();
    });
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  test("renders ErrorState when the assessment fetch fails", async () => {
    vi.mocked(getHealth).mockRejectedValue(
      new ApiError({ status: null, code: null, message: "network" }),
    );
    vi.mocked(listAssessments).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );

    renderHomePage();

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
    expect(screen.getAllByRole("alert")).toHaveLength(1);
  });

  test("clicking Refresh re-issues the assessments request", async () => {
    const user = userEvent.setup();
    vi.mocked(listAssessments).mockResolvedValue([summary({})]);

    renderHomePage();

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeInTheDocument();
    });
    expect(listAssessments).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: /refresh assessment queue/i }));

    await waitFor(() => {
      expect(listAssessments).toHaveBeenCalledTimes(2);
    });
  });

  test("shows authoritative review disposition in the queue and never reads frozen assessment placeholders", async () => {
    vi.mocked(listAssessments).mockResolvedValue([summary({ human_approved: false, review_status: "pending" })]);
    vi.mocked(listAssessmentReviews).mockResolvedValue([review("approved")]);

    renderHomePage();

    await waitFor(() => {
      expect(screen.getByText("Approved")).toBeInTheDocument();
    });
    expect(screen.getByRole("columnheader", { name: /review/i })).toBeInTheDocument();
    expect(listAssessmentReviews).toHaveBeenCalledWith(
      "11111111-1111-1111-1111-111111111111",
      expect.any(AbortSignal),
    );
    expect(screen.queryByText(/pending/i)).not.toBeInTheDocument();
  });

  test("filters queue rows, announces no matches, and resets filters", async () => {
    const user = userEvent.setup();
    const assessments = [
      summary({ assessment_id: "11111111-1111-1111-1111-111111111111", risk_tier: "high", risk_score: 0.8 }),
      summary({ assessment_id: "22222222-2222-2222-2222-222222222222", risk_tier: "low", risk_score: 0.2 }),
    ];
    vi.mocked(listAssessments).mockResolvedValue(assessments);
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);

    renderHomePage();

    await waitFor(() => expect(screen.getByRole("table")).toBeInTheDocument());
    expect(screen.getByText("Showing 2 of 2 assessments")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/risk tier/i, { selector: "select" }), "critical");
    expect(screen.getByText("No assessments match these filters.")).toBeInTheDocument();
    expect(screen.getByText("Showing 0 of 2 assessments")).toBeInTheDocument();
    const summaryRegion = screen.getByRole("region", { name: "Queue summary" });
    expect(within(summaryRegion).getByText("High").closest(".counts-strip__item")).toHaveTextContent("1High");
    expect(within(summaryRegion).getByText("Low").closest(".counts-strip__item")).toHaveTextContent("1Low");
    await user.click(screen.getByRole("button", { name: /^reset$/i }));
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("Showing 2 of 2 assessments")).toBeInTheDocument();
  });

  test("sort buttons toggle order and expose aria-sort", async () => {
    const user = userEvent.setup();
    vi.mocked(listAssessments).mockResolvedValue([
      summary({ assessment_id: "11111111-1111-1111-1111-111111111111", risk_score: 0.9, generated_at: "2026-09-01T00:00:00Z" }),
      summary({ assessment_id: "22222222-2222-2222-2222-222222222222", risk_score: 0.1, generated_at: "2026-09-02T00:00:00Z" }),
    ]);

    renderHomePage();

    await waitFor(() => expect(screen.getByRole("table")).toBeInTheDocument());
    const generatedHeader = screen.getByRole("columnheader", { name: /generated at/i });
    expect(generatedHeader).toHaveAttribute("aria-sort", "none");
    await user.click(screen.getByRole("button", { name: /generated at/i }));
    expect(generatedHeader).toHaveAttribute("aria-sort", "descending");
    expect(screen.getAllByRole("row")[1]).toHaveTextContent("22222222");
    await user.click(screen.getByRole("button", { name: /generated at/i }));
    expect(generatedHeader).toHaveAttribute("aria-sort", "ascending");
    expect(screen.getAllByRole("row")[1]).toHaveTextContent("11111111");
  });

  test("the loaded queue and counts summary have no detectable automated accessibility violations", async () => {
    vi.mocked(listAssessments).mockResolvedValue([summary({})]);

    const { container } = renderHomePage();

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeInTheDocument();
    });
    expect(screen.getByRole("region", { name: "Queue summary" })).toBeInTheDocument();

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  test("the empty queue state has no detectable automated accessibility violations", async () => {
    vi.mocked(listAssessments).mockResolvedValue([]);

    const { container } = renderHomePage();

    await waitFor(() => {
      expect(screen.getByText(/no assessments are currently available/i)).toBeInTheDocument();
    });

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  test("the error queue state has no detectable automated accessibility violations", async () => {
    vi.mocked(listAssessments).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );

    const { container } = renderHomePage();

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });
});
