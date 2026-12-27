import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { describe, expect, test, vi } from "vitest";

import { SUPPORTED_REVIEW_DECISIONS } from "../api/reviews";
import { REVIEW_DECISION_OPTIONS } from "../domain/reviewDecisions";
import {
  HumanReviewActionForm,
  type ConfirmedHumanReviewIntent,
  type HumanReviewActionFormProps,
  type ReviewSubmissionResolution,
} from "./HumanReviewActionForm";

const ASSESSMENT_ID = "11111111-1111-1111-1111-111111111111";

function renderForm(
  overrides: Partial<
    Pick<HumanReviewActionFormProps, "assessmentId" | "reviewedPacketId" | "submissionFeedback" | "resetKey">
  > = {},
) {
  const onConfirmedReview = vi.fn<
    (intent: ConfirmedHumanReviewIntent) => Promise<ReviewSubmissionResolution>
  >().mockResolvedValue("accepted");
  const utils = render(
    <HumanReviewActionForm
      assessmentId={overrides.assessmentId ?? ASSESSMENT_ID}
      reviewedPacketId={overrides.reviewedPacketId}
      submissionFeedback={overrides.submissionFeedback}
      resetKey={overrides.resetKey}
      onConfirmedReview={onConfirmedReview}
    />,
  );
  return { ...utils, onConfirmedReview };
}

