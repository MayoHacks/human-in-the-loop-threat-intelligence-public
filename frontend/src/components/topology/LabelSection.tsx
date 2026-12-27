import { type FormEvent, useEffect, useId, useRef, useState } from "react";

import { ApiError } from "../../api/client";
import {
  MAX_LABEL_CODE_POINTS,
  type LabelActionRequest,
  type NetworkDeviceLabel,
} from "../../api/networkLabels";
import { formatTimestampLocal } from "../../utils/format";
import { LABEL_EVENT_WORDS, labelDate, staleLabel } from "../../utils/topology/labels";

const STALE = "This name changed since you last looked. Nothing was saved. Showing the current name.";
const FAILED = "The name could not be saved.";

interface LabelSectionProps {
  importId: string;
  assetId: string;
  label: NetworkDeviceLabel | null;
  available: boolean;
  onAction: (request: LabelActionRequest) => Promise<NetworkDeviceLabel>;
}

export function LabelSection({ importId, assetId, label, available, onAction }: LabelSectionProps) {
  const [draft, setDraft] = useState<string | null>(null);
  const [draftSequence, setDraftSequence] = useState<number | null>(null);
  const [confirmSequence, setConfirmSequence] = useState<number | null>(null);
  const [message, setMessage] = useState("");
  const [saving, setSaving] = useState(false);
  const titleId = useId();
  const inputId = useId();
  const countId = useId();
  const input = useRef<HTMLTextAreaElement>(null);
  const keepLocked = useRef<HTMLButtonElement>(null);
  const unlockButton = useRef<HTMLButtonElement>(null);
  const changeButton = useRef<HTMLButtonElement>(null);
  const section = useRef<HTMLElement>(null);
  const focusNext = useRef<"input" | "keep" | "unlock" | "change" | "section" | null>(null);
  const failedOrigin = useRef<Element | null>(null);
  const sequence = label?.sequence ?? 0;
  const name = label?.name ?? null;
  const locked = label?.locked === true;
  const canWrite = available && !saving;

  useEffect(() => {
    if (focusNext.current === null) {
      if (failedOrigin.current !== null && !failedOrigin.current.isConnected && document.activeElement === document.body) {
        (unlockButton.current ?? changeButton.current ?? input.current ?? section.current)?.focus();
      }
      failedOrigin.current = null;
      return;
    }
    const target = {
      input: input.current,
      keep: keepLocked.current,
      unlock: unlockButton.current,
      change: changeButton.current,
      section: section.current,
    }[focusNext.current];
    (target ?? section.current)?.focus();
    focusNext.current = null;
    failedOrigin.current = null;
  });

  function edit() {
    if (!canWrite || locked) return;
    focusNext.current = "input";
    setDraft(name ?? "");
    setDraftSequence(sequence);
    setMessage("");
  }

  async function write(request: LabelActionRequest) {
    if (!canWrite) return;
    const origin = document.activeElement;
    setSaving(true);
    setMessage("");
    try {
      const updated = await onAction(request);
      setDraft(null);
      setDraftSequence(null);
      setConfirmSequence(null);
      focusNext.current = updated.locked ? "unlock" : updated.name !== null ? "change" : "input";
      setMessage("Name updated.");
    } catch (error: unknown) {
      failedOrigin.current = origin;
      if (error instanceof ApiError && error.status === 409 && error.code === "label_stale") {
        const current = staleLabel(error.details, assetId);
        setDraftSequence(current?.sequence ?? null);
        setConfirmSequence(null);
        setMessage(STALE);
        if (request.action === "unlock") focusNext.current = current?.locked ? "unlock" : "section";
      } else if (error instanceof ApiError && error.status === 409 && error.code === "label_locked") {
        setDraftSequence(null);
        setMessage("This name is locked. Unlock it first to change or clear it.");
      } else if (error instanceof ApiError && error.status === 422 && error.code === "label_invalid") {
        setMessage(error.message);
      } else {
        setMessage(FAILED);
      }
    } finally {
      setSaving(false);
    }
  }

  const identity = { import_id: importId, asset_id: assetId };
  function save(event: FormEvent) {
    event.preventDefault();
    if (locked || !canWrite || saving) return;
    void write({ ...identity, action: "set", name: draft ?? "", based_on: draftSequence ?? sequence });
  }

  function simple(action: "lock" | "clear" | "link") {
    void write({ ...identity, action, based_on: sequence });
  }

  const editing = name === null || draft !== null;
  return (
    <section ref={section} tabIndex={-1} className="topo-label-section" aria-labelledby={titleId}>
      <h4 id={titleId}>Your name for this device</h4>
      {name === null ? <p className="topo-none">No name</p> : (
        <p className="topo-label-current">
          <span className="topo-label-marker">your label</span>{" "}<bdi>{name}</bdi>
          {label?.set_at && <span className="topo-sub">set on {labelDate(label.set_at)}</span>}
        </p>
      )}
      {locked && (
        <>
          {label?.locked_at && <p className="topo-note">locked on {labelDate(label.locked_at)}</p>}
          <p className="topo-note">Your name stays across scans until you unlock it. This guards against slips; it isn't a security lock.</p>
          {confirmSequence === null ? (
            <button ref={unlockButton} type="button" className="topo-textbtn" aria-disabled={!canWrite}
              onClick={() => {
                if (!canWrite) return;
                focusNext.current = "keep";
                setConfirmSequence(sequence);
              }}>
              Unlock to change…
            </button>
          ) : (
            <div className="topo-label-confirm">
              <p>Unlock this name so it can be changed or cleared?</p>
              <div className="topo-label-actions">
                <button type="button" className="topo-textbtn" aria-disabled={!canWrite}
                  onClick={() => void write({ ...identity, action: "unlock", confirm_unlock: true, based_on: confirmSequence })}>Unlock</button>
                <button ref={keepLocked} type="button" className="topo-textbtn" aria-disabled={saving}
                  onClick={() => {
                    if (saving) return;
                    focusNext.current = "unlock";
                    setConfirmSequence(null);
                  }}>Keep locked</button>
              </div>
            </div>
          )}
        </>
      )}
      {editing && (
        <form className="topo-label-editor" onSubmit={save}>
          <label htmlFor={inputId}>Your name for this device</label>
          <textarea id={inputId} ref={input} rows={1} value={draft ?? ""} readOnly={!canWrite || locked}
            aria-describedby={countId} onKeyDown={(event) => {
              // A name is one line: Enter saves it (it never adds a newline the server would refuse).
              // A newline that is pasted is kept as typed and refused by the server with its reason.
              if (event.key === "Enter" && !event.nativeEvent.isComposing) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }} onChange={(event) => {
              if (draftSequence === null) setDraftSequence(sequence);
              setDraft(event.target.value);
            }} />
          <span className="topo-note" id={countId}>{Array.from(draft ?? "").length} of {MAX_LABEL_CODE_POINTS} characters</span>
          <div className="topo-label-actions">
            <button type="submit" className="topo-textbtn" aria-disabled={!canWrite || locked}>Save name</button>
            {name !== null && !locked && (
              <button type="button" className="topo-textbtn" aria-disabled={saving} onClick={() => {
                if (saving) return;
                focusNext.current = "change";
                setDraft(null);
                setDraftSequence(null);
              }}>Cancel change</button>
            )}
          </div>
          <p className="topo-note">Only you see this name. It is never used to assess the device.</p>
        </form>
      )}
      {name !== null && !locked && (
        <div className="topo-label-actions">
          {!editing && <button ref={changeButton} type="button" className="topo-textbtn" aria-disabled={!canWrite} onClick={edit}>Change name</button>}
          <button type="button" className="topo-textbtn" aria-disabled={!canWrite} onClick={() => simple("clear")}>Clear name</button>
          <button type="button" className="topo-textbtn" aria-disabled={!canWrite} onClick={() => simple("lock")}>Lock name</button>
          <p className="topo-note">Clear the name; the history keeps it.</p>
        </div>
      )}
      {name !== null && label?.identified_by === "address" && (
        <div>
          <p className="topo-note">This name follows the address, not the device.</p>
          {label.link_available && (
            <>
              <button type="button" className="topo-textbtn" aria-disabled={!canWrite}
                onClick={() => simple("link")}>Link this name to the hardware address</button>
              <p className="topo-note">The name then follows the device if its address changes.</p>
            </>
          )}
        </div>
      )}
      {label && label.history.length > 0 && (
        <details className="topo-label-history">
          <summary>Show history</summary>
          <ol>
            {label.history.map((event) => (
              <li key={event.sequence}>
                <span>#{event.sequence} {LABEL_EVENT_WORDS[event.action]}</span>{" "}
                {event.name !== null && <><span className="topo-label-marker">your label</span>{" "}<bdi>{event.name}</bdi>{" "}</>}
                <time dateTime={event.at}>{formatTimestampLocal(event.at)}</time>
              </li>
            ))}
          </ol>
        </details>
      )}
      <p className="topo-note" role="status">{message}</p>
    </section>
  );
}
