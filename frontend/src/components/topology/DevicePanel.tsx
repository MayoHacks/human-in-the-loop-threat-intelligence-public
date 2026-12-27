import { forwardRef } from "react";

import {
  CATEGORY_LABELS,
  type DeviceRow,
  STATUS_MEANINGS,
  clipMaker,
  describeDeviation,
  describeMakerHint,
  deviceName,
  typeLabel,
} from "../../utils/topology/assessment";
import type { NetworkAssetStatus } from "../../api/networkAssessment";
import type { LabelActionRequest, NetworkDeviceLabel } from "../../api/networkLabels";
import { StatusBadge, TypeIcon } from "./Glyphs";
import { ReportSection } from "./ReportSection";
import { LabelSection } from "./LabelSection";

/** The classifier's evidence when a device has no ports, names, or host name to go on. */
const NO_SIGNAL = "no-signal";

interface DevicePanelProps {
  importId: string;
  row: DeviceRow;
  hasAssessment: boolean;
  onClose: () => void;
  label?: NetworkDeviceLabel | null;
  labelsAvailable?: boolean;
  labelsLoading?: boolean;
  onLabelAction?: (request: LabelActionRequest) => Promise<NetworkDeviceLabel>;
}

function Evidence({
  items,
  describe,
}: {
  items: readonly string[];
  describe?: (item: string) => string | null;
}) {
  if (items.length === 0) return <span className="topo-none">none recorded</span>;
  return (
    <ul className="topo-evidence">
      {items.map((item, index) => {
        const words = describe?.(item) ?? null;
        return (
          <li key={`${index}:${item}`}>
            <code>{item}</code>
            {words !== null && <span className="topo-plain">{words}</span>}
          </li>
        );
      })}
    </ul>
  );
}