describe("HumanReviewActionForm", () => {
  test("renders exactly three decision options, unchecked by default, with the expected accessible names", () => {
    renderForm();

    const approve = screen.getByRole("radio", { name: /approve assessment/i });
    const reject = screen.getByRole("radio", { name: /reject assessment/i });
    const escalate = screen.getByRole("radio", { name: /escalate assessment/i });

    expect(screen.getAllByRole("radio")).toHaveLength(3);
    expect(approve).not.toBeChecked();
    expect(reject).not.toBeChecked();
    expect(escalate).not.toBeChecked();
  });

  test("never renders a Modified or Pending decision option anywhere", () => {
    renderForm();

    expect(screen.queryByRole("radio", { name: /modified/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: /pending/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/modified/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/pending/i)).not.toBeInTheDocument();
  });

  test("renders the synthetic/research/non-operational disclosure", () => {
    renderForm();

    expect(screen.getByText(/synthetic data/i)).toBeInTheDocument();
    expect(screen.getByText(/research \/ capstone/i)).toBeInTheDocument();
    expect(screen.getByText(/non-operational/i)).toBeInTheDocument();
  });

  test("renders the reviewer-ID self-reported/not-authenticated disclosure", () => {
    renderForm();

    expect(screen.getByText(/self-reported; not authenticated or verified/i)).toBeInTheDocument();
  });

  test("submitting with no fields filled shows a decision validation error and does not advance to confirmation", async () => {
    const user = userEvent.setup();
    renderForm();

    await user.click(screen.getByRole("button", { name: /review submission/i }));

    expect(screen.getByText(/select a review decision/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /confirm review/i })).not.toBeInTheDocument();
  });

  test("submitting with a decision selected but an empty reviewer ID shows a validation error and does not advance", async () => {
    const user = userEvent.setup();
    renderForm();

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.click(screen.getByRole("button", { name: /review submission/i }));

    expect(screen.getByText(/enter a reviewer id/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /confirm review/i })).not.toBeInTheDocument();
  });

  test("submitting with decision and reviewer ID filled but an empty rationale shows only a rationale validation error and does not advance", async () => {
    const user = userEvent.setup();
    renderForm();

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.click(screen.getByRole("button", { name: /review submission/i }));

    expect(screen.getByText(/enter a rationale/i)).toBeInTheDocument();
    expect(screen.queryByText(/enter a reviewer id/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /confirm review/i })).not.toBeInTheDocument();
  });

  test("the escalation-reason field only appears when Escalate is selected, and submitting with it empty (while Escalated is selected) shows a validation error and does not advance", async () => {
    const user = userEvent.setup();
    renderForm();

    expect(screen.queryByLabelText(/escalation reason/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: /escalate assessment/i }));
    expect(screen.getByLabelText(/escalation reason/i)).toBeInTheDocument();

    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Needs a second opinion.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));

    expect(screen.getByText(/enter an escalation reason/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /confirm review/i })).not.toBeInTheDocument();
  });

  test("clicking Review submission alone does not call onConfirmedReview -- only Confirm review does, and exactly once", async () => {
    const user = userEvent.setup();
    const { onConfirmedReview } = renderForm();

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));

    expect(onConfirmedReview).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    expect(onConfirmedReview).toHaveBeenCalledTimes(1);
  });

  test("completing the Approve flow with no reviewedPacketId prop calls onConfirmedReview exactly once with the exact expected payload and no extra keys", async () => {
    const user = userEvent.setup();
    const { onConfirmedReview } = renderForm();

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    expect(onConfirmedReview).toHaveBeenCalledTimes(1);
    const payload = onConfirmedReview.mock.calls[0]?.[0] as ConfirmedHumanReviewIntent;
    expect(payload).toEqual({
      reviewer_id: "analyst-1",
      decision: "approved",
      rationale: "Consistent with known patterns.",
    });
    expect(payload).not.toHaveProperty("escalation_reason");
    expect(payload).not.toHaveProperty("reviewed_packet_id");
    expect(payload).not.toHaveProperty("revised_assessment");
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /confirm review/i })).not.toBeInTheDocument();
    });
  });

  test("completing the Reject flow with no reviewedPacketId prop calls onConfirmedReview exactly once with the exact expected payload and no extra keys", async () => {
    const user = userEvent.setup();
    const { onConfirmedReview } = renderForm();

    await user.click(screen.getByRole("radio", { name: /reject assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-5");
    await user.type(screen.getByLabelText(/rationale/i), "Contradicted by corroborating evidence.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    expect(onConfirmedReview).toHaveBeenCalledTimes(1);
    const payload = onConfirmedReview.mock.calls[0]?.[0] as ConfirmedHumanReviewIntent;
    expect(payload).toEqual({
      reviewer_id: "analyst-5",
      decision: "rejected",
      rationale: "Contradicted by corroborating evidence.",
    });
    expect(payload).not.toHaveProperty("escalation_reason");
    expect(payload).not.toHaveProperty("reviewed_packet_id");
    expect(payload).not.toHaveProperty("revised_assessment");
    expect(payload).not.toHaveProperty("modified");
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /confirm review/i })).not.toBeInTheDocument();
    });
  });

  test("completing the Escalate flow with no reviewedPacketId prop calls onConfirmedReview exactly once with the exact expected payload (including escalation_reason) and no extra keys", async () => {
    const user = userEvent.setup();
    const { onConfirmedReview } = renderForm();

    await user.click(screen.getByRole("radio", { name: /escalate assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-6");
    await user.type(screen.getByLabelText(/rationale/i), "Ambiguous corroboration.");
    await user.type(screen.getByLabelText(/escalation reason/i), "Requires senior analyst input.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    expect(onConfirmedReview).toHaveBeenCalledTimes(1);
    const payload = onConfirmedReview.mock.calls[0]?.[0] as ConfirmedHumanReviewIntent;
    expect(payload).toEqual({
      reviewer_id: "analyst-6",
      decision: "escalated",
      rationale: "Ambiguous corroboration.",
      escalation_reason: "Requires senior analyst input.",
    });
    expect(payload).not.toHaveProperty("reviewed_packet_id");
    expect(payload).not.toHaveProperty("revised_assessment");
    expect(payload).not.toHaveProperty("modified");
  });

  test("switching from Escalate to Approve clears a previously entered escalation reason, and the Approved payload never includes an escalation_reason key", async () => {
    const user = userEvent.setup();
    const { onConfirmedReview } = renderForm();

    await user.click(screen.getByRole("radio", { name: /escalate assessment/i }));
    await user.type(screen.getByLabelText(/escalation reason/i), "Ambiguous evidence set.");

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    expect(screen.queryByLabelText(/escalation reason/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: /escalate assessment/i }));
    expect(screen.getByLabelText(/escalation reason/i)).toHaveValue("");

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-3");
    await user.type(screen.getByLabelText(/rationale/i), "Matches known baseline.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    expect(onConfirmedReview).toHaveBeenCalledTimes(1);
    const payload = onConfirmedReview.mock.calls[0]?.[0] as ConfirmedHumanReviewIntent;
    expect(payload).not.toHaveProperty("escalation_reason");
  });

  test("the confirmation phase displays the exact entered assessment ID, decision label, reviewer ID, rationale, and escalation reason verbatim", async () => {
    const user = userEvent.setup();
    renderForm({ assessmentId: "22222222-2222-2222-2222-222222222222" });

    await user.click(screen.getByRole("radio", { name: /escalate assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-99");
    await user.type(screen.getByLabelText(/rationale/i), "Needs a second opinion.");
    await user.type(screen.getByLabelText(/escalation reason/i), "Ambiguous evidence set.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));

    expect(screen.getByText("22222222-2222-2222-2222-222222222222")).toBeInTheDocument();
    expect(screen.getByText("Escalate assessment")).toBeInTheDocument();
    expect(screen.getByText("analyst-99")).toBeInTheDocument();
    expect(screen.getByText("Needs a second opinion.")).toBeInTheDocument();
    expect(screen.getByText("Ambiguous evidence set.")).toBeInTheDocument();
  });

  test("clicking Edit review returns to the editing phase with previously entered values retained and does not call onConfirmedReview", async () => {
    const user = userEvent.setup();
    const { onConfirmedReview } = renderForm();

    await user.click(screen.getByRole("radio", { name: /reject assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-2");
    await user.type(screen.getByLabelText(/rationale/i), "Does not match known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));

    await user.click(screen.getByRole("button", { name: /edit review/i }));

    expect(screen.getByRole("radio", { name: /reject assessment/i })).toBeChecked();
    expect(screen.getByLabelText(/reviewer id/i)).toHaveValue("analyst-2");
    expect(screen.getByLabelText(/rationale/i)).toHaveValue("Does not match known patterns.");
    expect(onConfirmedReview).not.toHaveBeenCalled();
  });

  test("when reviewedPacketId is supplied, a completed confirmation's payload includes reviewed_packet_id with that exact value", async () => {
    const user = userEvent.setup();
    const packetId = "77777777-8888-0000-0000-000000000001";
    const { onConfirmedReview } = renderForm({ reviewedPacketId: packetId });

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    expect(onConfirmedReview).toHaveBeenCalledTimes(1);
    const payload = onConfirmedReview.mock.calls[0]?.[0] as ConfirmedHumanReviewIntent;
    expect(payload.reviewed_packet_id).toBe(packetId);
  });

  test("a hostile-looking rationale string renders as literal text in the confirmation summary, never as markup", async () => {
    const user = userEvent.setup();
    const hostileText = "<script>alert(1)</script>";
    const { container } = renderForm();

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), hostileText);
    await user.click(screen.getByRole("button", { name: /review submission/i }));

    expect(screen.getByText(hostileText)).toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();
  });

  test("a full pass using userEvent's standard click/type interaction model (not itself a keyboard-traversal proof -- see the dedicated Tab-traversal test below) completes the Approve flow successfully", async () => {
    const user = userEvent.setup();
    const { onConfirmedReview } = renderForm();

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    expect(onConfirmedReview).toHaveBeenCalledTimes(1);
    await waitFor(() => {
      expect(screen.getByText(/review intent confirmed/i)).toBeInTheDocument();
    });
  });

  test("Task 10F.2: a genuine Tab-driven keyboard traversal reaches the decision radios, reviewer ID, and rationale in native DOM order, and each control is then operable without a mouse click", async () => {
    const user = userEvent.setup();
    const { onConfirmedReview } = renderForm();

    // Tab from document body reaches the first decision radio first (native
    // DOM order: fieldset/legend, then the three radios, before the
    // reviewer-ID input).
    await user.tab();
    expect(screen.getByRole("radio", { name: /approve assessment/i })).toHaveFocus();

    // Arrow-key traversal within a native radio group (not Tab) moves
    // focus AND selection together -- this is the browser-native way a
    // keyboard-only user operates a radio group, so this is what a
    // genuine keyboard-traversal test must exercise rather than a click.
    await user.keyboard("[ArrowDown]");
    expect(screen.getByRole("radio", { name: /reject assessment/i })).toHaveFocus();
    expect(screen.getByRole("radio", { name: /reject assessment/i })).toBeChecked();

    await user.keyboard("[ArrowDown]");
    expect(screen.getByRole("radio", { name: /escalate assessment/i })).toHaveFocus();
    expect(screen.getByRole("radio", { name: /escalate assessment/i })).toBeChecked();

    // Continue tabbing forward: escalation reason appears (Escalate is
    // selected), so the native order is reviewer ID, rationale, then
    // escalation reason.
    await user.tab();
    expect(screen.getByLabelText(/reviewer id/i)).toHaveFocus();
    await user.keyboard("analyst-7");

    await user.tab();
    expect(screen.getByLabelText(/rationale/i)).toHaveFocus();
    await user.keyboard("Needs a second opinion.");

    await user.tab();
    expect(screen.getByLabelText(/escalation reason/i)).toHaveFocus();
    await user.keyboard("Requires senior analyst input.");

    // The submission button is reachable and operable via keyboard
    // Enter/Space (userEvent.click on a focused native button element is
    // itself keyboard-equivalent activation) -- no mouse click is used for
    // any step of this traversal.
    await user.tab();
    expect(screen.getByRole("button", { name: /review submission/i })).toHaveFocus();
    await user.keyboard("{Enter}");

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /confirm review/i })).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: /confirm review/i })).toBeInTheDocument();
    expect(onConfirmedReview).not.toHaveBeenCalled();
  });

  test("the initial editing-phase render has no detectable automated accessibility violations", async () => {
    const { container } = renderForm();

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  test("the confirmation-phase render has no detectable automated accessibility violations", async () => {
    const user = userEvent.setup();
    const { container } = renderForm();

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });

  test("Confirm is disabled while the parent's promise is pending, shows a submitting status, calls onConfirmedReview exactly once, and transitions to confirmed once resolved", async () => {
    const user = userEvent.setup();
    let resolve: (value: ReviewSubmissionResolution) => void = () => {};
    const pending = new Promise<ReviewSubmissionResolution>((res) => {
      resolve = res;
    });
    const onConfirmedReview = vi
      .fn<(intent: ConfirmedHumanReviewIntent) => Promise<ReviewSubmissionResolution>>()
      .mockReturnValue(pending);
    render(<HumanReviewActionForm assessmentId={ASSESSMENT_ID} onConfirmedReview={onConfirmedReview} />);

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    expect(onConfirmedReview).toHaveBeenCalledTimes(1);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /confirm review/i })).toBeDisabled();
    });
    expect(screen.getByRole("button", { name: /edit review/i })).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent(/submitting review/i);
    expect(screen.queryByText(/review intent confirmed/i)).not.toBeInTheDocument();

    resolve("accepted");

    await waitFor(() => {
      expect(screen.getByText(/review intent confirmed/i)).toBeInTheDocument();
    });
  });

  test("two rapid activations of Confirm review produce exactly one call to onConfirmedReview (double-submit protection)", async () => {
    const user = userEvent.setup();
    let resolve: (value: ReviewSubmissionResolution) => void = () => {};
    const pending = new Promise<ReviewSubmissionResolution>((res) => {
      resolve = res;
    });
    const onConfirmedReview = vi
      .fn<(intent: ConfirmedHumanReviewIntent) => Promise<ReviewSubmissionResolution>>()
      .mockReturnValue(pending);
    render(<HumanReviewActionForm assessmentId={ASSESSMENT_ID} onConfirmedReview={onConfirmedReview} />);

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));

    const confirmButton = screen.getByRole("button", { name: /confirm review/i });
    await user.click(confirmButton);
    // A second activation while the first is still in flight (the button is
    // now disabled, but the underlying re-entrancy ref is the load-bearing
    // guard, not just the disabled attribute) must still not invoke the
    // callback a second time.
    await user.click(confirmButton);

    expect(onConfirmedReview).toHaveBeenCalledTimes(1);

    resolve("accepted");
    await waitFor(() => {
      expect(screen.getByText(/review intent confirmed/i)).toBeInTheDocument();
    });
  });

  test("Task 10F.2: firing two synchronous native click events on Confirm review, before React has had any chance to re-render the disabled attribute, still produces exactly one onConfirmedReview call -- proving the re-entrancy ref guard itself, not merely the disabled-button behavior", async () => {
    const user = userEvent.setup();
    let resolve: (value: ReviewSubmissionResolution) => void = () => {};
    const pending = new Promise<ReviewSubmissionResolution>((res) => {
      resolve = res;
    });
    const onConfirmedReview = vi
      .fn<(intent: ConfirmedHumanReviewIntent) => Promise<ReviewSubmissionResolution>>()
      .mockReturnValue(pending);
    render(<HumanReviewActionForm assessmentId={ASSESSMENT_ID} onConfirmedReview={onConfirmedReview} />);

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));

    const confirmButton = screen.getByRole("button", { name: /confirm review/i });
    // `fireEvent.click` dispatches synchronously and is not awaited between
    // the two calls -- unlike `userEvent.click`, nothing here yields to
    // React's scheduler between the first and second click, so if the
    // production code relied solely on the `disabled` attribute (only
    // applied on the next render) both clicks would still reach the
    // handler. The synchronous `submissionInFlightRef` check inside
    // `handleConfirm` is what must be the thing preventing a second call.
    fireEvent.click(confirmButton);
    fireEvent.click(confirmButton);

    expect(onConfirmedReview).toHaveBeenCalledTimes(1);

    resolve("accepted");
    await waitFor(() => {
      expect(screen.getByText(/review intent confirmed/i)).toBeInTheDocument();
    });
  });

  test('when the parent resolves with "return-to-edit", the form returns to editing with previously entered values intact and does not show "Review intent confirmed."', async () => {
    const user = userEvent.setup();
    const onConfirmedReview = vi
      .fn<(intent: ConfirmedHumanReviewIntent) => Promise<ReviewSubmissionResolution>>()
      .mockResolvedValue("return-to-edit");
    render(<HumanReviewActionForm assessmentId={ASSESSMENT_ID} onConfirmedReview={onConfirmedReview} />);

    await user.click(screen.getByRole("radio", { name: /reject assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-2");
    await user.type(screen.getByLabelText(/rationale/i), "Does not match known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /record a review decision/i })).toBeInTheDocument();
    });
    expect(screen.getByRole("radio", { name: /reject assessment/i })).toBeChecked();
    expect(screen.getByLabelText(/reviewer id/i)).toHaveValue("analyst-2");
    expect(screen.getByLabelText(/rationale/i)).toHaveValue("Does not match known patterns.");
    expect(screen.queryByText(/review intent confirmed/i)).not.toBeInTheDocument();
  });

  test('a submissionFeedback prop with tone "error" renders in an accessible role="alert" element with the exact message text', () => {
    const message = "The review could not be recorded because the request was invalid.";
    renderForm({ submissionFeedback: { tone: "error", message } });

    expect(screen.getByRole("alert")).toHaveTextContent(message);
  });

  test("the submitting-phase render has no detectable automated accessibility violations", async () => {
    const user = userEvent.setup();
    let resolve: (value: ReviewSubmissionResolution) => void = () => {};
    const pending = new Promise<ReviewSubmissionResolution>((res) => {
      resolve = res;
    });
    const onConfirmedReview = vi
      .fn<(intent: ConfirmedHumanReviewIntent) => Promise<ReviewSubmissionResolution>>()
      .mockReturnValue(pending);
    const { container } = render(
      <HumanReviewActionForm assessmentId={ASSESSMENT_ID} onConfirmedReview={onConfirmedReview} />,
    );

    await user.click(screen.getByRole("radio", { name: /approve assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-1");
    await user.type(screen.getByLabelText(/rationale/i), "Consistent with known patterns.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));
    await user.click(screen.getByRole("button", { name: /confirm review/i }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /confirm review/i })).toBeDisabled();
    });

    const results = await axe(container);
    expect(results).toHaveNoViolations();

    resolve("accepted");
    await waitFor(() => {
      expect(screen.getByText(/review intent confirmed/i)).toBeInTheDocument();
    });
  });

  test("the rendered decision radios, the shared REVIEW_DECISION_OPTIONS, and reviews.ts's re-exported SUPPORTED_REVIEW_DECISIONS all describe exactly the same three-value decision set (Task 10F.2: single source of truth, not a hand-synced duplicate)", () => {
    renderForm();

    const renderedValues = screen
      .getAllByRole("radio")
      .map((radio) => (radio as HTMLInputElement).value);
    const sharedValues = REVIEW_DECISION_OPTIONS.map((option) => option.value);

    expect(new Set(renderedValues)).toEqual(new Set(sharedValues));
    expect(new Set(sharedValues)).toEqual(new Set(SUPPORTED_REVIEW_DECISIONS));
    expect(sharedValues).toHaveLength(3);
    expect(SUPPORTED_REVIEW_DECISIONS).toHaveLength(3);
  });

  test("changing the assessmentId prop resets decision, reviewer ID, rationale, escalation reason, and phase back to editing", async () => {
    const user = userEvent.setup();
    const onConfirmedReview = vi
      .fn<(intent: ConfirmedHumanReviewIntent) => Promise<ReviewSubmissionResolution>>()
      .mockResolvedValue("accepted");
    const { rerender } = render(
      <HumanReviewActionForm assessmentId={ASSESSMENT_ID} onConfirmedReview={onConfirmedReview} />,
    );

    await user.click(screen.getByRole("radio", { name: /escalate assessment/i }));
    await user.type(screen.getByLabelText(/reviewer id/i), "analyst-4");
    await user.type(screen.getByLabelText(/rationale/i), "Needs another look.");
    await user.type(screen.getByLabelText(/escalation reason/i), "Conflicting evidence.");
    await user.click(screen.getByRole("button", { name: /review submission/i }));

    expect(screen.getByRole("heading", { name: /confirm review/i })).toBeInTheDocument();

    rerender(
      <HumanReviewActionForm
        assessmentId="99999999-9999-9999-9999-999999999999"
        onConfirmedReview={onConfirmedReview}
      />,
    );

    expect(screen.getByRole("heading", { name: /record a review decision/i })).toBeInTheDocument();
    const radios = screen.getAllByRole("radio");
    for (const radio of radios) {
      expect(radio).not.toBeChecked();
    }
    expect(screen.getByLabelText(/reviewer id/i)).toHaveValue("");
    expect(screen.getByLabelText(/rationale/i)).toHaveValue("");
    expect(screen.queryByLabelText(/escalation reason/i)).not.toBeInTheDocument();
    expect(onConfirmedReview).not.toHaveBeenCalled();
  });
});
