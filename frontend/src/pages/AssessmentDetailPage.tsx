import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";

import type { HumanReview } from "../api/assessments";
import { getAssessment, isHumanReviewFinalized, listAssessmentReviews } from "../api/assessments";
import type { AuditEvent } from "../api/audit";
import { listAuditEvents } from "../api/audit";
import { ApiError } from "../api/client";
import type { HumanReviewPacket } from "../api/reviewPacket";
import { getReviewPacketForAssessment } from "../api/reviewPacket";
import { completeHumanReview } from "../api/reviews";
import { AuditTimeline } from "../components/AuditTimeline";
import { HumanDispositionSummary } from "../components/HumanDispositionSummary";
import {
  HumanReviewActionForm,
  type ConfirmedHumanReviewIntent,
  type ReviewSubmissionResolution,
} from "../components/HumanReviewActionForm";
import { FactCard } from "../components/FactCard";
import { ReviewPacketSection } from "../components/ReviewPacketSection";
import { SectionIndex } from "../components/SectionIndex";
import { RailContent } from "../components/RailContent";
import { SectionRail } from "../components/SectionRail";
import { RiskTierBadge } from "../components/RiskTierBadge";
import { ErrorState } from "../components/ErrorState";
import { useAsync } from "../hooks/useAsync";
import { getBaseDocumentTitle, useDocumentTitle } from "../hooks/useDocumentTitle";
import { useRouteEntrance } from "../hooks/useRouteEntrance";
import { SECTION_IDS, buildRailSections, indicesOf } from "../utils/detailSections";
import { formatCompactId, formatScore, formatTimestampUtc } from "../utils/format";
import { getReviewQueueState, type ReviewQueueState } from "../utils/queueView";

/**
 * Task 10E.6 -- bounded, safe-to-render copy for every mutation outcome.
 * Never derived from a raw backend error body/message (`ApiError.message`/
 * `.details` are never rendered here); these fixed strings are the only
 * mutation-related text this page ever shows the user.
 */
const CONFLICT_COPY: Readonly<Record<string, string>> = {
  assessment_already_finalized:
    "This assessment already has a final review recorded. Showing the current review state.",
  terminal_review_conflict:
    "Another review was already finalized for this assessment. Showing the current review state.",
  non_monotonic_review_timestamp:
    "Another review was recorded concurrently. Showing the current review state.",
};
const GENERIC_CONFLICT_COPY =
  "The review could not be recorded because of a conflicting update. Showing the current review state.";
const VALIDATION_COPY =
  "The review could not be recorded because the request was invalid. Check the entered values and try again.";
const AMBIGUOUS_NETWORK_COPY =
  "Submission status could not be confirmed: the network request did not complete. The review may or may not have been recorded.";
const SERVER_AMBIGUOUS_COPY =
  "Submission status could not be confirmed: the server returned an unexpected error. The review may or may not have been recorded.";
// Task 10F.1: a non-`ApiError` exception escaping `completeHumanReview` after
// dispatch began must never be read as proof the server did not commit --
// only a genuine `ApiError` (handled below) can prove that. Same kind of
// ambiguous outcome as the two copies above, just worded for "the thrown
// value wasn't even the typed shape this page expects".
const UNEXPECTED_ERROR_AMBIGUOUS_COPY =
  "Submission status could not be confirmed: an unexpected error occurred. The review may or may not have been recorded.";
const SUCCESS_REFRESH_INCOMPLETE_COPY =
  "The review was accepted by the server, but the current review state could not be refreshed. Refresh before submitting another review.";
const AUTHORITATIVE_REFRESH_ERROR_COPY =
  "The current review state still could not be refreshed. Try again.";

/**
 * Task 10E.6's mutation-lifecycle state machine. `notice` is always one of
 * the fixed, bounded copy constants above (or `null`) -- never raw backend
 * text.
 */
type MutationPhase =
  | "idle"
  | "submitting"
  | "refreshing-after-success"
  | "success-refresh-incomplete"
  | "conflict-refreshing"
  | "validation-error"
  | "ambiguous-outcome"
  | "server-ambiguous"
  | "unexpected-error-ambiguous"
  | "authoritative-refresh-error";

interface MutationState {
  phase: MutationPhase;
  /** Bounded, safe-to-render copy; null when there is nothing to show. Never
   * derived from a raw backend error body/message. */
  notice: string | null;
}

/** Phases in which `mutation.notice` should be announced with `role="alert"`
 * rather than `role="status"` -- error/conflict/locked states, versus the
 * brief informational "refreshing-after-success" phase. */
