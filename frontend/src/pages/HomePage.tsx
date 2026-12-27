import { useCallback, useMemo, useRef, useState } from "react";

import { listAssessments } from "../api/assessments";
import { AssessmentTable } from "../components/AssessmentTable";
import { ConnectionStatus } from "../components/ConnectionStatus";
import { NetworkDiscoveryLabel } from "../components/NetworkDiscoveryLabel";
import { ErrorState } from "../components/ErrorState";
import { QueueControls } from "../components/QueueControls";
import { QueueSummary } from "../components/QueueSummary";
import { useAsync } from "../hooks/useAsync";
import { getBaseDocumentTitle, useDocumentTitle } from "../hooks/useDocumentTitle";
import { useRouteEntrance } from "../hooks/useRouteEntrance";
import { useReviewStates } from "../hooks/useReviewStates";
import {
  DEFAULT_QUEUE_FILTERS,
  DEFAULT_QUEUE_SORT,
  getQueueView,
  type QueueFilters,
  type QueueSort,
} from "../utils/queueView";

/**
 * The assessment queue page (Task 10C). `HomePage`'s filename, route target
 * (`/`), and top-level heading text ("Operator dashboard" -- kept unchanged
 * from Task 10B so `App.test.tsx`, outside this task's file allowlist,
 * keeps passing unmodified) are unchanged; its content is replaced with a
 * `GET /api/v1/assessments`-backed queue table. Per-row disposition comes
 * from the latest item returned by the existing reviews route, capped at
 * 50 rows and six concurrent requests. Sorting and filtering are local;
 * assessment-list refresh remains manual and the dashboard does not poll.
 */
export function HomePage() {
  useDocumentTitle(`Assessment queue | ${getBaseDocumentTitle()}`);
  const fetchAssessments = useCallback((signal: AbortSignal) => listAssessments(signal), []);
  const { status, data, error, refetch } = useAsync(fetchAssessments, []);
  const assessmentIds = useMemo(() => data?.map((assessment) => assessment.assessment_id) ?? [], [data]);
  const reviewStates = useReviewStates(assessmentIds);
  const [filters, setFilters] = useState<QueueFilters>(DEFAULT_QUEUE_FILTERS);
  const [sort, setSort] = useState<QueueSort>(DEFAULT_QUEUE_SORT);
  const pageRef = useRef<HTMLElement>(null);
  const ready = status === "success" && data !== null && data.length > 0;
  useRouteEntrance(pageRef, ".counts-strip__group, .assessment-table tbody tr", ready);
  const visibleAssessments = useMemo(
    () => getQueueView(data ?? [], reviewStates, filters, sort),
    [data, filters, reviewStates, sort],
  );

  const changeSort = useCallback((key: QueueSort["key"]) => {
    setSort((current) =>
      current.key === key
        ? { key, direction: current.direction === "descending" ? "ascending" : "descending" }
        : { key, direction: "descending" },
    );
  }, []);

  return (
    <section ref={pageRef} className="home-page" aria-labelledby="home-heading">
      <h2 id="home-heading">Operator dashboard</h2>
      <p>
        This synthetic-data research dashboard lists stored assessments and lets a human record a
        review decision on each assessment page. It is non-operational; each decision applies only
        to synthetic research.
      </p>
      {status !== "error" && <ConnectionStatus />}
      <NetworkDiscoveryLabel />
      <p className="home-page__hint">
        Open an assessment, read the evidence, then record your decision on its page.
      </p>

      <div className="page-section">
        <button
          type="button"
          className="refresh-button"
          onClick={refetch}
          disabled={status === "loading"}
          aria-busy={status === "loading"}
        >
          Refresh assessment queue
        </button>

        {status === "loading" && (
          <p role="status" className="page-meta">
            Loading assessments&hellip;
          </p>
        )}

        {status === "error" && error !== null && (
          <ErrorState error={error} heading="Unable to load the assessment queue" />
        )}

        {status === "success" && data !== null && data.length === 0 && (
          <p role="status" className="page-meta">
            No assessments are currently available in this synthetic research dataset.
          </p>
        )}

        {status === "success" && data !== null && data.length > 0 && (
          <>
            <QueueSummary assessments={data} reviewStates={reviewStates} />
            <QueueControls
              filters={filters}
              totalCount={data.length}
              visibleCount={visibleAssessments.length}
              onFiltersChange={setFilters}
            />
            {visibleAssessments.length === 0 ? (
              <p role="status" className="page-meta">
                No assessments match these filters.
              </p>
            ) : (
              <AssessmentTable
                assessments={visibleAssessments}
                reviewStates={reviewStates}
                sort={sort}
                onSortChange={changeSort}
              />
            )}
          </>
        )}
      </div>
    </section>
  );
}
