import { Link } from "react-router";

import { getNetworkMode, listNetworkImports, type NetworkImportSummary } from "../api/network";
import { isDataMode } from "../api/networkMode";
import { ErrorState } from "../components/ErrorState";
import { ExpandableList } from "../components/ExpandableList";
import { ScanPanel } from "../components/scan/ScanPanel";
import { useAsync } from "../hooks/useAsync";
import { useScanStatus } from "../hooks/useScanStatus";
import { getBaseDocumentTitle, useDocumentTitle } from "../hooks/useDocumentTitle";
import { formatTimestampLocal } from "../utils/format";
import { NotFoundPage } from "./NotFoundPage";

function sourceLabel(format: NetworkImportSummary["source_format"]): string {
  return format === "nmap_xml" ? "Nmap XML" : "CSV asset list";
}

function ImportsTable({ imports }: { imports: readonly NetworkImportSummary[] }) {
  return (
    <div className="assessment-table-wrapper">
      <table className="assessment-table">
        <caption className="visually-hidden">Local network imports, newest first</caption>
        <thead>
          <tr>
            <th scope="col">File</th>
            <th scope="col">Source</th>
            <th scope="col">Imported</th>
            <th scope="col">Hosts</th>
            <th scope="col">Services</th>
            <th scope="col">Links</th>
            <th scope="col">Map</th>
          </tr>
        </thead>
        <tbody>
          {imports.map((item) => (
            <tr key={item.import_id}>
              <td data-label="File">{item.source_file_name}</td>
              <td data-label="Source">{sourceLabel(item.source_format)}</td>
              <td data-label="Imported">{formatTimestampLocal(item.imported_at)}</td>
              <td data-label="Hosts">{item.host_count}</td>
              <td data-label="Services">{item.service_count}</td>
              <td data-label="Links">{item.link_count}</td>
              <td data-label="Map">
                <Link to={`/network/${item.import_id}`}>Open map and table</Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * The local network view's entry page (18E). It exists only when the discovery mode is `passive` or `active`:
 * with the mode `off` it renders the ordinary not-found page, because no topology page exists in
 * that mode (ADR-0018 amendment 2026-11-22). It lists the stored imports, or says plainly that
 * there are none and how to make one. Each import links to its map and table (18F); this page
 * shows no per-device data itself.
 */
export function NetworkPage() {
  useDocumentTitle(`Local network | ${getBaseDocumentTitle()}`);
  const mode = useAsync((signal) => getNetworkMode(signal), []);
  const showImports = mode.status === "success" && isDataMode(mode.data?.mode);
  // A scan that saves an import while this page is open changes this key, so the list is read
  // again and shows the new import without a reload.
  const { job } = useScanStatus();
  const savedScan =
    job !== null && (job.state === "done" || job.state === "imported_not_assessed")
      ? job.scan_id
      : null;
  const imports = useAsync(
    (signal) => (showImports ? listNetworkImports(signal) : Promise.resolve([])),
    [showImports, savedScan],
  );

  if (mode.status === "loading") {
    return <p role="status">Checking network discovery mode&hellip;</p>;
  }
  if (mode.status === "error" && mode.error !== null) {
    return <ErrorState error={mode.error} />;
  }
  if (!isDataMode(mode.data?.mode)) {
    return <NotFoundPage />;
  }

  return (
    <section className="network-page" aria-labelledby="network-heading">
      <p>
        <Link to="/">Back to the dashboard</Link>
      </p>
      <h2 id="network-heading">Local network</h2>
      <p>
        Imports of your own network, read from files you provided.{" "}
        {mode.data?.mode === "active"
          ? "You can also start and confirm a scan below."
          : "Nothing is scanned by this dashboard."}{" "}
        Imported data stays on this machine.
      </p>

      <ScanPanel mode={mode.data?.mode ?? "off"} />

      {imports.status === "loading" && <p role="status">Loading imports&hellip;</p>}
      {imports.status === "error" && imports.error !== null && <ErrorState error={imports.error} />}
      {imports.status === "success" && imports.data !== null && imports.data.length === 0 && (
        <div className="network-empty" role="status">
          <p className="network-empty__title">No imports yet</p>
          <p>
            Run a scan with your own tool, then import the file with{" "}
            <code>import_network_observations.py</code> (Nmap XML) or{" "}
            <code>import_asset_list.py</code> (a CSV list). The import needs{" "}
            <code>NETWORK_DISCOVERY_MODE=passive</code> and your ownership attestation. See{" "}
            <code>docs/local-network-data.md</code>.
          </p>
        </div>
      )}
      {imports.status === "success" && imports.data !== null && imports.data.length > 0 && (
        <>
          <ExpandableList name="network-imports" noun="files" items={imports.data}>
            {(shown) => <ImportsTable imports={shown} />}
          </ExpandableList>
          <p className="network-note">
            Each import opens as a map and an equivalent table, with an assessment if one was saved.
          </p>
        </>
      )}
    </section>
  );
}