const ALERT_MUTATION_PHASES: ReadonlySet<MutationPhase> = new Set([
  "success-refresh-incomplete",
  "conflict-refreshing",
  "ambiguous-outcome",
  "server-ambiguous",
  "unexpected-error-ambiguous",
  "authoritative-refresh-error",
  "validation-error",
]);

/** `mutation.phase` values in which `HumanReviewActionForm` may still be
 * rendered (subject to the effective latest review also being non-null and
 * non-terminal) -- every locked/ambiguous phase excludes it until a manual
 * or automatic authoritative refresh resolves it back to "idle". */
const FORM_ELIGIBLE_MUTATION_PHASES: ReadonlySet<MutationPhase> = new Set([
  "idle",
  "submitting",
  "refreshing-after-success",
  "validation-error",
]);

/** `mutation.phase` values in which the manual, GET-only "Refresh review
 * state" action is offered as the way out of a locked mutation state. */
const MANUAL_REFRESH_MUTATION_PHASES: ReadonlySet<MutationPhase> = new Set([
  "success-refresh-incomplete",
  "ambiguous-outcome",
  "server-ambiguous",
  "unexpected-error-ambiguous",
  "authoritative-refresh-error",
]);

/**
 * The assessment detail page (Tasks 10C/10D). Composes a bounded `GET`
 * request DAG: `GET /api/v1/assessments/{id}` (the gate) then, only once
 * that succeeds, three independent parallel requests --
 * `GET /api/v1/assessments/{id}/reviews`, `GET /api/v1/assessments/{id}/
 * audit-events`, and `GET /api/v1/assessments/{id}/review-packet` -- rather
 * than the single call the task brief would ideally prefer, because
 * `AssessmentSummaryResponse`/`AssessmentDetailResponse.review_status`/
 * `human_approved` are structurally frozen (`"pending"`/`false` forever,
 * see `backend/app/schemas/assessment.py`) and can never be used as the
 * genuine current human disposition -- that is derived only from the
 * *latest* element of the `/reviews` array.
 *
 * Sequencing: `GET /assessments/{id}/reviews` and `GET /assessments/{id}/
 * audit-events` both return `[]` even for a nonexistent `assessment_id` --
 * neither 404s -- so `fetchReviews`/`fetchAuditEvents` below never call the
 * network until `assessmentResult.status === "success"`. This means a
 * genuine not-found assessment never triggers either request at all, and
 * no unsequenced parallel fetch can transiently render "No human decision
 * recorded." (or an empty audit history) before a genuine not-found
 * resolves. `GET /assessments/{id}/review-packet` DOES 404 for an
 * assessment that exists but has no packet built yet (a legitimate,
 * expected state, not a failure -- see `fetchReviewPacket` below and
 * `api/reviewPacket.ts`'s own docstring); it is still gated the same way,
 * so it is never issued against an assessment id that has not itself been
 * confirmed to exist.
 *
 * Each of the three secondary requests is independently bounded: one
 * section's own loading/error/absence state never blanks any other
 * section (Machine Assessment, Human Review, Review Packet Composition,
 * Provenance, and Assessment Audit History all render from their own,
 * separately-tracked `useAsync` result).
 */
