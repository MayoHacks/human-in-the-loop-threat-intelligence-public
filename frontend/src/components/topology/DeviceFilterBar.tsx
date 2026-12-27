import {
  CATEGORY_LABELS,
  type DeviceFilters,
  type DeviceSort,
  NO_FILTERS,
  STATUS_LABELS,
  STATUS_ORDER,
  TYPE_LABELS,
} from "../../utils/topology/assessment";

interface DeviceFilterBarProps {
  filters: DeviceFilters;
  sort: DeviceSort;
  onFilters: (next: DeviceFilters) => void;
  onSort: (next: DeviceSort) => void;
  shown: number;
  total: number;
}

const SORTS: ReadonlyArray<[DeviceSort, string]> = [
  ["status", "Status, worst first"],
  ["name", "Name"],
  ["type", "Type"],
  ["address", "Address"],
  ["issues", "Most issue categories"],
];

/** Search, filters, and sort for the map and the table. The map dims what does not match; the table
 * lists only what does. Every control has a visible label. */
export function DeviceFilterBar({
  filters,
  sort,
  onFilters,
  onSort,
  shown,
  total,
}: DeviceFilterBarProps) {
  const set = (patch: Partial<DeviceFilters>) => onFilters({ ...filters, ...patch });
  const active = JSON.stringify(filters) !== JSON.stringify(NO_FILTERS);
  return (
    <form
      className="topo-filters"
      role="search"
      aria-label="Search and filter devices"
      onSubmit={(event) => event.preventDefault()}
    >
      <label className="topo-field topo-field--search">
        <span>Search</span>
        <input
          type="search"
          value={filters.search}
          placeholder="Name, address, service, or category"
          onChange={(event) => set({ search: event.target.value })}
        />
      </label>
      <label className="topo-field">
        <span>Type (inferred)</span>
        <select value={filters.type} onChange={(event) => set({ type: event.target.value })}>
          <option value="all">All types</option>
          {Object.entries(TYPE_LABELS).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label className="topo-field">
        <span>Status</span>
        <select value={filters.status} onChange={(event) => set({ status: event.target.value })}>
          <option value="all">All statuses</option>
          {STATUS_ORDER.map((status) => (
            <option key={status} value={status}>
              {STATUS_LABELS[status]}
            </option>
          ))}
        </select>
      </label>
      <label className="topo-field">
        <span>Issue category</span>
        <select value={filters.category} onChange={(event) => set({ category: event.target.value })}>
          <option value="all">All categories</option>
          {Object.entries(CATEGORY_LABELS).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label className="topo-field">
        <span>Sort</span>
        <select value={sort} onChange={(event) => onSort(event.target.value as DeviceSort)}>
          {SORTS.map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <div className="topo-filters__meta">
        <span role="status" aria-live="polite">
          {shown} of {total} devices
        </span>
        <button type="button" className="topo-textbtn" disabled={!active} onClick={() => onFilters(NO_FILTERS)}>
          Reset
        </button>
      </div>
    </form>
  );
}
