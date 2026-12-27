import { isScanActive } from "../../api/networkScan";
import { useScanStatus } from "../../hooks/useScanStatus";

export function ActiveScanLabel() {
  const { job, announcement } = useScanStatus();
  return <>
    {isScanActive(job) && <span className="active-scan-label">ACTIVE SCAN</span>}
    <span className="visually-hidden" aria-live="polite" aria-atomic="true">{announcement}</span>
  </>;
}
