import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { getAssessment, listAssessmentReviews, listAssessments } from "./api/assessments";
import { ApiError } from "./api/client";
import { getNetworkMode, listNetworkImports } from "./api/network";
import { AppRoutes } from "./routes";

vi.mock("./api/health", () => ({
  getHealth: vi.fn(() => new Promise(() => {})),
}));

vi.mock("./api/network", () => ({
  getNetworkMode: vi.fn(() => new Promise(() => {})),
  listNetworkImports: vi.fn(() => new Promise(() => {})),
}));

vi.mock("./api/assessments", async (importOriginal) => {
  // Partial mock: only the three network-issuing functions are replaced.
  // `isHumanReviewFinalized` (a pure, synchronous, non-network helper
  // `AssessmentDetailPage` also needs) stays the genuine implementation --
  // mirrors `AssessmentDetailPage.test.tsx`'s own identical mock shape.
  // Load-bearing as of Task 10F.2's composed queue->detail test, which
  // renders far enough for the Human Review section (and this helper) to
  // actually run.
  const actual = await importOriginal<typeof import("./api/assessments")>();
  return {
    ...actual,
    listAssessments: vi.fn(() => new Promise(() => {})),
    getAssessment: vi.fn(() => new Promise(() => {})),
    listAssessmentReviews: vi.fn(() => new Promise(() => {})),
  };
});

const ASSESSMENT_ID = "11111111-1111-1111-1111-111111111111";

beforeEach(() => {
  // No global `clearMocks`/`restoreMocks` is configured (mirrors the same
  // documented note in `ConnectionStatus.test.tsx`/other 10C test files) --
  // clear call history here so each test's assertions reflect only its
  // own render.
  vi.mocked(listAssessments).mockClear();
  vi.mocked(getAssessment).mockClear();
  vi.mocked(listAssessmentReviews).mockClear();
});

