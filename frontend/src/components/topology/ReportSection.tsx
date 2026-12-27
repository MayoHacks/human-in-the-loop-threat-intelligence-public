import { type FormEvent, type KeyboardEvent, useEffect, useId, useRef, useState } from "react";

import { ApiError } from "../../api/client";
import type { NetworkFindingCategory } from "../../api/networkAssessment";
import {
  MAX_REPORT_NOTE_CHARS,
  type NetworkReport,
  type NetworkReportSummary,
  createNetworkReport,
  getNetworkReport,
  listNetworkReports,
  networkReportMarkdownUrl,
} from "../../api/networkReports";
import { useAsync } from "../../hooks/useAsync";
import { formatTimestampLocal } from "../../utils/format";
import { CATEGORY_LABELS, typeLabel } from "../../utils/topology/assessment";

interface ReportSectionProps {
  importId: string;
  /** The device's id in the saved assessment, or null when the device has no assessment. */
  assetId: string | null;
  /** The distinct issue categories the device has; a report can record any of them. */
  categories: readonly NetworkFindingCategory[];
  labelName?: string | null;
  labelAvailable?: boolean;
  labelLoading?: boolean;
}

const NEEDS_CHOICE = "Choose at least one issue category or write a note.";

/** A fixed, non-technical reason for a failed save; never the server's text for an unknown error. */
function saveFailureText(error: unknown): string {
  if (error instanceof ApiError) {
    switch (error.code) {
      case "assessment_not_found":
        return "There is no saved assessment for this import, and a report copies it. Nothing was saved.";
      case "report_invalid":
        return `${error.message} Nothing was saved.`;
      case "report_limit_reached":
        return "This import already has the most reports it can hold. Nothing was saved.";
      case "validation_error":
        return "The report could not be saved because something in it was not accepted. Nothing was saved.";
      default:
        break;
    }
  }
  return "The report could not be saved. Nothing was sent anywhere. Try again.";
}

