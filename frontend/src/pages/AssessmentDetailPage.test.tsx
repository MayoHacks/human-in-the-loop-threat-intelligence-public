import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router";
import { beforeEach, describe, expect, test, vi } from "vitest";

import type { AssessmentDetail, HumanReview } from "../api/assessments";
import { getAssessment, listAssessmentReviews } from "../api/assessments";
import { listAuditEvents } from "../api/audit";
import { ApiError } from "../api/client";
import { getReviewPacketForAssessment } from "../api/reviewPacket";
import { completeHumanReview } from "../api/reviews";
import { makeAuditEvent, makeHumanReviewPacket } from "../test/factories";
import { readAllStyles } from "../test/readStyles";
import { AssessmentDetailPage } from "./AssessmentDetailPage";

vi.mock("../api/assessments", async (importOriginal) => {
  // Partial mock: only the two network-issuing functions are replaced.
  // `isHumanReviewFinalized` is a pure, synchronous, non-network helper --
  // it stays the genuine implementation so the new Task 10E.5 form-gating
  // tests below exercise real gating logic, not a stubbed-out mock.
  const actual = await importOriginal<typeof import("../api/assessments")>();
  return {
    ...actual,
    getAssessment: vi.fn(),
    listAssessmentReviews: vi.fn(),
  };
});

vi.mock("../api/audit", () => ({
  listAuditEvents: vi.fn(),
}));

vi.mock("../api/reviewPacket", () => ({
  getReviewPacketForAssessment: vi.fn(),
}));

// Task 10E.6: the one mutating call this page dispatches. Mocked here
// (mirroring the other four network-issuing mocks above) so every test
// below controls its resolution/rejection deterministically -- never a real
// network call.
vi.mock("../api/reviews", () => ({
  completeHumanReview: vi.fn(),
}));

const ASSESSMENT_ID = "11111111-1111-1111-1111-111111111111";

function detail(overrides: Partial<AssessmentDetail> = {}): AssessmentDetail {
  return {
    assessment_id: ASSESSMENT_ID,
    risk_score: 0.62,
    risk_tier: "high",
    review_status: "pending",
    human_approved: false,
    is_synthetic: true,
    generated_at: "2026-09-01T12:00:00Z",
    model_version: "rule-based-v1",
    risk_factors: [{ description: "Elevated activity", weight: 0.4, supporting_evidence_ids: [] }],
    confidence: { score: 0.8, basis: "Consistent multi-source corroboration" },
    uncertainty: {
      level: "moderate",
      lower_bound: 0.5,
      upper_bound: 0.7,
      rationale: "Limited independent confirmation",
    },
    narrative: "Deterministic narrative text.",
    information_gaps: ["No confirmed logistics chain"],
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
    ...overrides,
  };
}

function review(overrides: Partial<HumanReview> = {}): HumanReview {
  return {
    review_id: "22222222-2222-2222-2222-222222222222",
    assessment_id: ASSESSMENT_ID,
    reviewer_id: "analyst-1",
    decision: "approved",
    rationale: "Consistent with known patterns.",
    reviewed_at: "2026-09-01T13:00:00Z",
    revised_assessment: null,
    escalation_reason: null,
    is_synthetic: true,
    reviewed_packet_id: null,
    ...overrides,
  };
}

function renderDetailPage(id: string = ASSESSMENT_ID) {
  return render(
    <MemoryRouter initialEntries={[`/assessments/${id}`]}>
      <Routes>
        <Route path="/assessments/:id" element={<AssessmentDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  // Mock call history is not reset between tests in this file (no global
  // `clearMocks`/`restoreMocks` configured) -- clear here so each test's
  // `toHaveBeenCalledTimes` assertion reflects only its own calls.
  vi.mocked(getAssessment).mockClear();
  vi.mocked(listAssessmentReviews).mockClear();
  vi.mocked(listAuditEvents).mockClear();
  vi.mocked(getReviewPacketForAssessment).mockClear();
  vi.mocked(completeHumanReview).mockClear();
  document.title = "Synthetic Threat Intelligence Research Dashboard";

  // Sensible defaults for the two 10D secondary fetches, so tests that
  // don't care about audit history / the review packet don't each need to
  // mock them individually -- an empty audit history and "no packet built
  // yet" (a legitimate, non-error state) are the least surprising defaults.
  // Tests that do care override these afterward (`mockResolvedValue`/
  // `mockRejectedValue` calls made inside a `test(...)` body run after this
  // `beforeEach`, so they take precedence).
  vi.mocked(listAuditEvents).mockResolvedValue([]);
  vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
    new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
  );
});

