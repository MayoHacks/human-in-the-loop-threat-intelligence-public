import {
  DEFAULT_QUEUE_FILTERS,
  type QueueFilters,
} from "../utils/queueView";

export interface QueueControlsProps {
  filters: QueueFilters;
  totalCount: number;
  visibleCount: number;
  onFiltersChange: (filters: QueueFilters) => void;
}

export function QueueControls({
  filters,
  totalCount,
  visibleCount,
  onFiltersChange,
}: QueueControlsProps) {
  const assessmentLabel = totalCount === 1 ? "assessment" : "assessments";

  return (
    <div className="queue-controls">
      <div className="queue-controls__filters">
        <label htmlFor="queue-risk-filter">
          Risk tier
          <select
            id="queue-risk-filter"
            value={filters.riskTier}
            onChange={(event) =>
              onFiltersChange({ ...filters, riskTier: event.currentTarget.value as QueueFilters["riskTier"] })
            }
          >
            <option value="all">All tiers</option>
            <option value="low">Low</option>
            <option value="moderate">Moderate</option>
            <option value="high">High</option>
            <option value="critical">Critical</option>
          </select>
        </label>

        <label htmlFor="queue-review-filter">
          Review state
          <select
            id="queue-review-filter"
            value={filters.reviewState}
            onChange={(event) =>
              onFiltersChange({ ...filters, reviewState: event.currentTarget.value as QueueFilters["reviewState"] })
            }
          >
            <option value="all">All states</option>
            <option value="awaiting">Awaiting review</option>
            <option value="decided">Decided</option>
            <option value="escalated">Escalated</option>
          </select>
        </label>

        <button type="button" className="queue-controls__reset" onClick={() => onFiltersChange(DEFAULT_QUEUE_FILTERS)}>
          Reset
        </button>
      </div>

      <p className="queue-controls__count" aria-live="polite">
        Showing {visibleCount} of {totalCount} {assessmentLabel}
      </p>
    </div>
  );
}
