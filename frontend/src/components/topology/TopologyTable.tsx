import {
  CATEGORY_LABELS,
  type DeviceRow,
  clipMaker,
  deviceName,
  describeFinding,
  typeLabel,
} from "../../utils/topology/assessment";
import { StatusBadge, TypeIcon } from "./Glyphs";

interface TopologyTableProps {
  rows: readonly DeviceRow[];
  selectedId: string | null;
  onSelect: (id: string) => void;
}

/** The accessible equivalent of the map: the same devices, types, statuses, and issue categories. */
export function TopologyTable({ rows, selectedId, onSelect }: TopologyTableProps) {
  if (rows.length === 0) {
    return (
      <p className="topo-none" role="status">
        No device matches the search and filters.
      </p>
    );
  }
  return (
    <div className="topo-table-wrap">
      <table className="assessment-table topo-table">
        <caption className="visually-hidden">
          Devices in this import with their inferred type, reported maker, status, and issue categories
        </caption>
        <thead>
          <tr>
            <th scope="col">Device</th>
            <th scope="col">Address</th>
            <th scope="col">Type (inferred)</th>
            <th scope="col">Made by (reported by Nmap)</th>
            <th scope="col">Status</th>
            <th scope="col">Issue categories</th>
            <th scope="col">Services</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const categories = [...new Set(row.assessment?.findings.map((f) => f.category) ?? [])];
            const maker = row.asset?.mac_vendor;
            return (
              <tr key={row.node.id} className={selectedId === row.node.id ? "is-selected" : undefined}>
                <td data-label="Device">
                  <button
                    type="button"
                    className="topo-row-btn"
                    aria-pressed={selectedId === row.node.id}
                    aria-label={`Open details for ${row.node.userLabel ? `your label, ${row.node.userLabel}, ` : ""}${deviceName(row)}`}
                    onClick={() => onSelect(row.node.id)}
                  >
                    {row.node.userLabel ? (
                      <><span className="topo-label-marker">your label</span>{" "}<bdi>{row.node.userLabel}</bdi></>
                    ) : deviceName(row)}
                  </button>
                  {row.node.userLabel && row.node.hostnames.length > 0 && <span className="topo-sub">{deviceName(row)}</span>}
                </td>
                <td data-label="Address">{row.node.address}</td>
                <td data-label="Type (inferred)">
                  <span className="topo-type">
                    <TypeIcon type={row.node.type} size={16} />
                    {row.node.type === "unknown" && maker ? (
                      <span className="topo-maker-clue" title="as reported by Nmap">
                        Unknown device, made by <bdi>{clipMaker(maker)}</bdi>
                      </span>
                    ) : (
                      typeLabel(row.node.type)
                    )}
                  </span>
                </td>
                <td data-label="Made by (reported by Nmap)" className="topo-maker">
                  {maker ? <bdi>{clipMaker(maker)}</bdi> : "none reported"}
                </td>
                <td data-label="Status">
                  <StatusBadge status={row.node.status} />
                </td>
                <td data-label="Issue categories">
                  {categories.length === 0 ? (
                    <span className="topo-none">none</span>
                  ) : (
                    <ul className="topo-catlist">
                      {categories.map((category) => {
                        const details = (row.assessment?.findings ?? [])
                          .filter((finding) => finding.category === category)
                          .flatMap(describeFinding);
                        return (
                          <li key={category}>
                            {CATEGORY_LABELS[category]}
                            {details.length > 0 && (
                              <span className="topo-sub">{details.join("; ")}</span>
                            )}
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </td>
                <td data-label="Services">{row.services.length}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
