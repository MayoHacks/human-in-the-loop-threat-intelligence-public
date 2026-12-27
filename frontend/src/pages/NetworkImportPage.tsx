import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import { getNetworkImport, getNetworkMode } from "../api/network";
import { isDataMode } from "../api/networkMode";
import { type NetworkAssessment, getNetworkAssessment } from "../api/networkAssessment";
import {
  applyNetworkLabel, getNetworkLabels,
  type LabelActionRequest, type NetworkDeviceLabel, type NetworkLabelSet,
} from "../api/networkLabels";
import { ErrorState } from "../components/ErrorState";
import { DataNotice } from "../components/topology/DataNotice";
import { DeviceFilterBar } from "../components/topology/DeviceFilterBar";
import { DevicePanel } from "../components/topology/DevicePanel";
import { StatusCounts, TopologyLegend } from "../components/topology/TopologyLegend";
import { TopologyMap } from "../components/topology/TopologyMap";
import { TopologyTable } from "../components/topology/TopologyTable";
import { useAsync } from "../hooks/useAsync";
import { getBaseDocumentTitle, useDocumentTitle } from "../hooks/useDocumentTitle";
import { useRouteEntrance } from "../hooks/useRouteEntrance";
import { formatTimestampLocal } from "../utils/format";
import {
  type DeviceFilters,
  type DeviceSort,
  NO_FILTERS,
  buildDeviceRows,
  enrichModel,
  matchesFilters,
  sortDevices,
} from "../utils/topology/assessment";
import { buildTopologyModel } from "../utils/topology/model";
import { staleLabel, withDeviceLabels } from "../utils/topology/labels";
import { NotFoundPage } from "./NotFoundPage";

type View = "map" | "table";

function initialView(): View {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return "table";
  return window.matchMedia("(min-width: 64rem)").matches ? "map" : "table";
}

/**
 * An assessment that was never saved is a normal state, not an error. A 404 with no assessment code
 * means a backend that does not have the route yet; the map and table still work, with unknown statuses.
 */
async function loadAssessment(importId: string, signal: AbortSignal): Promise<NetworkAssessment | null> {
  try {
    return await getNetworkAssessment(importId, signal);
  } catch (error) {
    if (error instanceof ApiError && (error.code === "assessment_not_found" || error.status === 404)) {
      return null;
    }
    throw error;
  }
}

function dateText(value: string | null): string {
  return value ?? "not loaded";
}

function AssessmentInfo({ assessment, imported }: { assessment: NetworkAssessment; imported: string }) {
  const missing = assessment.inputs_missing;
  const checked = assessment.coverage.services_checked;
  const unchecked = assessment.coverage.services_without_usable_cpe;
  return (
    <div className="topo-info">
      <p>
        <strong>Assessment</strong> made {formatTimestampLocal(assessment.generated_at)} for the import
        of {imported}. Snapshots used: KEV {dateText(assessment.snapshot_kev)}, NVD{" "}
        {dateText(assessment.snapshot_nvd)}, EPSS {dateText(assessment.snapshot_epss)}. A machine
        assessment for a person to review: a possible match is not a finding that a device is
        vulnerable, and &ldquo;good&rdquo; means no known issue as of the snapshot dates, not safe.
      </p>
      {missing.length > 0 && (
        <p className="topo-warn" role="status">
          Not checked, because the input was missing: {missing.join(", ").replaceAll("_", " ")}. A
          device is never shown as clean for something that was not checked.
        </p>
      )}
      {assessment.coverage.index_unreadable === 1 && (
        <p className="topo-warn" role="status">
          The pre-built vulnerability index could not be read on this computer (a folder-permission
          problem), so this assessment used the slower full path. The result is the same. See
          docs/local-network-data.md, &ldquo;If the vulnerability index cannot be read&rdquo;.
        </p>
      )}
      {checked !== undefined && (
        <p className="topo-note">
          {checked} services were checked against the vulnerability data
          {unchecked ? `; ${unchecked} had no usable software identifier and could not be` : ""}
          {unchecked ? " checked." : "."}
        </p>
      )}
    </div>
  );
}

/**
 * One import as a layered map and an equivalent table (18F; ADR-0018 amendments 2026-11-22 and
 * 2026-11-23). The map is hand-written SVG: links are solid only where a recorded traceroute supports
 * them and dashed where inferred from the subnet. Selecting a device opens its panel with the inferred
 * type, the status, and each issue category with its rule, confidence, and evidence. The page exists
 * only in `passive` mode, shows no control that acts on a device, and carries the whole data notice.
 */
export function NetworkImportPage() {
  const { importId = "" } = useParams();
  return <ImportView key={importId} importId={importId} />;
}