describe("AssessmentDetailPage", () => {
  test("review form styles are readable, touch-sized, full-width on narrow screens, and keep a primary submit control", async () => {
    const globalStyles = await readAllStyles();

    expect(globalStyles).toMatch(/\.human-review-action-form\s*\{[^}]*font-size:\s*1rem/s);
    expect(globalStyles).toMatch(
      /\.human-review-action-form__option\s*\{[^}]*min-height:\s*44px/s,
    );
    expect(globalStyles).toMatch(
      /\.human-review-action-form__field input,\s*\.human-review-action-form__field textarea\s*\{[^}]*width:\s*100%/s,
    );
    expect(globalStyles).toMatch(
      /\.human-review-action-form form button\[type="submit"\]\s*\{[^}]*background-color:\s*var\(--color-accent\)/s,
    );
    expect(globalStyles).toMatch(/:focus-visible\s*\{[^}]*outline:\s*3px solid var\(--color-focus\)/s);
  });

  test("renders a loading status while the assessment is being fetched", () => {
    vi.mocked(getAssessment).mockReturnValue(new Promise(() => {}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);

    renderDetailPage();

    expect(screen.getByText(/loading assessment/i)).toBeInTheDocument();
  });

  test("shows the packet evidence, narrative, verification, and provenance before the review form", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockResolvedValue(makeHumanReviewPacket());

    renderDetailPage();

    await screen.findByRole(
      "heading",
      { name: /machine-generated review packet composition/i },
      { timeout: 10_000 },
    );
    const formHeading = await screen.findByRole(
      "heading",
      { name: /record a review decision/i },
      { timeout: 10_000 },
    );
    const evidenceHeadings = [
      screen.getByRole("heading", { name: /machine-generated review packet composition/i }),
      screen.getByRole("heading", { name: "Evidence" }),
      screen.getByRole("heading", { name: /machine-generated analyst narrative/i }),
      screen.getByText(/deterministic verification/i),
      screen.getByRole("heading", { name: "Provenance" }),
    ];

    for (const evidenceHeading of evidenceHeadings) {
      expect(
        evidenceHeading.compareDocumentPosition(formHeading) & Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy();
    }
    expect(screen.getByText(/no human decision recorded/i)).toBeInTheDocument();
  });

  test("sets an assessment-specific document title using the first eight id characters", async () => {
    vi.mocked(getAssessment).mockReturnValue(new Promise(() => {}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);

    renderDetailPage();

    await waitFor(() => {
      expect(document.title).toBe(
        "Assessment 11111111 | Synthetic Threat Intelligence Research Dashboard",
      );
    });
  });

  test("renders a compact risk summary heading with the full identifier directly below", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([review({})]);

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: ASSESSMENT_ID })).toBeInTheDocument();
    });
    expect(screen.getByText("Assessment 11111111")).toBeInTheDocument();
    expect(screen.getByText(ASSESSMENT_ID)).toBeInTheDocument();
    expect(screen.getAllByText("Risk tier: High")).toHaveLength(3);
    expect(screen.getAllByText("Risk score: 0.62")).toHaveLength(2);
    expect(screen.getByRole("heading", { name: /machine assessment/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /human review/i })).toBeInTheDocument();
    expect(screen.getByText(/deterministic assessment narrative/i)).toBeInTheDocument();
    expect(screen.getByText(/deterministic narrative text/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getAllByText(/approved/i).length).toBeGreaterThan(0);
    });
  });

  test("never labels the deterministic narrative as an analyst narrative", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/deterministic assessment narrative/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/analyst narrative/i)).not.toBeInTheDocument();
  });

  test("renders an assessment-specific not-found message (not the router NotFoundPage) on record_not_found", async () => {
    vi.mocked(getAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No record." }),
    );

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
    expect(screen.getByText(/does not exist in this dataset/i)).toBeInTheDocument();
    expect(screen.queryByText(/page not found/i)).not.toBeInTheDocument();
  });

  test("renders a bounded error state on a non-not-found error", async () => {
    vi.mocked(getAssessment).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
    expect(screen.getByText(/unable to load this assessment/i)).toBeInTheDocument();
  });

  test("does not fetch reviews before assessment existence is confirmed, and never fetches reviews at all for a not-found assessment", async () => {
    vi.mocked(getAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No record." }),
    );

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/does not exist in this dataset/i)).toBeInTheDocument();
    });

    expect(listAssessmentReviews).not.toHaveBeenCalled();
  });

  test("fetches reviews only after the assessment fetch succeeds", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([review({})]);

    renderDetailPage();

    await waitFor(() => {
      expect(listAssessmentReviews).toHaveBeenCalledWith(ASSESSMENT_ID, expect.anything());
    });
  });

  test('renders "No human decision recorded." when the reviews array is empty', async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/no human decision recorded/i)).toBeInTheDocument();
    });
  });

  test('shows "Loading human review history" (not "No human decision recorded.") while the review-history request is still pending', async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    // Deliberately never resolves -- deterministically pins the component in
    // the reviews-pending state rather than racing a timer/sleep.
    vi.mocked(listAssessmentReviews).mockReturnValue(new Promise(() => {}));

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: ASSESSMENT_ID })).toBeInTheDocument();
    });
    // The reviews request settles into its final (indefinitely) pending
    // state asynchronously relative to the assessment success render --
    // `waitFor` here, rather than asserting immediately, is what lets this
    // test observe that final state deterministically instead of a
    // transient intermediate one.
    await waitFor(() => {
      expect(screen.getByText(/loading human review history/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/no human decision recorded/i)).not.toBeInTheDocument();
  });

  test('transitions from "Loading human review history" to "No human decision recorded." once the review-history request resolves to an empty array', async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    let resolveReviews: ((reviews: HumanReview[]) => void) | undefined;
    vi.mocked(listAssessmentReviews).mockReturnValue(
      new Promise<HumanReview[]>((resolve) => {
        resolveReviews = resolve;
      }),
    );

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/loading human review history/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/no human decision recorded/i)).not.toBeInTheDocument();

    resolveReviews?.([]);

    await waitFor(() => {
      expect(screen.getByText(/no human decision recorded/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/loading human review history/i)).not.toBeInTheDocument();
  });

  test("renders a bounded error state for human review history on a reviews-fetch error, and never falsely renders \"No human decision recorded.\"", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/unable to load human review history/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/no human decision recorded/i)).not.toBeInTheDocument();
  });

  test("uses the latest (last) review element when multiple reviews exist", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([
      review({ decision: "escalated", reviewed_at: "2026-09-01T13:00:00Z" }),
      review({ decision: "rejected", reviewed_at: "2026-09-01T14:00:00Z" }),
    ]);

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getAllByText(/rejected/i).length).toBeGreaterThan(0);
    });
  });

  test("clicking Refresh re-issues the assessment request", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: ASSESSMENT_ID })).toBeInTheDocument();
    });
    expect(getAssessment).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: /refresh assessment detail/i }));

    await waitFor(() => {
      expect(getAssessment).toHaveBeenCalledTimes(2);
    });
  });

  // NOTE: this test previously asserted that no "provenance" text rendered
  // anywhere on the page, deferring that rendering to a later checkpoint
  // (hence the "(10D scope)" name below). This checkpoint is that deferred
  // work: a labeled Provenance section is now an intentional, required part
  // of the page. The assertion is updated accordingly -- raw
  // evidence_ids/subject_entity_ids identifier arrays (and the packet's own
  // unstructured `provenance` dict) still must never be dumped verbatim;
  // only the labeled `Assessment.provenance` fields render.
  test("does not render supporting_evidence_ids/evidence_ids/subject_entity_ids as raw identifier lists (10D scope)", async () => {
    vi.mocked(getAssessment).mockResolvedValue(
      detail({ evidence_ids: ["44444444-4444-4444-4444-444444444444"] }),
    );
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/machine assessment/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/44444444-4444-4444-4444-444444444444/)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /^provenance$/i })).toBeInTheDocument();
  });

  test("the loaded detail state has no detectable automated accessibility violations", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([review({})]);

    const { container } = renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /machine assessment/i })).toBeInTheDocument();
    });

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  test("the not-found detail state has no detectable automated accessibility violations", async () => {
    vi.mocked(getAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No record." }),
    );

    const { container } = renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  test("the bounded-error detail state has no detectable automated accessibility violations", async () => {
    vi.mocked(getAssessment).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );

    const { container } = renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  // --- 10D checkpoint 3: audit history + review packet composition wiring ---

  test("does not call the three secondary endpoints before the assessment fetch resolves, and calls all three once it does", async () => {
    let resolveAssessment: ((value: AssessmentDetail) => void) | undefined;
    vi.mocked(getAssessment).mockReturnValue(
      new Promise<AssessmentDetail>((resolve) => {
        resolveAssessment = resolve;
      }),
    );
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);

    renderDetailPage();

    expect(listAssessmentReviews).not.toHaveBeenCalled();
    expect(listAuditEvents).not.toHaveBeenCalled();
    expect(getReviewPacketForAssessment).not.toHaveBeenCalled();

    resolveAssessment?.(detail({}));

    await waitFor(() => {
      expect(listAssessmentReviews).toHaveBeenCalledTimes(1);
    });
    expect(listAuditEvents).toHaveBeenCalledTimes(1);
    expect(getReviewPacketForAssessment).toHaveBeenCalledTimes(1);
  });

  test("a full successful render calls getReviewPacketForAssessment exactly once (no per-claim/per-evidence fan-out)", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([review({})]);
    vi.mocked(listAuditEvents).mockResolvedValue([makeAuditEvent()]);
    vi.mocked(getReviewPacketForAssessment).mockResolvedValue(makeHumanReviewPacket());

    renderDetailPage();

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: /machine-generated review packet composition/i }),
      ).toBeInTheDocument();
    });

    expect(getReviewPacketForAssessment).toHaveBeenCalledTimes(1);
  });

  test("packet fetch failure does not blank Machine Assessment, Human Review, or Audit History", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([review({})]);
    vi.mocked(listAuditEvents).mockResolvedValue([makeAuditEvent()]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/unable to load the review packet/i)).toBeInTheDocument();
    });
    expect(screen.getByRole("heading", { name: /machine assessment/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getAllByText(/approved/i).length).toBeGreaterThan(0);
    });
    // `level: 3` disambiguates this page-level heading from `AuditTimeline`'s
    // own internal `h4` heading of the same name (rendered one level deeper,
    // per its `headingLevel="h4"` prop -- see `AssessmentDetailPage.tsx`).
    expect(
      screen.getByRole("heading", { name: /assessment audit history/i, level: 3 }),
    ).toBeInTheDocument();
    expect(screen.getByText(/ingestion-service/i)).toBeInTheDocument();
  });

  test("audit fetch failure does not blank Machine Assessment, Human Review, or the packet section", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([review({})]);
    vi.mocked(listAuditEvents).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );
    vi.mocked(getReviewPacketForAssessment).mockResolvedValue(makeHumanReviewPacket());

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/unable to load audit history/i)).toBeInTheDocument();
    });
    expect(screen.getByRole("heading", { name: /machine assessment/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getAllByText(/approved/i).length).toBeGreaterThan(0);
    });
    expect(
      screen.getByRole("heading", { name: /machine-generated review packet composition/i }),
    ).toBeInTheDocument();
  });

  test("reviews fetch failure does not blank Machine Assessment, the packet section, or Audit History; Human Review shows its own bounded error", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );
    vi.mocked(listAuditEvents).mockResolvedValue([makeAuditEvent()]);
    vi.mocked(getReviewPacketForAssessment).mockResolvedValue(makeHumanReviewPacket());

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/unable to load human review history/i)).toBeInTheDocument();
    });
    expect(screen.getByRole("heading", { name: /machine assessment/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: /machine-generated review packet composition/i }),
      ).toBeInTheDocument();
    });
    // `level: 3` disambiguates this page-level heading from `AuditTimeline`'s
    // own internal `h4` heading of the same name (rendered one level deeper,
    // per its `headingLevel="h4"` prop -- see `AssessmentDetailPage.tsx`).
    expect(
      screen.getByRole("heading", { name: /assessment audit history/i, level: 3 }),
    ).toBeInTheDocument();
  });

  test('renders a bounded "not yet built" status (not an alert) when the review packet 404s with record_not_found', async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet." }),
    );

    renderDetailPage();

    await waitFor(() => {
      expect(
        screen.getByText(/no review packet has been built for this assessment yet/i),
      ).toBeInTheDocument();
    });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText(/unable to load the review packet/i)).not.toBeInTheDocument();
  });

  test("clicking Refresh re-issues all four requests once the assessment resolves again", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet." }),
    );

    renderDetailPage();

    await waitFor(() => {
      expect(getReviewPacketForAssessment).toHaveBeenCalledTimes(1);
    });
    expect(getAssessment).toHaveBeenCalledTimes(1);
    expect(listAssessmentReviews).toHaveBeenCalledTimes(1);
    expect(listAuditEvents).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: /refresh assessment detail/i }));

    await waitFor(() => {
      expect(getAssessment).toHaveBeenCalledTimes(2);
    });
    await waitFor(() => {
      expect(listAssessmentReviews).toHaveBeenCalledTimes(2);
    });
    await waitFor(() => {
      expect(listAuditEvents).toHaveBeenCalledTimes(2);
    });
    await waitFor(() => {
      expect(getReviewPacketForAssessment).toHaveBeenCalledTimes(2);
    });
  });

  test("Provenance section renders assessment-derived fields, plus a packet-sourced line only when the packet is loaded", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockResolvedValue(
      makeHumanReviewPacket({
        packet_id: "77777777-8888-0000-0000-000000000001",
        created_at: "2026-09-02T08:00:00Z",
      }),
    );

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /^provenance$/i })).toBeInTheDocument();
    });
    expect(screen.getByText(/source system: synthetic-generator/i)).toBeInTheDocument();
    expect(screen.getByText(/source id: fixture-source-1/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/sourced from packet 77777777, built/i)).toBeInTheDocument();
    });
  });

  test("Provenance section still renders assessment-derived fields, without the packet-sourced line, when the packet is not loaded", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    // Default beforeEach mock: getReviewPacketForAssessment rejects 404
    // ("no packet built yet") -- deliberately left unmocked here.

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /^provenance$/i })).toBeInTheDocument();
    });
    expect(screen.getByText(/source system: synthetic-generator/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(
        screen.getByText(/no review packet has been built for this assessment yet/i),
      ).toBeInTheDocument();
    });
    expect(screen.queryByText(/sourced from packet/i)).not.toBeInTheDocument();
  });

  test("a full-success render including the review packet composition and audit history sections has no detectable automated accessibility violations", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([review({})]);
    vi.mocked(listAuditEvents).mockResolvedValue([makeAuditEvent()]);
    vi.mocked(getReviewPacketForAssessment).mockResolvedValue(makeHumanReviewPacket());

    const { container } = renderDetailPage();

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: /machine-generated review packet composition/i }),
      ).toBeInTheDocument();
    });
    await waitFor(() => {
      // `level: 3` disambiguates this page-level heading from `AuditTimeline`'s
    // own internal `h4` heading of the same name (rendered one level deeper,
    // per its `headingLevel="h4"` prop -- see `AssessmentDetailPage.tsx`).
    expect(
      screen.getByRole("heading", { name: /assessment audit history/i, level: 3 }),
    ).toBeInTheDocument();
    });

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  test("a rendered review-packet bounded-error state has no detectable automated accessibility violations", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );

    const { container } = renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/unable to load the review packet/i)).toBeInTheDocument();
    });

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  // --- Task 10E.5: HumanReviewActionForm visibility gating ------------------
  // `HumanReviewActionForm` is deliberately never mocked in this file: it
  // makes no network calls and holds only synchronous local state, so
  // rendering it for real is both safe and preferable to a mock (unlike
  // `getAssessment`/`listAssessmentReviews`/`listAuditEvents`/
  // `getReviewPacketForAssessment`, which stay mocked exactly as above).

  test("renders the human review action form when reviews load successfully with no prior review", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });
  });

  test("renders the human review action form and the escalated-but-not-finalized copy when the latest review's decision is escalated", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([review({ decision: "escalated" })]);

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });
    expect(screen.getByText(/escalated review disposition but is not finalized/i)).toBeInTheDocument();
  });

  // Mirrors `app.review.workflow._TERMINAL_DECISIONS`
  // (`APPROVED`/`MODIFIED`/`REJECTED`) -- each of these finalizes the
  // assessment, so the form must never render, and the escalated-only
  // "not finalized" copy must never appear either.
  const TERMINAL_DECISIONS_FOR_FORM_GATING = ["approved", "rejected", "modified"] as const;

  for (const decision of TERMINAL_DECISIONS_FOR_FORM_GATING) {
    test(`does not render the human review action form when the latest review's decision is ${decision}`, async () => {
      vi.mocked(getAssessment).mockResolvedValue(detail({}));
      vi.mocked(listAssessmentReviews).mockResolvedValue([review({ decision })]);

      renderDetailPage();

      await waitFor(() => {
        expect(screen.getAllByText(new RegExp(decision, "i")).length).toBeGreaterThan(0);
      });
      expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
      expect(
        screen.queryByText(/escalated review disposition but is not finalized/i),
      ).not.toBeInTheDocument();
    });
  }

  test("does not render the human review action form while reviews are still loading", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockReturnValue(new Promise(() => {}));

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/loading human review history/i)).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
  });

  test("does not render the human review action form when the reviews fetch errors", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/unable to load human review history/i)).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
  });

  // --- Task 10E.6: real dispatch, conflict/network/validation handling, ----
  // and the authoritative post-submit refresh. `completeHumanReview` is
  // mocked (see the `vi.mock("../api/reviews", ...)` above); every other
  // network-issuing function stays mocked exactly as it is for the rest of
  // this file.

  test("a successful APPROVED submission calls completeHumanReview exactly once with the expected request, refreshes reviews/audit/packet, and hides the form afterward", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([review({ review_id: "aaaaaaaa-0000-0000-0000-00000000000a", decision: "approved" })]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    vi.mocked(completeHumanReview).mockResolvedValue(review({ decision: "approved" }));

    renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(completeHumanReview).toHaveBeenCalledTimes(1);
    });
    expect(completeHumanReview).toHaveBeenCalledWith(ASSESSMENT_ID, {
      reviewer_id: "analyst-1",
      decision: "approved",
      rationale: "Consistent with known patterns.",
      escalation_reason: undefined,
      reviewed_packet_id: undefined,
    });

    await waitFor(() => {
      expect(listAssessmentReviews).toHaveBeenCalledTimes(2);
    });
    await waitFor(() => {
      expect(listAuditEvents).toHaveBeenCalledTimes(2);
    });
    await waitFor(() => {
      expect(getReviewPacketForAssessment).toHaveBeenCalledTimes(2);
    });

    await waitFor(() => {
      expect(screen.getByText(/current disposition: approved/i)).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
  });

  test('a successful REJECTED submission issues one POST, triggers the refresh calls, and the form becomes unavailable afterward', async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([review({ review_id: "bbbbbbbb-0000-0000-0000-00000000000b", decision: "rejected" })]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    vi.mocked(completeHumanReview).mockResolvedValue(review({ decision: "rejected" }));

    renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /reject assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-5");
    await user.type(screen.getByLabelText(/rationale/i), "Contradicted by corroborating evidence.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(completeHumanReview).toHaveBeenCalledTimes(1);
    });
    await waitFor(() => {
      expect(listAssessmentReviews).toHaveBeenCalledTimes(2);
    });
    await waitFor(() => {
      expect(listAuditEvents).toHaveBeenCalledTimes(2);
    });
    await waitFor(() => {
      expect(getReviewPacketForAssessment).toHaveBeenCalledTimes(2);
    });

    await waitFor(() => {
      expect(screen.getByText(/current disposition: rejected/i)).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
  });

  test("a successful ESCALATED submission shows the ESCALATED disposition, keeps the form available, and resets it (no preselected decision, empty fields) for a fresh round", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([
        review({
          review_id: "cccccccc-0000-0000-0000-00000000000c",
          decision: "escalated",
          escalation_reason: "Needs senior review.",
        }),
      ]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    vi.mocked(completeHumanReview).mockResolvedValue(review({ decision: "escalated" }));

    renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /escalate assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-6");
    await user.type(screen.getByLabelText(/rationale/i), "Ambiguous corroboration.");
    await user.type(screen.getByLabelText(/escalation reason/i), "Requires senior analyst input.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(screen.getByText(/current disposition: escalated/i)).toBeInTheDocument();
    });
    expect(completeHumanReview).toHaveBeenCalledTimes(1);

    // Non-terminal: the form remains available, but reset for a fresh round
    // (the `resetKey` change, driven by the newly appeared `review_id`).
    expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    const radios = screen.getAllByRole("radio");
    for (const radio of radios) {
      expect(radio).not.toBeChecked();
    }
    expect(screen.getByLabelText(/reviewer id/i)).toHaveValue("");
    expect(screen.getByLabelText(/rationale/i)).toHaveValue("");
    expect(screen.queryByLabelText(/escalation reason/i)).not.toBeInTheDocument();
  });

  test("Task 10F.2: starting from an existing, already-authoritative ESCALATED review, a subsequent terminal APPROVED submission completes normally -- the prior ESCALATED state is never treated as terminal, the POST response is never shown as authoritative, and the form closes only once the server's terminal review is confirmed via GET", async () => {
    const user = userEvent.setup();
    const escalatedReview = review({
      review_id: "eeeeeeee-0000-0000-0000-00000000000e",
      decision: "escalated",
      reviewer_id: "analyst-first",
      escalation_reason: "Needs senior review.",
    });
    const terminalReview = review({
      review_id: "ffffffff-0000-0000-0000-00000000000f",
      decision: "approved",
      reviewer_id: "analyst-second",
    });
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews)
      .mockResolvedValueOnce([escalatedReview])
      .mockResolvedValueOnce([escalatedReview, terminalReview]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    // The POST response is deliberately a DIFFERENT reviewer than the
    // authoritative GET refresh below -- proving the response is never
    // itself rendered as authoritative (it is `void`d in production code;
    // only the subsequent GET drives the displayed disposition).
    vi.mocked(completeHumanReview).mockResolvedValue(
      review({
        review_id: "ffffffff-0000-0000-0000-00000000000f",
        decision: "approved",
        reviewer_id: "UNTRUSTED-POST-RESPONSE-REVIEWER",
      }),
    );

    renderDetailPage();

    // Non-terminal starting state: ESCALATED is already the authoritative
    // (GET-derived) disposition, and the form is available because
    // ESCALATED is deliberately excluded from the terminal set.
    await waitFor(() => {
      expect(screen.getByText(/current disposition: escalated/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/escalated review disposition but is not finalized/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-second");
    await user.type(screen.getByLabelText(/rationale/i), "Second-round review clears the concern.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    // GET-derived, authoritative disposition updates to the new terminal
    // APPROVED review -- never the untrusted POST response's reviewer, and
    // the prior ESCALATED review/its non-finalized copy are no longer
    // shown as current.
    await waitFor(() => {
      expect(screen.getByText(/current disposition: approved/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/analyst-second/i)).toBeInTheDocument();
    expect(screen.queryByText(/UNTRUSTED-POST-RESPONSE-REVIEWER/i)).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain("UNTRUSTED-POST-RESPONSE-REVIEWER");
    expect(screen.queryByText(/current disposition: escalated/i)).not.toBeInTheDocument();
    expect(
      screen.queryByText(/escalated review disposition but is not finalized/i),
    ).not.toBeInTheDocument();

    // Terminal: the form closes, and exactly one POST was ever issued.
    expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
    expect(completeHumanReview).toHaveBeenCalledTimes(1);
  });

  test("two rapid Confirm activations (double-submit) still produce exactly one completeHumanReview call", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([review({ decision: "approved" })]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    let resolveCompletion: ((value: HumanReview) => void) | undefined;
    vi.mocked(completeHumanReview).mockReturnValue(
      new Promise<HumanReview>((resolve) => {
        resolveCompletion = resolve;
      }),
    );

    renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));

    const confirmButton = screen.getByRole("button", { name: /confirm review/i });
    await user.click(confirmButton);
    await user.click(confirmButton);

    expect(completeHumanReview).toHaveBeenCalledTimes(1);

    resolveCompletion?.(review({ decision: "approved" }));
    await waitFor(() => {
      expect(screen.getByText(/current disposition: approved/i)).toBeInTheDocument();
    });
  });

  test("a 409 assessment_already_finalized conflict shows bounded conflict copy, issues no second POST, refreshes to the existing terminal review, and hides the form", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([review({ decision: "approved", reviewer_id: "analyst-x" })]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    vi.mocked(completeHumanReview).mockRejectedValue(
      new ApiError({ status: 409, code: "assessment_already_finalized", message: "Already finalized." }),
    );

    renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(screen.getByText(/this assessment already has a final review recorded/i)).toBeInTheDocument();
    });
    expect(completeHumanReview).toHaveBeenCalledTimes(1);
    await waitFor(() => {
      expect(screen.getByText(/current disposition: approved/i)).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
  });

  test("a 409 non_monotonic_review_timestamp conflict refreshes to the concurrent ESCALATED review with no retry, and the form remains available (reset)", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([
        review({
          review_id: "dddddddd-0000-0000-0000-00000000000d",
          decision: "escalated",
          reviewer_id: "analyst-concurrent",
        }),
      ]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    vi.mocked(completeHumanReview).mockRejectedValue(
      new ApiError({ status: 409, code: "non_monotonic_review_timestamp", message: "Non-monotonic." }),
    );

    renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /escalate assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Ambiguous corroboration.");
    await user.type(screen.getByLabelText(/escalation reason/i), "Needs a second opinion.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(screen.getByText(/another review was recorded concurrently/i)).toBeInTheDocument();
    });
    expect(completeHumanReview).toHaveBeenCalledTimes(1);
    await waitFor(() => {
      expect(screen.getByText(/current disposition: escalated/i)).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
  });

  test("Task 10F.2 (ADR-0018 D14): a 409 terminal_review_conflict shows bounded conflict copy, issues no second POST, automatically refetches audit/packet/reviews, and hides the form once the server's genuinely terminal review is confirmed via GET -- the locally attempted decision is never shown as successful and no raw backend detail ever renders", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([review({ decision: "approved", reviewer_id: "analyst-server" })]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    vi.mocked(completeHumanReview).mockRejectedValue(
      new ApiError({
        status: 409,
        code: "terminal_review_conflict",
        message:
          'duplicate key value violates unique constraint "uq_human_reviews_terminal_per_assessment"',
      }),
    );

    renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /reject assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-local");
    await user.type(screen.getByLabelText(/rationale/i), "Contradicted by corroborating evidence.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    // D14: bounded, fixed conflict copy -- never the raw backend
    // message/constraint name from the mocked ApiError above.
    await waitFor(() => {
      expect(
        screen.getByText(/another review was already finalized for this assessment/i),
      ).toBeInTheDocument();
    });
    expect(screen.queryByText(/uq_human_reviews_terminal_per_assessment/i)).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain("uq_human_reviews_terminal_per_assessment");

    // D14: the server's genuinely terminal review (APPROVED) -- never the
    // locally attempted REJECTED intent -- becomes the displayed
    // disposition, confirming GET /reviews is what determines it.
    await waitFor(() => {
      expect(screen.getByText(/current disposition: approved/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/analyst-server/i)).toBeInTheDocument();
    expect(screen.queryByText(/current disposition: rejected/i)).not.toBeInTheDocument();

    // D14: exactly one POST, zero automatic retry; the automatic
    // authoritative refresh refetches reviews/audit/packet together,
    // mirroring the existing assessment_already_finalized 409 orchestration.
    expect(completeHumanReview).toHaveBeenCalledTimes(1);
    expect(listAssessmentReviews).toHaveBeenCalledTimes(2);
    expect(listAuditEvents).toHaveBeenCalledTimes(2);
    expect(getReviewPacketForAssessment).toHaveBeenCalledTimes(2);

    // D14: never overwrite/resubmit -- the form closes because the
    // now-authoritative review is terminal.
    expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: /reject assessment/i })).not.toBeInTheDocument();
  });

  test("a 422 validation_error returns the form to editing with bounded copy, retains entered values, and triggers no refresh", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    vi.mocked(completeHumanReview).mockRejectedValue(
      new ApiError({ status: 422, code: "validation_error", message: "Invalid request body." }),
    );

    renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /reject assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-2");
    await user.type(screen.getByLabelText(/rationale/i), "Does not match known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(
        screen.getAllByText(/the review could not be recorded because the request was invalid/i).length,
      ).toBeGreaterThan(0);
    });
    expect(screen.queryByText(/invalid request body/i)).not.toBeInTheDocument();
    expect(completeHumanReview).toHaveBeenCalledTimes(1);
    expect(listAssessmentReviews).toHaveBeenCalledTimes(1);
    expect(listAuditEvents).toHaveBeenCalledTimes(1);
    expect(getReviewPacketForAssessment).toHaveBeenCalledTimes(1);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /record a review decision/i })).toBeInTheDocument();
    });
    expect(screen.getByRole("radio", { name: /reject assessment/i })).toBeChecked();
    expect(screen.getByLabelText(/reviewer id/i)).toHaveValue("analyst-2");
    expect(screen.getByLabelText(/rationale/i)).toHaveValue("Does not match known patterns.");
    expect(screen.getByText(/no human decision recorded/i)).toBeInTheDocument();
  });

  test('a network/timeout failure (status null) shows "could not be confirmed" copy (never "failed"/"not saved"), locks further submission, and a manual GET-only refresh resolves it with zero additional completeHumanReview calls', async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValueOnce([]).mockResolvedValueOnce([]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    vi.mocked(completeHumanReview).mockRejectedValue(
      new ApiError({ status: null, code: null, message: "Network failure." }),
    );

    renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(screen.getByText(/could not be confirmed/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/\bfailed\b/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/not saved/i)).not.toBeInTheDocument();
    expect(completeHumanReview).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
    expect(screen.getByText(/no human decision recorded/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /refresh review state/i }));

    await waitFor(() => {
      expect(screen.queryByText(/could not be confirmed/i)).not.toBeInTheDocument();
    });
    expect(completeHumanReview).toHaveBeenCalledTimes(1);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });
  });

  test("an unexpected non-ApiError exception during submission is treated as ambiguous (never a definite validation failure), never renders the raw error text, and a manual refresh that finds a terminal review closes the form with the server's disposition", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([review({ decision: "approved", reviewer_id: "analyst-server" })]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    // Deliberately a plain, non-`ApiError` exception -- Task 10F.1's
    // regression target. `completeHumanReview`/`apiFetch` are expected to
    // only ever throw `ApiError`, but this proves the page's own catch-all
    // fails conservatively even if that invariant is somehow violated,
    // rather than silently assuming the mutation was never dispatched.
    vi.mocked(completeHumanReview).mockRejectedValue(new Error("INTERNAL_UNTRUSTED_ERROR_TEXT"));

    const { container } = renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    // Ambiguous, bounded copy -- never a definite-failure or
    // validation-error framing, and never the raw exception text.
    await waitFor(() => {
      expect(screen.getByText(/could not be confirmed/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/\bfailed\b/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/not saved/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/nothing was submitted/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/the request was invalid/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/check the entered values/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/INTERNAL_UNTRUSTED_ERROR_TEXT/)).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain("INTERNAL_UNTRUSTED_ERROR_TEXT");

    // Exactly one dispatch; no automatic retry; further submission is
    // locked (the form itself is gone, not merely disabled) until an
    // authoritative refresh resolves the ambiguity.
    expect(completeHumanReview).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
    // The prior (pre-submission) authoritative state -- no review existed
    // yet -- is what still renders; the locally-attempted decision is never
    // shown as if it were authoritative.
    expect(screen.getByText(/no human decision recorded/i)).toBeInTheDocument();

    // Task 10F.3 accessibility closeout: this exact unexpected
    // non-ApiError ambiguity render (distinct from the network/5xx
    // ambiguity state already covered by a dedicated axe test below) had
    // no direct automated accessibility assertion. The role/announcement
    // structure and the manual "Refresh review state" control's
    // accessibility are asserted here, in place, rather than duplicating
    // this whole mutation-flow test.
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /refresh review state/i })).toBeInTheDocument();
    const results = await axe(container);
    expect(results).toHaveNoViolations();

    // Manual, GET-only authoritative refresh is the only way out.
    await user.click(screen.getByRole("button", { name: /refresh review state/i }));

    // The refresh discovers a genuine terminal review recorded server-side:
    // the server's review -- never the locally-attempted intent -- controls
    // the final disposition and the form's eligibility.
    await waitFor(() => {
      expect(screen.getByText(/current disposition: approved/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/analyst-server/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/could not be confirmed/i)).not.toBeInTheDocument();

    // The refresh itself issued no additional mutation, and the original
    // mutation was never retried.
    expect(completeHumanReview).toHaveBeenCalledTimes(1);
  });

  test('a 5xx failure is treated the same as network/timeout ambiguity (never asserted as a definite failure)', async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    vi.mocked(completeHumanReview).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );

    renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(screen.getByText(/could not be confirmed/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/\bfailed\b/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/not saved/i)).not.toBeInTheDocument();
    expect(completeHumanReview).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: /refresh review state/i })).toBeInTheDocument();
  });

  test("a reviews-refresh failure after a successful 201 keeps the form unavailable, never fabricates HumanDispositionSummary from the POST response, and shows the refresh-incomplete bounded copy", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews)
      .mockResolvedValueOnce([])
      .mockRejectedValueOnce(new ApiError({ status: 500, code: "internal_error", message: "boom" }));
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    vi.mocked(completeHumanReview).mockResolvedValue(review({ decision: "approved" }));

    renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/the review was accepted by the server, but the current review state could not be refreshed/i),
      ).toBeInTheDocument();
    });
    expect(screen.getByText(/no human decision recorded/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
  });

  test("a successful POST and successful reviews refresh still show independent bounded audit/packet failures when their own refetches fail", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([review({ decision: "approved" })]);
    vi.mocked(listAuditEvents)
      .mockResolvedValueOnce([])
      .mockRejectedValueOnce(new ApiError({ status: 500, code: "internal_error", message: "boom" }));
    vi.mocked(getReviewPacketForAssessment)
      .mockRejectedValueOnce(new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }))
      .mockRejectedValueOnce(new ApiError({ status: 500, code: "internal_error", message: "boom" }));
    vi.mocked(completeHumanReview).mockResolvedValue(review({ decision: "approved" }));

    renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(screen.getByText(/current disposition: approved/i)).toBeInTheDocument();
    });
    await waitFor(() => {
      expect(screen.getByText(/unable to load audit history/i)).toBeInTheDocument();
    });
    await waitFor(() => {
      expect(screen.getByText(/unable to load the review packet/i)).toBeInTheDocument();
    });
  });

  test("the ambiguous-outcome locked mutation state has no detectable automated accessibility violations", async () => {
    const user = userEvent.setup();
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    vi.mocked(completeHumanReview).mockRejectedValue(
      new ApiError({ status: null, code: null, message: "Network failure." }),
    );

    const { container } = renderDetailPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /refresh review state/i })).toBeInTheDocument();
    });

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  test("a full-success render with a non-terminal (no prior) review, including the rendered human review action form, has no detectable automated accessibility violations", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    vi.mocked(listAuditEvents).mockResolvedValue([makeAuditEvent()]);
    vi.mocked(getReviewPacketForAssessment).mockResolvedValue(makeHumanReviewPacket());

    const { container } = renderDetailPage();

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  test("packet fetch failure does not suppress the human review action form when the latest review is non-terminal", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([review({ decision: "escalated" })]);
    vi.mocked(listAuditEvents).mockResolvedValue([makeAuditEvent()]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/unable to load the review packet/i)).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
  });

  test("audit fetch failure does not suppress the human review action form when the latest review is non-terminal", async () => {
    vi.mocked(getAssessment).mockResolvedValue(detail({}));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    vi.mocked(listAuditEvents).mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "boom" }),
    );
    vi.mocked(getReviewPacketForAssessment).mockResolvedValue(makeHumanReviewPacket());

    renderDetailPage();

    await waitFor(() => {
      expect(screen.getByText(/unable to load audit history/i)).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
  });

  test("Task 10F.2: a route-param change to a different assessment ID while a mutation is in a locked, ambiguous-outcome state never leaks that lock/notice, the attempted decision, reviewer ID, rationale, or escalation reason into the newly displayed assessment", async () => {
    const OTHER_ASSESSMENT_ID = "99999999-9999-9999-9999-999999999999";
    const user = userEvent.setup();

    vi.mocked(getAssessment).mockImplementation((id) => Promise.resolve(detail({ assessment_id: id })));
    vi.mocked(listAssessmentReviews).mockResolvedValue([]);
    vi.mocked(listAuditEvents).mockResolvedValue([]);
    vi.mocked(getReviewPacketForAssessment).mockRejectedValue(
      new ApiError({ status: 404, code: "record_not_found", message: "No packet built yet." }),
    );
    vi.mocked(completeHumanReview).mockRejectedValue(
      new ApiError({ status: null, code: null, message: "Network error." }),
    );

    // Test-only harness: a sibling `useNavigate` button drives the same
    // route-param transition a real "next assessment" link would, without
    // adding any such navigation to production UI (out of Task 10F.2
    // scope) -- `AssessmentDetailPage` itself is rendered completely
    // unmodified, exercising its existing `useEffect(..., [id])` reset.
    function Harness() {
      const navigate = useNavigate();
      return (
        <>
          <button
            type="button"
            onClick={() => navigate(`/assessments/${OTHER_ASSESSMENT_ID}`)}
          >
            Test-only: go to other assessment
          </button>
          <AssessmentDetailPage />
        </>
      );
    }

    render(
      <MemoryRouter initialEntries={[`/assessments/${ASSESSMENT_ID}`]}>
        <Routes>
          <Route path="/assessments/:id" element={<Harness />} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: ASSESSMENT_ID })).toBeInTheDocument();
    });
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("radio", { name: /escalate assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-a");
    await user.type(screen.getByLabelText(/rationale/i), "Assessment A rationale.");
    await user.type(screen.getByLabelText(/escalation reason/i), "Assessment A escalation reason.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    // Assessment A is now locked in the ambiguous-outcome mutation phase.
    await waitFor(() => {
      expect(screen.getByText(/could not be confirmed/i)).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /review submission/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /refresh review state/i })).toBeInTheDocument();
    expect(completeHumanReview).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: /test-only: go to other assessment/i }));

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: OTHER_ASSESSMENT_ID })).toBeInTheDocument();
    });

    // None of assessment A's mutation lock/notice state leaks into B.
    expect(screen.queryByText(/could not be confirmed/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /refresh review state/i })).not.toBeInTheDocument();

    // B loads/derives entirely from its own (empty) authoritative reviews:
    // its own "No human decision recorded." state, and a fresh,
    // unselected/empty form -- never A's attempted decision, reviewer ID,
    // rationale, or escalation reason, and A's decision was never
    // dispatched against B (`completeHumanReview` was called exactly once,
    // for A, and never again for B).
    await waitFor(() => {
      expect(screen.getByText(/no human decision recorded/i)).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: /review submission/i })).toBeInTheDocument();
    const radios = screen.getAllByRole("radio");
    for (const radio of radios) {
      expect(radio).not.toBeChecked();
    }
    expect(screen.getByLabelText(/reviewer id/i)).toHaveValue("");
    expect(screen.getByLabelText(/rationale/i)).toHaveValue("");
    expect(screen.queryByLabelText(/escalation reason/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/assessment a rationale/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/analyst-a/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/assessment a escalation reason/i)).not.toBeInTheDocument();
    expect(completeHumanReview).toHaveBeenCalledTimes(1);
  });
});
