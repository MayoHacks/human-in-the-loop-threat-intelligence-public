import { Link } from "react-router";
import { failureMessage, isScanActive, type ScanJob, type ScanTask } from "../../api/networkScan";

const TASK_WORDS: Record<ScanTask, string> = {
  discovering_hosts: "Looking for devices", resolving_names: "Looking up names",
  scanning_ports: "Checking ports", detecting_services: "Identifying services", tracing_routes: "Tracing routes",
};
export function ScanProgress({ job, onCancel, cancelling = false, alreadySaving = false }: {
  job: ScanJob; onCancel: () => void; cancelling?: boolean; alreadySaving?: boolean;
}) {
  if (!isScanActive(job)) {
    return <div className="scan-outcome" role="status">
      {job.state === "done" ? <p>Scan finished. {job.import_id !== null && <Link to={`/network/${encodeURIComponent(job.import_id)}`}>Open the map</Link>}</p>
        : job.state === "imported_not_assessed" ? <p>The scan was saved but its assessment did not finish. You can run the assessment later. {job.import_id !== null && <Link to={`/network/${encodeURIComponent(job.import_id)}`}>Open the map</Link>}</p>
          : <>
            <p>The scan did not finish and nothing was saved.</p>
            {job.state === "failed" && failureMessage(job) !== null && <p>{failureMessage(job)}</p>}
          </>}
    </div>;
  }
  return <section className="scan-progress" aria-label="Scan progress">
    <p>{job.state === "running" ? "Scanning" : job.state === "importing" ? "Saving the result" : "Assessing"}</p>
    <progress aria-label="Overall scan progress" />
    <p>Elapsed: {Math.floor(job.elapsed_seconds)} seconds</p>
    {job.hosts_found !== null && <p>Devices found: {job.hosts_found}</p>}
    {/* Nmap's step and its percentage describe the scanning stage only; once the result is being saved they are stale. */}
    {job.state === "running" && job.task !== null && Object.hasOwn(TASK_WORDS, job.task) && <p>{TASK_WORDS[job.task]}</p>}
    {job.state === "running" && job.task_percent !== null && <p>Current step: {Math.round(job.task_percent)}%</p>}
    {job.state === "running" && !alreadySaving
      ? <button type="button" disabled={cancelling || job.cancel_requested} onClick={onCancel}>{cancelling || job.cancel_requested ? "Cancellation requested" : "Cancel scan"}</button>
      : <p>Already being saved</p>}
  </section>;
}