function ImportView({ importId }: { importId: string }) {
  useDocumentTitle(`Local network map | ${getBaseDocumentTitle()}`);
  const mode = useAsync((signal) => getNetworkMode(signal), []);
  const passive = mode.status === "success" && isDataMode(mode.data?.mode);
  const detail = useAsync(
    (signal) => (passive ? getNetworkImport(importId, signal) : Promise.resolve(null)),
    [passive, importId],
  );
  const assessment = useAsync(
    (signal) => (passive ? loadAssessment(importId, signal) : Promise.resolve(null)),
    [passive, importId],
  );
  const [labels, setLabels] = useState<NetworkLabelSet | null>(null);
  const [labelsAvailable, setLabelsAvailable] = useState(false);
  const [labelsFailed, setLabelsFailed] = useState(false);
  const labelRead = useRef<AbortController | null>(null);
  const labelsMounted = useRef(false);

  const refreshLabels = useCallback(() => {
    if (!labelsMounted.current) return Promise.resolve();
    labelRead.current?.abort();
    const controller = new AbortController();
    labelRead.current = controller;
    return getNetworkLabels(importId, controller.signal).then((loaded) => {
      if (controller.signal.aborted) return;
      setLabels(loaded);
      setLabelsAvailable(true);
      setLabelsFailed(false);
    }, () => {
      if (controller.signal.aborted) return;
      setLabelsFailed(true);
    });
  }, [importId]);

  useEffect(() => {
    if (!passive) return;
    labelsMounted.current = true;
    void refreshLabels();
    return () => {
      labelsMounted.current = false;
      labelRead.current?.abort();
    };
  }, [passive, refreshLabels]);

  function patchLabel(updated: NetworkDeviceLabel) {
    if (!labelsMounted.current) return;
    setLabels((current) => current === null ? current : {
      ...current,
      labels: [...current.labels.filter((label) => label.asset_id !== updated.asset_id), updated],
    });
  }

  async function writeLabel(request: LabelActionRequest): Promise<NetworkDeviceLabel> {
    setLabelsAvailable(false);
    try {
      const updated = await applyNetworkLabel(request);
      patchLabel(updated);
      return updated;
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 409 && error.code === "label_stale") {
        const current = staleLabel(error.details, request.asset_id);
        if (current !== null) patchLabel(current);
      }
      throw error;
    } finally {
      await refreshLabels();
    }
  }

  const [view, setView] = useState<View>(initialView);
  const [filters, setFilters] = useState<DeviceFilters>(NO_FILTERS);
  const [sort, setSort] = useState<DeviceSort>("status");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const [showInferred, setShowInferred] = useState(true);
  const pageRef = useRef<HTMLElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const opener = useRef<HTMLElement | SVGElement | null>(null);

  const ready =
    detail.status === "success" && detail.data !== null && assessment.status === "success";
  const saved = assessment.data ?? null;
  const model = useMemo(
    () => (detail.data === null ? null : withDeviceLabels(
      enrichModel(buildTopologyModel(detail.data), saved), labels,
    )),
    [detail.data, saved, labels],
  );
  const rows = useMemo(
    () => (model === null || detail.data === null ? [] : buildDeviceRows(model, detail.data, saved)),
    [model, detail.data, saved],
  );
  const filtering = JSON.stringify(filters) !== JSON.stringify(NO_FILTERS);
  const matching = useMemo(() => rows.filter((row) => matchesFilters(row, filters)), [rows, filters]);
  const matchIds = useMemo(() => new Set(matching.map((row) => row.node.id)), [matching]);
  const listed = useMemo(() => sortDevices(matching, sort), [matching, sort]);
  const selected = rows.find((row) => row.node.id === selectedId) ?? null;

  useRouteEntrance(pageRef, ".topo-counts li, .topo-node__spawn, .topo-table tbody tr", ready && rows.length > 0);

  const select = useCallback((id: string) => {
    const active = document.activeElement;
    opener.current = active instanceof HTMLElement || active instanceof SVGElement ? active : null;
    setSelectedId(id);
  }, []);
  const close = useCallback(() => {
    setSelectedId(null);
    opener.current?.focus();
  }, []);
  useEffect(() => {
    if (selectedId !== null) headingRef.current?.focus();
  }, [selectedId]);
  const toggleGroup = useCallback((key: string) => {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }, []);

  if (mode.status === "loading") {
    return <p role="status">Checking network discovery mode&hellip;</p>;
  }
  if (mode.status === "error" && mode.error !== null) {
    return <ErrorState error={mode.error} />;
  }
  if (!passive) {
    return <NotFoundPage />;
  }

  const importedAt = detail.data ? formatTimestampLocal(detail.data.manifest.imported_at) : "";
  const largeGroups = model?.groups.filter((group) => group.memberIds.length > 12) ?? [];

  return (
    <section
      ref={pageRef}
      className="network-page topo-page"
      aria-labelledby="topo-heading"
      onKeyDown={(event) => {
        if (event.key === "Escape" && selectedId !== null) close();
      }}
    >
      <p>
        <Link to="/network">Back to the imports</Link>
      </p>
      <h2 id="topo-heading">Local network map</h2>
      <p className="topo-lede">
        Devices from an import of your own network, with an inferred type and a machine assessment.
        Nothing is scanned by this page, nothing here acts on a device, and nothing leaves this
        machine.
      </p>

      {detail.status === "loading" && <p role="status">Loading the import&hellip;</p>}
      {detail.status === "error" && detail.error !== null && <ErrorState error={detail.error} />}
      {assessment.status === "error" && assessment.error !== null && (
        <ErrorState error={assessment.error} heading="Unable to load the saved assessment" />
      )}

      {ready && detail.data !== null && model !== null && (
        <>
          <p className="topo-meta">
            {detail.data.manifest.source_file_name} &middot; imported {importedAt} &middot;{" "}
            {detail.data.manifest.host_count} hosts, {detail.data.manifest.service_count} services,{" "}
            {detail.data.manifest.link_count} recorded links
          </p>
          <p className="topo-note">
            This lists the devices that answered when the data was collected. A device that was off,
            asleep or out of range does not appear, so the count can be lower than the number of
            devices you own.
          </p>
          {detail.data.truncated && (
            <p className="topo-warn" role="status">
              Showing the first {detail.data.assets.length} of {detail.data.total_assets} devices.
            </p>
          )}
          {saved === null ? (
            <div className="network-empty" role="status">
              <p className="network-empty__title">No assessment saved for this import</p>
              <p>
                Types and statuses are unknown until you run{" "}
                <code>assess_network_observations.py --save --import-id {importId}</code> (it needs{" "}
                <code>NETWORK_DISCOVERY_MODE=passive</code>). This page never runs the assessment
                itself.
              </p>
            </div>
          ) : (
            <AssessmentInfo assessment={saved} imported={importedAt} />
          )}

          {rows.length === 0 ? (
            <div className="network-empty" role="status">
              <p className="network-empty__title">This import has no devices</p>
              <p>The file contained no hosts, so there is nothing to draw.</p>
            </div>
          ) : (
            <>
              <StatusCounts rows={rows} />
              <TopologyLegend />
              <div className="topo-toolbar">
                <div className="topo-tabs" role="group" aria-label="View">
                  <button type="button" aria-pressed={view === "map"} onClick={() => setView("map")}>
                    Map
                  </button>
                  <button type="button" aria-pressed={view === "table"} onClick={() => setView("table")}>
                    Table
                  </button>
                </div>
                {view === "map" && (
                  <>
                    <label className="topo-check">
                      <input
                        type="checkbox"
                        checked={showInferred}
                        onChange={(event) => setShowInferred(event.target.checked)}
                      />
                      Show links inferred from the subnet
                    </label>
                    {largeGroups.length > 0 && (
                      <button
                        type="button"
                        className="topo-textbtn"
                        onClick={() =>
                          setExpanded(
                            expanded.size === 0 ? new Set(largeGroups.map((g) => g.key)) : new Set(),
                          )
                        }
                      >
                        {expanded.size === 0 ? "Show every device" : "Collapse large subnets"}
                      </button>
                    )}
                  </>
                )}
              </div>
              <DeviceFilterBar
                filters={filters}
                sort={sort}
                onFilters={setFilters}
                onSort={setSort}
                shown={matching.length}
                total={rows.length}
              />
              {labelsFailed && (
                <div className="topo-actions">
                  <p className="topo-warn" role="status">The saved names could not be read.</p>
                  <button
                    type="button"
                    className="topo-textbtn"
                    onClick={() => {
                      setLabelsFailed(false);
                      void refreshLabels();
                    }}
                  >
                    Try again
                  </button>
                </div>
              )}
              {(labels?.unmatched_labels ?? 0) > 0 && (
                <p className="topo-note">{labels!.unmatched_labels} saved names are not matched in this import (it has no hardware addresses for those devices).</p>
              )}
              <div className={`topo-layout${selected !== null ? " has-panel" : ""}`}>
                <div>
                  {view === "map" ? (
                    <TopologyMap
                      model={model}
                      rows={rows}
                      selectedId={selectedId}
                      onSelect={select}
                      matchIds={matchIds}
                      filtering={filtering}
                      expandedGroups={expanded}
                      onToggleGroup={toggleGroup}
                      showInferred={showInferred}
                    />
                  ) : (
                    <TopologyTable rows={listed} selectedId={selectedId} onSelect={select} />
                  )}
                </div>
                {selected !== null && (
                  <DevicePanel
                    key={selected.node.id}
                    ref={headingRef}
                    importId={importId}
                    row={selected}
                    hasAssessment={saved !== null}
                    onClose={close}
                    label={labels?.labels.find((label) => label.asset_id === selected.asset?.asset_id) ?? null}
                    labelsAvailable={labelsAvailable}
                    labelsLoading={!labelsAvailable && !labelsFailed}
                    onLabelAction={writeLabel}
                  />
                )}
              </div>
            </>
          )}
          {saved !== null && <DataNotice />}
        </>
      )}
    </section>
  );
}