export function AssessmentDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id ?? "";
  useDocumentTitle(`Assessment ${id.slice(0, 8)} | ${getBaseDocumentTitle()}`);

  const fetchAssessment = useCallback((signal: AbortSignal) => getAssessment(id, signal), [id]);
  const assessmentResult = useAsync(fetchAssessment, [id]);

  const fetchReviews = useCallback(
    (signal: AbortSignal) => {
      if (assessmentResult.status !== "success") {
        // The assessment's existence has not (yet, or ever) been
        // confirmed -- never issue the reviews request in that case.
        // Deliberately never resolves (rather than `Promise.resolve([])`):
        // resolving here would record a premature "success" reviews state
        // that persists, stale, into the render where
        // `assessmentResult.status` first flips to "success" -- transiently
        // rendering "No human decision recorded." before the real reviews
        // fetch (below) has even started. Staying "loading" until the real
        // fetch begins keeps that render truthful.
        return new Promise<HumanReview[]>(() => {});
      }
      return listAssessmentReviews(id, signal);
    },
    [assessmentResult.status, id],
  );
  const reviewsResult = useAsync(fetchReviews, [id, assessmentResult.status]);

  const fetchAuditEvents = useCallback(
    (signal: AbortSignal) => {
      if (assessmentResult.status !== "success") {
        // Mirrors `fetchReviews` above: the assessment's existence has not
        // (yet, or ever) been confirmed -- never issue the audit-events
        // request in that case. Deliberately never resolves, for the same
        // reason `fetchReviews` never resolves here: resolving would record
        // a premature "success" audit-events state that persists, stale,
        // into the render where `assessmentResult.status` first flips to
        // "success".
        return new Promise<AuditEvent[]>(() => {});
      }
      return listAuditEvents(id, signal);
    },
    [assessmentResult.status, id],
  );
  const auditResult = useAsync(fetchAuditEvents, [id, assessmentResult.status]);

  const fetchReviewPacket = useCallback(
    (signal: AbortSignal) => {
      if (assessmentResult.status !== "success") {
        // Mirrors `fetchReviews`/`fetchAuditEvents` above -- gates the
        // review-packet request on the assessment's confirmed existence.
        // Unlike those two routes, this one DOES 404 (`record_not_found`)
        // for an assessment that exists but has no packet built yet -- a
        // legitimate, expected state (see `api/reviewPacket.ts`), not a
        // failure. Gating still avoids ever issuing this request against
        // an assessment id that has not itself been confirmed to exist.
        return new Promise<HumanReviewPacket>(() => {});
      }
      return getReviewPacketForAssessment(id, signal);
    },
    [assessmentResult.status, id],
  );
  const packetResult = useAsync(fetchReviewPacket, [id, assessmentResult.status]);

  // Task 10E.6: `useAsync`'s own `refetch()` cannot be awaited, and on a
  // refetch failure it replaces `data` with `null` -- using it directly for
  // the post-mutation reviews refresh would risk transiently rendering "No
  // human decision recorded." (or re-opening the form) on a refresh
  // failure, which must never happen: the authoritative reviews state must
  // never regress to "unknown" looking like "no review exists". This
  // override is the authoritative post-mutation reviews source instead;
  // `reviewsResult.refetch()` is never called anywhere in the mutation
  // handling code path below.
  const [reviewsOverride, setReviewsOverride] = useState<HumanReview[] | null>(null);
  const [mutation, setMutation] = useState<MutationState>({ phase: "idle", notice: null });

  const effectiveReviews =
    reviewsOverride ?? (reviewsResult.status === "success" ? reviewsResult.data : null);

  const latestReview =
    effectiveReviews !== null && effectiveReviews.length > 0
      ? (effectiveReviews[effectiveReviews.length - 1] ?? null)
      : null;

  // The human-review state shown on the fact card comes only from the reviews route (the same
  // source as the queue's Review column and the disposition block below), never from the frozen
  // review_status / human_approved fields.
  let reviewState: ReviewQueueState;
  if (effectiveReviews !== null) {
    reviewState = getReviewQueueState(latestReview?.decision ?? null);
  } else if (reviewsResult.status === "error") {
    reviewState = "unavailable";
  } else {
    reviewState = "loading";
  }
  const hasPacket = packetResult.status === "success" && packetResult.data !== null;
  const railSections = useMemo(() => buildRailSections(hasPacket), [hasPacket]);
  const sectionIndices = useMemo(() => indicesOf(railSections), [railSections]);
  const layoutRef = useRef<HTMLDivElement>(null);
  useRouteEntrance(
    layoutRef,
    ".factsheet, .detail-content .page-section",
    assessmentResult.status === "success" && assessmentResult.data !== null,
  );

  // A route-param change to a different assessment must never leak a
  // previous assessment's lock/notice state. This is react.dev's own
  // documented "resetting all state when a prop changes" pattern
  // (https://react.dev/learn/you-might-not-need-an-effect#resetting-all-
  // state-when-a-prop-changes) -- `id` is derived from the route param, not
  // a value this component itself owns, so a `key`-based remount of the
  // whole page is not the mechanism here. `eslint-plugin-react-hooks`'s
  // `set-state-in-effect` rule flags this exact, officially-endorsed shape;
  // this is a known heuristic false positive for this pattern, not a
  // derived-state anti-pattern the rule is meant to catch -- mirrors
  // `frontend/src/hooks/useAsync.ts`'s and `HumanReviewActionForm.tsx`'s
  // own identical, already-reviewed suppression of this same rule.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setMutation({ phase: "idle", notice: null });
    setReviewsOverride(null);
  }, [id]);

  const refreshAuthoritativeReviews = useCallback(async (): Promise<HumanReview[] | null> => {
    try {
      const reviews = await listAssessmentReviews(id);
      setReviewsOverride(reviews);
      return reviews;
    } catch {
      return null;
    }
  }, [id]);

  const handleConfirmedReview = useCallback(
    async (intent: ConfirmedHumanReviewIntent): Promise<ReviewSubmissionResolution> => {
      if (mutation.phase !== "idle" && mutation.phase !== "validation-error") {
        // Defense in depth against a re-entrant call; the form's own
        // ref/phase guard should already prevent this.
        return "accepted";
      }
      setMutation({ phase: "submitting", notice: null });
      let response: HumanReview;
      try {
        response = await completeHumanReview(id, {
          reviewer_id: intent.reviewer_id,
          decision: intent.decision,
          rationale: intent.rationale,
          escalation_reason: intent.escalation_reason,
          reviewed_packet_id: intent.reviewed_packet_id,
        });
      } catch (error) {
        const apiError = error instanceof ApiError ? error : null;
        // Task 10F.1: `completeHumanReview`/`apiFetch` are expected to only
        // ever throw a typed `ApiError` once dispatch begins, but this
        // catch-all must not silently assume that invariant always holds --
        // a non-`ApiError` exception here can NEVER prove the mutation was
        // not applied (unlike a genuine 422, handled below, which is
        // itself the proof of non-application). Fail closed: treat exactly
        // like the network/5xx ambiguous-outcome branches below, never like
        // "validation-error" (which would wrongly imply nothing changed and
        // invite an immediate, unlocked resubmission).
        if (apiError === null) {
          setMutation({
            phase: "unexpected-error-ambiguous",
            notice: UNEXPECTED_ERROR_AMBIGUOUS_COPY,
          });
          return "accepted";
        }
        // 409 family -- automatic authoritative refresh, bounded conflict copy.
        if (apiError.status === 409) {
          const conflictMessage = CONFLICT_COPY[apiError.code ?? ""] ?? GENERIC_CONFLICT_COPY;
          setMutation({ phase: "conflict-refreshing", notice: conflictMessage });
          auditResult.refetch();
          packetResult.refetch();
          const refreshed = await refreshAuthoritativeReviews();
          setMutation(
            refreshed !== null
              ? { phase: "idle", notice: conflictMessage }
              : { phase: "success-refresh-incomplete", notice: SUCCESS_REFRESH_INCOMPLETE_COPY },
          );
          return "accepted";
        }
        // Ambiguous: no HTTP response was ever received.
        if (apiError.status === null) {
          setMutation({ phase: "ambiguous-outcome", notice: AMBIGUOUS_NETWORK_COPY });
          return "accepted";
        }
        // Conservative: treat any 5xx the same as network ambiguity -- a
        // definite response does not prove the mutation was NOT applied.
        if (apiError.status >= 500) {
          setMutation({ phase: "server-ambiguous", notice: SERVER_AMBIGUOUS_COPY });
          return "accepted";
        }
        // Every other definite response (422, or any other non-409/non-5xx
        // 4xx) is a genuine, bounded rejection: no state changed, return the
        // form to editing.
        setMutation({ phase: "validation-error", notice: VALIDATION_COPY });
        return "return-to-edit";
      }

      void response; // never treated as authoritative -- refresh below instead.
      setMutation({ phase: "refreshing-after-success", notice: null });
      auditResult.refetch();
      packetResult.refetch();
      const refreshed = await refreshAuthoritativeReviews();
      setMutation(
        refreshed !== null
          ? { phase: "idle", notice: null }
          : { phase: "success-refresh-incomplete", notice: SUCCESS_REFRESH_INCOMPLETE_COPY },
      );
      return "accepted";
    },
    [mutation.phase, id, auditResult, packetResult, refreshAuthoritativeReviews],
  );

  const [manualRefreshInFlight, setManualRefreshInFlight] = useState(false);

  const handleManualAuthoritativeRefresh = useCallback(async () => {
    setManualRefreshInFlight(true);
    try {
      auditResult.refetch();
      packetResult.refetch();
      const refreshed = await refreshAuthoritativeReviews();
      setMutation(
        refreshed !== null
          ? { phase: "idle", notice: null }
          : { phase: "authoritative-refresh-error", notice: AUTHORITATIVE_REFRESH_ERROR_COPY },
      );
    } finally {
      setManualRefreshInFlight(false);
    }
  }, [auditResult, packetResult, refreshAuthoritativeReviews]);

  const notFoundHeading = "This assessment does not exist in this dataset.";

  return (
    <div className="detail-layout" ref={layoutRef}>
      {assessmentResult.status === "success" && assessmentResult.data !== null && (
        <RailContent>{() => <SectionRail sections={railSections} />}</RailContent>
      )}
      <div className="detail-content">
    <section aria-labelledby="detail-heading" className="assessment-detail">
      <p>
        <Link to="/">Back to assessment queue</Link>
      </p>
      <div className="assessment-detail__title-row">
        <h2 id="detail-heading" aria-label={id}>
          Assessment {formatCompactId(id)}
        </h2>
        {assessmentResult.status === "success" && assessmentResult.data !== null && (
          <>
            <RiskTierBadge tier={assessmentResult.data.risk_tier} />
            <span className="assessment-detail__score">
              Risk score: {formatScore(assessmentResult.data.risk_score)}
            </span>
          </>
        )}
      </div>
      <p className="assessment-detail__id">
        Assessment ID: <code>{id}</code>
      </p>

      <button
        type="button"
        className="refresh-button"
        onClick={() => {
          // A full page-level refresh is always able to clear a stuck
          // mutation lock/notice, in addition to the dedicated smaller
          // "Refresh review state" action below.
          setMutation({ phase: "idle", notice: null });
          setReviewsOverride(null);
          assessmentResult.refetch();
        }}
        disabled={assessmentResult.status === "loading"}
        aria-busy={assessmentResult.status === "loading"}
      >
        Refresh assessment detail
      </button>

      {assessmentResult.status === "loading" && (
        <p role="status" className="page-meta">
          Loading assessment&hellip;
        </p>
      )}

      {assessmentResult.status === "error" && assessmentResult.error !== null && (
        <ErrorState
          error={assessmentResult.error}
          heading={
            assessmentResult.error.code === "record_not_found"
              ? notFoundHeading
              : "Unable to load this assessment"
          }
        />
      )}

      {assessmentResult.status === "success" && assessmentResult.data !== null && (
        <>
          <FactCard assessment={assessmentResult.data} reviewState={reviewState} />

          <div id={SECTION_IDS.assessment} className="page-section">
            <h3>
              <SectionIndex value={sectionIndices.assessment} />
              Machine Assessment
            </h3>
            <p>
              <RiskTierBadge tier={assessmentResult.data.risk_tier} />
            </p>
            <p>Risk score: {formatScore(assessmentResult.data.risk_score)}</p>
            <p>
              Confidence: {formatScore(assessmentResult.data.confidence.score)} &mdash;{" "}
              {assessmentResult.data.confidence.basis}
            </p>
            <p>Uncertainty level: {assessmentResult.data.uncertainty.level}</p>
            {assessmentResult.data.uncertainty.lower_bound !== null &&
              assessmentResult.data.uncertainty.upper_bound !== null && (
                <p>
                  Uncertainty bounds: {formatScore(assessmentResult.data.uncertainty.lower_bound)} to{" "}
                  {formatScore(assessmentResult.data.uncertainty.upper_bound)}
                </p>
              )}
            <p>Uncertainty rationale: {assessmentResult.data.uncertainty.rationale}</p>
            <p>Deterministic assessment narrative: {assessmentResult.data.narrative}</p>
            {assessmentResult.data.information_gaps.length > 0 && (
              <>
                <p>Information gaps:</p>
                <ul>
                  {assessmentResult.data.information_gaps.map((gap, index) => (
                    // Array index is an acceptable key here: `information_gaps`
                    // is a short, order-stable list of caller-supplied text
                    // entries with no stable id of their own in the API
                    // response, and this list is never reordered/filtered.
                    <li key={index}>{gap}</li>
                  ))}
                </ul>
              </>
            )}
          </div>

          <div className="page-section">
            {packetResult.status === "loading" && (
              <p role="status" className="page-meta">
                Loading review packet composition&hellip;
              </p>
            )}
            {packetResult.status === "error" &&
              packetResult.error !== null &&
              (packetResult.error.code === "record_not_found" ? (
                <p role="status" className="page-meta">
                  No review packet has been built for this assessment yet.
                </p>
              ) : (
                <ErrorState error={packetResult.error} heading="Unable to load the review packet" />
              ))}
            {packetResult.status === "success" && packetResult.data !== null && (
              <ReviewPacketSection packet={packetResult.data} sectionIndices={sectionIndices} />
            )}
          </div>

          <div id={SECTION_IDS.provenance} className="page-section">
            <h3>
              <SectionIndex value={sectionIndices.provenance} />
              Provenance
            </h3>
            <p>Source system: {assessmentResult.data.provenance.source_system}</p>
            <p>Source id: {assessmentResult.data.provenance.source_id}</p>
            <p>
              Retrieved/ingested at:{" "}
              {formatTimestampUtc(assessmentResult.data.provenance.retrieved_or_ingested_at)}
            </p>
            {assessmentResult.data.provenance.transformation_chain.length > 0 && (
              <p>
                Transformation chain:{" "}
                {assessmentResult.data.provenance.transformation_chain.join(", ")}
              </p>
            )}
            <p>Origin type: {assessmentResult.data.provenance.origin_type}</p>
            {assessmentResult.data.provenance.generation_metadata !== null && (
              <>
                <p>
                  Generator: {assessmentResult.data.provenance.generation_metadata.generator_name} v
                  {assessmentResult.data.provenance.generation_metadata.generator_version}
                </p>
                <p>Seed: {assessmentResult.data.provenance.generation_metadata.seed}</p>
                <p>
                  Generated at:{" "}
                  {formatTimestampUtc(assessmentResult.data.provenance.generation_metadata.generated_at)}
                </p>
              </>
            )}
            {packetResult.status === "success" && packetResult.data !== null && (
              <p>
                Sourced from packet {formatCompactId(packetResult.data.packet_id)}, built{" "}
                {formatTimestampUtc(packetResult.data.created_at)}.
              </p>
            )}
          </div>

          <div id={SECTION_IDS.humanReview} className="page-section">
            <h3>
              <SectionIndex value={sectionIndices.humanReview} />
              Human Review
            </h3>
            {reviewsResult.status === "loading" && (
              <p role="status" className="page-meta">
                Loading human review history&hellip;
              </p>
            )}
            {reviewsResult.status === "error" && reviewsResult.error !== null && (
              <ErrorState error={reviewsResult.error} heading="Unable to load human review history" />
            )}
            {reviewsResult.status === "success" && <HumanDispositionSummary latestReview={latestReview} />}
            {reviewsResult.status === "success" &&
              latestReview !== null &&
              latestReview.decision === "escalated" && (
                <p className="page-meta">
                  This assessment has an escalated review disposition but is not finalized.
                </p>
              )}
            {mutation.notice !== null && (
              <p role={ALERT_MUTATION_PHASES.has(mutation.phase) ? "alert" : "status"} className="page-meta">
                {mutation.notice}
              </p>
            )}
            {effectiveReviews !== null &&
              !isHumanReviewFinalized(latestReview) &&
              FORM_ELIGIBLE_MUTATION_PHASES.has(mutation.phase) && (
                <HumanReviewActionForm
                  assessmentId={id}
                  reviewedPacketId={
                    packetResult.status === "success" && packetResult.data !== null
                      ? packetResult.data.packet_id
                      : undefined
                  }
                  resetKey={`${id}:${latestReview?.review_id ?? "none"}`}
                  submissionFeedback={
                    mutation.phase === "validation-error"
                      ? { tone: "error", message: mutation.notice ?? "" }
                      : null
                  }
                  onConfirmedReview={handleConfirmedReview}
                />
              )}
            {MANUAL_REFRESH_MUTATION_PHASES.has(mutation.phase) && (
              <button
                type="button"
                className="refresh-button"
                onClick={handleManualAuthoritativeRefresh}
                disabled={manualRefreshInFlight}
                aria-busy={manualRefreshInFlight}
              >
                Refresh review state
              </button>
            )}
          </div>

          <div id={SECTION_IDS.audit} className="page-section">
            <h3>
              <SectionIndex value={sectionIndices.audit} />
              Assessment Audit History
            </h3>
            {auditResult.status === "loading" && (
              <p role="status" className="page-meta">
                Loading audit history&hellip;
              </p>
            )}
            {auditResult.status === "error" && auditResult.error !== null && (
              <ErrorState error={auditResult.error} heading="Unable to load audit history" />
            )}
            {auditResult.status === "success" && auditResult.data !== null && (
              <AuditTimeline
                events={auditResult.data}
                headingLevel="h4"
                pendingLabel={
                  reviewState === "awaiting"
                    ? "Awaiting human review (no decision recorded yet)"
                    : null
                }
              />
            )}
          </div>

          <p className="page-meta">
            Generated {formatTimestampUtc(assessmentResult.data.generated_at)} &middot; Model version{" "}
            {assessmentResult.data.model_version}
          </p>
        </>
      )}
    </section>
      </div>
    </div>
  );
}