/** Hands a file to the person's browser to save. The page keeps nothing. */
function saveAsFile(fileName: string, text: string, type: string): void {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function categoryList(categories: readonly NetworkFindingCategory[]): string {
  return categories.length === 0
    ? "no categories chosen"
    : categories.map((category) => CATEGORY_LABELS[category]).join(", ");
}

function ReportItem({ importId, summary }: { importId: string; summary: NetworkReportSummary }) {
  const [open, setOpen] = useState(false);
  const [report, setReport] = useState<NetworkReport | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const detailId = useId();

  async function load(): Promise<NetworkReport | null> {
    if (report !== null) return report;
    setBusy(true);
    setProblem(null);
    try {
      const loaded = await getNetworkReport(importId, summary.report_id);
      setReport(loaded);
      return loaded;
    } catch {
      setProblem("The report could not be read.");
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function toggle() {
    if (!open) await load();
    setOpen(!open);
  }

  async function downloadJson() {
    const loaded = await load();
    if (loaded !== null) {
      saveAsFile(
        `report-${loaded.report_id.slice(0, 12)}.json`,
        JSON.stringify(loaded, null, 2),
        "application/json",
      );
    }
  }

  return (
    <li className="topo-report">
      <p className="topo-report__line">
        <time dateTime={summary.created_at}>{formatTimestampLocal(summary.created_at)}</time>
        {" · "}
        {categoryList(summary.categories)}
        {summary.has_note ? " · with a note" : ""}
      </p>
      <div className="topo-report__actions">
        <button
          type="button"
          className="topo-textbtn"
          aria-expanded={open}
          aria-controls={detailId}
          disabled={busy}
          onClick={() => void toggle()}
        >
          {open ? "Hide report" : "Show report"}
        </button>
        <a className="topo-textbtn" href={networkReportMarkdownUrl(importId, summary.report_id)}>
          Download Markdown
        </a>
        <button
          type="button"
          className="topo-textbtn"
          disabled={busy}
          onClick={() => void downloadJson()}
        >
          Download JSON
        </button>
      </div>
      {problem !== null && (
        <p className="topo-warn" role="status">
          {problem}
        </p>
      )}
      <div id={detailId} hidden={!open}>
        {open && report !== null && (
          <div className="topo-report__body">
            <p className="topo-note">{report.assessment_label}</p>
            <p className="topo-note">{report.data_label}</p>
            <p>{report.status_words}</p>
            {report.label && (
              <>
                <p><span className="topo-label-marker">your label</span>, as of {formatTimestampLocal(report.label.as_of)}{" "}<bdi>{report.label.name}</bdi></p>
                <p className="topo-sub">{report.asset.address} · {typeLabel(report.device_type?.device_type ?? "unknown")} (inferred)</p>
              </>
            )}
            <h5>Note (the person&rsquo;s own words)</h5>
            {report.note === "" ? (
              <p className="topo-none">No note.</p>
            ) : (
              <pre className="topo-report__note">{report.note}</pre>
            )}
            {report.findings.map((finding, index) => (
              <div key={`${index}:${finding.category}`} className="topo-report__finding">
                <strong>{CATEGORY_LABELS[finding.category]}</strong>
                <ul className="topo-evidence">
                  {finding.evidence.map((item, at) => (
                    <li key={`${at}:${item}`}>
                      <code>{item}</code>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}
      </div>
    </li>
  );
}

/**
 * Local reports on one device (18H; ADR-0018 amendment 2026-11-24). Creating one is a human act:
 * the person chooses which of the device's issue categories to record and writes a note. A report
 * records an observation for follow-up; it approves, rejects, escalates, and decides nothing, and it
 * stays on this machine. Nothing is created until the person presses Save, and the page never asks
 * the server to scan or act on a device.
 */
export function ReportSection({ importId, assetId, categories, labelName = null, labelAvailable = true, labelLoading = false }: ReportSectionProps) {
  const reports = useAsync((signal) => listNetworkReports(importId, signal), [importId]);
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<ReadonlySet<NetworkFindingCategory>>(new Set());
  const [note, setNote] = useState("");
  const [includeLabel, setIncludeLabel] = useState(true);
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState<NetworkReport | null>(null);
  const openRef = useRef<HTMLButtonElement>(null);
  const firstFieldRef = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null);
  const returnFocus = useRef(false);
  const noteId = useId();
  const countId = useId();
  const problemId = useId();
  const titleId = useId();

  useEffect(() => {
    if (open) firstFieldRef.current?.focus();
  }, [open]);
  useEffect(() => {
    // After a refused save or an empty choice, put the cursor back in the form.
    if (open && !saving && problem !== null) firstFieldRef.current?.focus();
  }, [open, saving, problem]);
  useEffect(() => {
    if (!open && returnFocus.current) {
      returnFocus.current = false;
      openRef.current?.focus();
    }
  }, [open]);

  function close() {
    returnFocus.current = true;
    setOpen(false);
    setProblem(null);
  }

  function toggleCategory(category: NetworkFindingCategory, checked: boolean) {
    const next = new Set(chosen);
    if (checked) next.add(category);
    else next.delete(category);
    setChosen(next);
    setProblem(null);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (assetId === null || saving || labelLoading || (labelName !== null && includeLabel && !labelAvailable)) return;
    if (chosen.size === 0 && note.trim() === "") {
      setProblem(NEEDS_CHOICE);
      return;
    }
    setSaving(true);
    setProblem(null);
    try {
      const report = await createNetworkReport(importId, {
        asset_id: assetId,
        categories: categories.filter((category) => chosen.has(category)),
        note,
        include_label: labelAvailable && labelName !== null && includeLabel,
      });
      setSaved(report);
      setChosen(new Set());
      setNote("");
      reports.refetch();
      close();
    } catch (error: unknown) {
      setProblem(saveFailureText(error));
    } finally {
      setSaving(false);
    }
  }

  function onFormKeyDown(event: KeyboardEvent<HTMLFormElement>) {
    // Escape closes this form only, not the whole device panel behind it.
    // While a save is pending the form is locked, and Escape must not drop what is being saved.
    if (event.key === "Escape") {
      event.stopPropagation();
      if (!saving) close();
    }
  }

  const mine: NetworkReportSummary[] =
    assetId === null ? [] : (reports.data ?? []).filter((item) => item.asset_id === assetId);

  return (
    <section className="topo-reports" aria-labelledby={titleId}>
      <h4 id={titleId}>Reports on this device</h4>
      <p className="topo-note">
        Stays on this machine. A report records your observation for follow-up; it approves,
        rejects, escalates, and decides nothing, and nothing is sent anywhere.
      </p>

      {assetId === null ? (
        <p className="topo-none">
          This device has no entry in the saved assessment, and a report copies it, so no report can
          be made for it.
        </p>
      ) : open ? (
        <form className="topo-report-form" onSubmit={(event) => void submit(event)} onKeyDown={onFormKeyDown}>
          <fieldset>
            <legend>Issue categories to record</legend>
            {categories.length === 0 ? (
              <p className="topo-none">
                This device has no issue categories. You can still record a note.
              </p>
            ) : (
              categories.map((category, index) => (
                <label key={category} className="topo-check">
                  <input
                    type="checkbox"
                    ref={index === 0 ? (element) => void (firstFieldRef.current = element) : undefined}
                    checked={chosen.has(category)}
                    disabled={saving}
                    onChange={(event) => toggleCategory(category, event.target.checked)}
                  />
                  {CATEGORY_LABELS[category]}
                </label>
              ))
            )}
          </fieldset>
          <div className="topo-field">
            <label htmlFor={noteId}>Note (your own words)</label>
            <textarea
              id={noteId}
              ref={categories.length === 0 ? (element) => void (firstFieldRef.current = element) : undefined}
              rows={4}
              maxLength={MAX_REPORT_NOTE_CHARS}
              readOnly={saving}
              value={note}
              aria-describedby={problem !== null ? `${countId} ${problemId}` : countId}
              onChange={(event) => {
                setNote(event.target.value);
                setProblem(null);
              }}
            />
            <span id={countId} className="topo-note">
              {note.length} of {MAX_REPORT_NOTE_CHARS} characters
            </span>
          </div>
          {labelName !== null && (
            <div className="topo-field">
              <label className="topo-check">
                <input type="checkbox" checked={includeLabel} disabled={saving}
                  onChange={(event) => setIncludeLabel(event.target.checked)} />
                Include my label
              </label>
              <p><span className="topo-label-marker">your label</span>{" "}<bdi>{labelName}</bdi></p>
              <p className="topo-note">This is your own name for the device. It is saved in the report as 'your label'.</p>
            </div>
          )}
          {labelLoading ? (
            <p className="topo-note" role="status">Reading the saved name…</p>
          ) : !labelAvailable && (
            <p className="topo-note" role="status">The saved name could not be read. You can save a report without your label.</p>
          )}
          {problem !== null && (
            <p id={problemId} className="topo-warn" role="alert">
              {problem}
            </p>
          )}
          <div className="topo-report-form__actions">
            <button type="submit" className="topo-textbtn" disabled={saving || labelLoading || (labelName !== null && includeLabel && !labelAvailable)}>
              {saving ? "Saving…" : "Save report"}
            </button>
            <button type="button" className="topo-textbtn" disabled={saving} onClick={close}>
              Cancel
            </button>
          </div>
        </form>
      ) : (
        <button ref={openRef} type="button" className="topo-textbtn" onClick={() => {
          setIncludeLabel(true);
          setOpen(true);
        }}>
          Create report
        </button>
      )}

      {saved !== null && (
        <p className="topo-note" role="status">
          Report saved on this machine at {formatTimestampLocal(saved.created_at)}. You can download
          it below.
        </p>
      )}

      {reports.status === "loading" && <p role="status">Loading reports&hellip;</p>}
      {reports.status === "error" && (
        <p className="topo-warn" role="status">
          Reports could not be loaded.
        </p>
      )}
      {mine.length > 0 && (
        <ul className="topo-report-list" aria-label="Saved reports on this device">
          {mine.map((summary) => (
            <ReportItem key={summary.report_id} importId={importId} summary={summary} />
          ))}
        </ul>
      )}
      {reports.status === "success" && mine.length === 0 && assetId !== null && (
        <p className="topo-none">No report has been made for this device.</p>
      )}
    </section>
  );
}