function Recorded({ row }: { row: DeviceRow }) {
  const cpes = row.services.flatMap((service) => service.cpes);
  const hardwareAddress = row.asset?.mac_address;
  const maker = row.asset?.mac_vendor;
  return (
    <details className="topo-recorded">
      <summary>Everything the import recorded</summary>
      <dl className="topo-rec">
        <div>
          <dt>Address</dt>
          <dd>{row.node.address}</dd>
        </div>
        <div>
          <dt>Host names</dt>
          <dd>{row.node.hostnames.length > 0 ? row.node.hostnames.join(", ") : "none recorded"}</dd>
        </div>
        <div>
          <dt>MAC address</dt>
          <dd>{hardwareAddress ?? "no hardware address recorded"}</dd>
        </div>
        <div>
          <dt>Maker (reported by Nmap)</dt>
          <dd>
            {hardwareAddress == null ? (
              "no hardware address recorded"
            ) : maker ? (
              <bdi>{maker}</bdi>
            ) : (
              "none reported"
            )}
          </dd>
        </div>
        <div>
          <dt>Subnet</dt>
          <dd>{row.node.subnet}</dd>
        </div>
      </dl>
      {row.node.observedOnly && (
        <p className="topo-note">
          This address appears only in a recorded traceroute; the import has no scan results for it.
        </p>
      )}
      <h5>Services</h5>
      {row.services.length === 0 ? (
        <p className="topo-none">No service observations.</p>
      ) : (
        <div className="topo-table-wrap">
          <table className="topo-ports">
            <caption className="visually-hidden">Service observations for this device</caption>
            <thead>
              <tr>
                <th scope="col">Port</th>
                <th scope="col">State</th>
                <th scope="col">Service</th>
                <th scope="col">Product and version</th>
                <th scope="col">Identified by</th>
              </tr>
            </thead>
            <tbody>
              {row.services.map((service) => (
                <tr key={service.observation_id}>
                  <td>
                    {service.port}/{service.protocol}
                  </td>
                  <td>{service.state}</td>
                  <td>{service.service_name ?? "unknown"}</td>
                  <td>{[service.product, service.version].filter(Boolean).join(" ") || "none"}</td>
                  <td>
                    {service.identification_method === null
                      ? "not stated"
                      : `${service.identification_method}${
                          service.identification_confidence === null
                            ? ""
                            : ` (${service.identification_confidence}/10)`
                        }`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h5>CPEs</h5>
      {cpes.length === 0 ? (
        <p className="topo-none">No CPE was recorded for this device.</p>
      ) : (
        <ul className="topo-cpes">
          {cpes.map((cpe, index) => (
            <li key={`${index}:${cpe}`}>
              <code>{cpe}</code>
            </li>
          ))}
        </ul>
      )}
      <h5>Recorded traceroute links</h5>
      {row.links.length === 0 ? (
        <p className="topo-none">No recorded traceroute passes through this device.</p>
      ) : (
        <ul className="topo-cpes">
          {row.links.map((link) => (
            <li key={link.link_id}>
              <code>
                {link.from_address} &rarr; {link.to_address}
              </code>
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}

/** The selected device: its inferred type, its status, and each issue category with the rule, the
 * confidence, and the evidence behind it. A machine assessment, not reviewed; it acts on nothing. */
export const DevicePanel = forwardRef<HTMLHeadingElement, DevicePanelProps>(function DevicePanel(
  { importId, row, hasAssessment, onClose, label = null, labelsAvailable = false, labelsLoading = false, onLabelAction },
  headingRef,
) {
  const status = row.node.status as NetworkAssetStatus;
  const assessment = row.assessment;
  const maker = row.asset?.mac_vendor;
  return (
    <aside className="topo-panel" aria-labelledby="topo-panel-title">
      <div className="topo-panel__head">
        <div>
          <p className="topo-eyebrow">Device</p>
          <h3 id="topo-panel-title" ref={headingRef} tabIndex={-1}
            aria-label={row.node.userLabel ? `your label, ${row.node.userLabel}, ${deviceName(row)}` : undefined}>
            {row.node.userLabel !== null && row.node.userLabel !== undefined && (
              <><span className="topo-label-marker">your label</span>{" "}<bdi>{row.node.userLabel}</bdi>{" "}</>
            )}
            {deviceName(row)}
          </h3>
        </div>
        <button type="button" className="topo-close" onClick={onClose}>
          Close
        </button>
      </div>
      {row.node.userLabel && row.node.hostnames.length > 0 && <p className="topo-sub">{row.node.address}</p>}
      <p className="topo-panel__badges">
        <span className="topo-type">
          <TypeIcon type={row.node.type} />
          {row.node.type === "unknown" && maker ? (
            <span className="topo-maker-clue">
              Unknown device, made by <bdi>{clipMaker(maker)}</bdi>{" "}
              <span className="topo-plain">as reported by Nmap</span>
            </span>
          ) : (
            <>
              {typeLabel(row.node.type)} <span className="topo-inferred">inferred</span>
            </>
          )}
          {assessment?.device_type != null && (
            <span className="topo-conf">{assessment.device_type.confidence} confidence</span>
          )}
        </span>
        <StatusBadge status={status} />
      </p>
      {hasAssessment ? (
        <p className="topo-note">
          Status {status}: {STATUS_MEANINGS[status] ?? STATUS_MEANINGS.unknown}. A machine
          assessment, not reviewed by a person.
        </p>
      ) : (
        <p className="topo-note">
          No assessment is saved for this import, so the type and status are unknown.
        </p>
      )}

      {assessment?.device_type != null && (
        <>
          <h4>Why this type</h4>
          {assessment.device_type.evidence.length === 1 &&
          assessment.device_type.evidence[0] === NO_SIGNAL ? (
            <p className="topo-note" data-testid="no-signal-reason">
              {row.services.some((service) => service.state === "open") ||
              row.node.hostnames.length > 0
                ? "What was recorded for this device (see the details below) did not match any of the rules for a device type, so the type stays unknown."
                : "No open ports, software names, or host name were recorded for this device, so there is nothing to infer a type from. Devices that do not answer a port scan, such as phones, TVs, and smart plugs, usually look like this. A scan with operating system detection may give more."}
            </p>
          ) : (
            <Evidence items={assessment.device_type.evidence} describe={describeMakerHint} />
          )}
        </>
      )}

      <h4>Issue categories</h4>
      {assessment === null ? (
        <p className="topo-none">Not assessed.</p>
      ) : assessment.findings.length === 0 ? (
        <p className="topo-none">No issue category applies to this device.</p>
      ) : (
        <ul className="topo-cats">
          {assessment.findings.map((finding, index) => (
            <li key={`${index}:${finding.category}:${finding.rule}`}>
              <strong>{CATEGORY_LABELS[finding.category]}</strong>
              <dl>
                <div>
                  <dt>Rule</dt>
                  <dd>{finding.rule}</dd>
                </div>
                <div>
                  <dt>Confidence</dt>
                  <dd>{finding.confidence}</dd>
                </div>
                <div>
                  <dt>Evidence</dt>
                  <dd>
                    <Evidence
                      items={finding.evidence}
                      describe={finding.category === "baseline_deviation" ? describeDeviation : undefined}
                    />
                  </dd>
                </div>
              </dl>
            </li>
          ))}
        </ul>
      )}
      {assessment !== null && assessment.notes.length > 0 && (
        <>
          <h4>Notes</h4>
          <ul className="topo-notes">
            {assessment.notes.map((note, index) => (
              <li key={`${index}:${note}`}>{note}</li>
            ))}
          </ul>
        </>
      )}

      {hasAssessment && (
        <ReportSection
          key={row.node.id}
          importId={importId}
          assetId={assessment?.asset_id ?? null}
          categories={[...new Set(assessment?.findings.map((finding) => finding.category) ?? [])]}
          labelName={label?.name ?? null}
          labelAvailable={labelsAvailable}
          labelLoading={labelsLoading}
        />
      )}

      {row.asset !== null && onLabelAction && (
        <LabelSection
          key={row.asset.asset_id}
          importId={importId}
          assetId={row.asset.asset_id}
          label={label}
          available={labelsAvailable}
          onAction={onLabelAction}
        />
      )}
      <Recorded row={row} />
    </aside>
  );
});