describe("AppRoutes", () => {
  test("renders HomePage (wrapped in AppShell) at /", () => {
    render(
      <MemoryRouter initialEntries={["/"]}>
        <AppRoutes />
      </MemoryRouter>,
    );

    expect(screen.getByRole("heading", { name: /operator dashboard/i })).toBeInTheDocument();
    expect(screen.getByText(/synthetic data/i)).toBeInTheDocument();
  });

  test("renders NotFoundPage (still wrapped in AppShell) for an unmatched path", () => {
    render(
      <MemoryRouter initialEntries={["/does-not-exist"]}>
        <AppRoutes />
      </MemoryRouter>,
    );

    expect(screen.getByRole("heading", { name: /page not found/i })).toBeInTheDocument();
    expect(screen.getByText(/synthetic data/i)).toBeInTheDocument();
  });

  test("directly deep-linking to /assessments/:id resolves AssessmentDetailPage (wrapped in AppShell), without visiting / first", async () => {
    vi.mocked(getAssessment).mockResolvedValue({
      assessment_id: ASSESSMENT_ID,
      risk_score: 0.62,
      risk_tier: "high",
      review_status: "pending",
      human_approved: false,
      is_synthetic: true,
      generated_at: "2026-09-01T12:00:00Z",
      model_version: "rule-based-v1",
      risk_factors: [],
      confidence: { score: 0.8, basis: "test" },
      uncertainty: { level: "low", lower_bound: null, upper_bound: null, rationale: "test" },
      narrative: "Deterministic narrative text.",
      information_gaps: [],
      evidence_ids: [],
      subject_entity_ids: [],
      provenance: {
        source_system: "synthetic-generator",
        source_id: "fixture-source-1",
        retrieved_or_ingested_at: "2026-01-01T00:00:00Z",
        transformation_chain: [],
        is_synthetic: true,
        origin_type: "synthetic_generator",
        generation_metadata: null,
      },
    });
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);

    render(
      <MemoryRouter initialEntries={[`/assessments/${ASSESSMENT_ID}`]}>
        <AppRoutes />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: ASSESSMENT_ID })).toBeInTheDocument();
    });
    expect(screen.getByText(/synthetic data/i)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /page not found/i })).not.toBeInTheDocument();
  });

  test("a syntactically-malformed-looking assessment id still renders the detail page shell (a bounded ApiError), not the router's NotFoundPage", async () => {
    vi.mocked(getAssessment).mockRejectedValue(
      new ApiError({ status: 422, code: "validation_error", message: "Invalid identifier." }),
    );

    render(
      <MemoryRouter initialEntries={["/assessments/not-a-real-uuid"]}>
        <AppRoutes />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
    expect(screen.getByRole("heading", { name: /not-a-real-uuid/i })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /page not found/i })).not.toBeInTheDocument();
  });

  test("a genuinely nonexistent assessment id renders the detail page's own not-found message, distinct from the router's *-route NotFoundPage", async () => {
    vi.mocked(getAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No record." }),
    );

    render(
      <MemoryRouter initialEntries={[`/assessments/${ASSESSMENT_ID}`]}>
        <AppRoutes />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText(/does not exist in this dataset/i)).toBeInTheDocument();
    });
    // The router's own "*" 404 copy must never appear on this route.
    expect(screen.queryByText(/page you requested does not exist in this dashboard/i)).not.toBeInTheDocument();
  });

  test("does not fetch assessments (queue) when navigating directly to a genuinely unmatched path", () => {
    render(
      <MemoryRouter initialEntries={["/does-not-exist"]}>
        <AppRoutes />
      </MemoryRouter>,
    );

    expect(listAssessments).not.toHaveBeenCalled();
  });

  test("Task 10F.2: clicking a real queue-row link navigates (via the router, not manual navigation) to that assessment's detail page", async () => {
    const user = userEvent.setup();
    vi.mocked(listAssessments).mockResolvedValue([
      {
        assessment_id: ASSESSMENT_ID,
        risk_score: 0.62,
        risk_tier: "high",
        review_status: "pending",
        human_approved: false,
        is_synthetic: true,
        generated_at: "2026-09-01T12:00:00Z",
        model_version: "rule-based-v1",
      },
    ]);
    vi.mocked(getAssessment).mockResolvedValue({
      assessment_id: ASSESSMENT_ID,
      risk_score: 0.62,
      risk_tier: "high",
      review_status: "pending",
      human_approved: false,
      is_synthetic: true,
      generated_at: "2026-09-01T12:00:00Z",
      model_version: "rule-based-v1",
      risk_factors: [],
      confidence: { score: 0.8, basis: "test" },
      uncertainty: { level: "low", lower_bound: null, upper_bound: null, rationale: "test" },
      narrative: "Deterministic narrative text.",
      information_gaps: [],
      evidence_ids: [],
      subject_entity_ids: [],
      provenance: {
        source_system: "synthetic-generator",
        source_id: "fixture-source-1",
        retrieved_or_ingested_at: "2026-01-01T00:00:00Z",
        transformation_chain: [],
        is_synthetic: true,
        origin_type: "synthetic_generator",
        generation_metadata: null,
      },
    });
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);

    render(
      <MemoryRouter initialEntries={["/"]}>
        <AppRoutes />
      </MemoryRouter>,
    );

    const rowLink = await screen.findByRole("link", { name: new RegExp(ASSESSMENT_ID.slice(0, 8), "i") });
    expect(rowLink).toHaveAttribute("href", `/assessments/${ASSESSMENT_ID}`);

    await user.click(rowLink);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: ASSESSMENT_ID })).toBeInTheDocument();
    });
    // The queue is gone; the detail page (still wrapped in AppShell) is what
    // rendered, via a real router navigation triggered by a real click --
    // not a manual `initialEntries`/direct-navigation shortcut. "Synthetic
    // data" now appears twice (the AppShell banner and, once the
    // non-terminal review form has also loaded, its own disclosure) --
    // `getAllByText` (not `getByText`) is deliberate here.
    expect(screen.queryByRole("heading", { name: /operator dashboard/i })).not.toBeInTheDocument();
    expect(screen.getAllByText(/synthetic data/i).length).toBeGreaterThan(0);
  });

  test("/network with the mode passive shows the local network page under its own banner", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "passive" });
    vi.mocked(listNetworkImports).mockResolvedValue([]);

    render(
      <MemoryRouter initialEntries={["/network"]}>
        <AppRoutes />
      </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: /local network/i })).toBeInTheDocument();
    expect(screen.getAllByText(/local network data/i).length).toBeGreaterThan(0);
    expect(screen.queryByText(/^synthetic data$/i)).not.toBeInTheDocument();
  });

  test("/network with the mode off is the not-found page, not a topology page", async () => {
    vi.mocked(getNetworkMode).mockResolvedValue({ mode: "off" });

    render(
      <MemoryRouter initialEntries={["/network"]}>
        <AppRoutes />
      </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: /page not found/i })).toBeInTheDocument();
  });
});
