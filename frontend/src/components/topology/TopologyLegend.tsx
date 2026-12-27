import {
  type DeviceRow,
  STATUS_LABELS,
  STATUS_MEANINGS,
  STATUS_ORDER,
  TYPE_LABELS,
  countByStatus,
} from "../../utils/topology/assessment";
import { StatusBadge, StatusMark, TypeIcon } from "./Glyphs";

/** How many devices have each status. The numbers are for the devices currently listed. */
export function StatusCounts({ rows }: { rows: readonly DeviceRow[] }) {
  const counts = countByStatus(rows);
  return (
    <ul className="topo-counts" aria-label="Devices by status">
      {STATUS_ORDER.map((status) => (
        <li key={status} className="topo-count">
          <StatusMark status={status} size={18} />
          <span className="topo-count__n">{counts[status]}</span>
          <span className="topo-count__l">{STATUS_LABELS[status]}</span>
        </li>
      ))}
    </ul>
  );
}

/** What the shapes, icons, and lines mean. Types are inferred; statuses are machine assessments. */
export function TopologyLegend() {
  return (
    <details className="topo-legend">
      <summary>Legend</summary>
      <div className="topo-legend__cols">
        <div>
          <h4>Status (machine assessment, not reviewed)</h4>
          <ul>
            {STATUS_ORDER.map((status) => (
              <li key={status}>
                <StatusBadge status={status} /> <span className="topo-note">{STATUS_MEANINGS[status]}</span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h4>Device type (inferred from what the scan recorded)</h4>
          <ul className="topo-legend__types">
            {Object.entries(TYPE_LABELS).map(([key, label]) => (
              <li key={key}>
                <span className="topo-type">
                  <TypeIcon type={key} />
                  {label}
                </span>
              </li>
            ))}
          </ul>
          <h4>Lines</h4>
          <ul>
            <li>
              <svg width="40" height="10" aria-hidden="true">
                <line className="topo-link" x1="0" y1="5" x2="40" y2="5" />
              </svg>{" "}
              Solid: a recorded traceroute passes between these two devices.
            </li>
            <li>
              <svg width="40" height="10" aria-hidden="true">
                <line className="topo-link topo-link--inferred" x1="0" y1="5" x2="40" y2="5" />
              </svg>{" "}
              Dashed: inferred from the shared subnet, not recorded.
            </li>
          </ul>
        </div>
      </div>
    </details>
  );
}
