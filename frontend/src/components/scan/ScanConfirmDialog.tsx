import { useEffect, useId, useRef, useState } from "react";
import { scanErrorMessage, type ScanDetectResponse, type ScanProfile, type ScanStartRequest } from "../../api/networkScan";

interface Props {
  detected: ScanDetectResponse;
  onClose: () => void;
  onStart: (request: ScanStartRequest) => Promise<void>;
}

/** Mounted anew for each confirmation: attestation and choices are never remembered. */
export function ScanConfirmDialog({ detected, onClose, onStart }: Props) {
  const titleId = useId();
  const dialog = useRef<HTMLDivElement>(null);
  const submitting = useRef(false);
  const mounted = useRef(false);
  const [target, setTarget] = useState(detected.targets[0] ?? "");
  const [narrow, setNarrow] = useState("");
  const [profile, setProfile] = useState<ScanProfile>("quick");
  const [attested, setAttested] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    mounted.current = true;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    dialog.current?.focus();
    return () => {
      mounted.current = false;
      previous?.focus();
    };
  }, []);

  return (
    <div className="scan-dialog-backdrop">
      <div className="scan-dialog" role="dialog" aria-modal="true" aria-labelledby={titleId}
        tabIndex={-1} ref={dialog} onKeyDown={(event) => {
          if (event.key === "Escape") { event.preventDefault(); onClose(); }
          if (event.key !== "Tab") return;
          const controls = Array.from(dialog.current?.querySelectorAll<HTMLElement>(
            'button:not(:disabled), input:not(:disabled), select:not(:disabled), a[href]',
          ) ?? []);
          const first = controls[0];
          const last = controls[controls.length - 1];
          if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {
            event.preventDefault(); last?.focus();
          } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault(); first?.focus();
          }
        }}>
        <h3 id={titleId}>Confirm network scan</h3>
        <form onSubmit={(event) => {
          event.preventDefault();
          if (!attested || submitting.current) return;
          submitting.current = true;
          setPending(true);
          setError(null);
          void onStart({ profile, target: narrow.trim() || target, attested: true }).catch((failure: unknown) => {
            if (mounted.current) setError(scanErrorMessage(failure));
          }).finally(() => {
            submitting.current = false;
            if (mounted.current) setPending(false);
          });
        }}>
          <label>Network to scan
            <select value={target} disabled={pending} onChange={(event) => setTarget(event.target.value)}>
              {detected.targets.map((network) => <option key={network} value={network}>{network}</option>)}
            </select>
          </label>
          <label>Narrow to part of it (optional)
            <input value={narrow} disabled={pending} onChange={(event) => setNarrow(event.target.value)} placeholder="A smaller network in CIDR notation" />
          </label>
          <fieldset disabled={pending}>
            <legend>Scan profile</legend>
            {(["quick", "standard"] as const).map((name) => (
              <label className="scan-profile" key={name}>
                <input type="radio" name={titleId} value={name} checked={profile === name} onChange={() => setProfile(name)} />
                <span><strong>{name === "quick" ? "Quick" : "Standard"}</strong>{" — "}
                  {name === "quick"
                    ? "the 100 most common ports; usually a minute or two on a small network"
                    : "the 1000 most common ports; usually about five minutes on a small network, and much longer on a big one or with slow devices"}
                  {"; stops after "}{detected.profiles.find((item) => item.name === name)?.overall_timeout_minutes}{" minutes"}.
                </span>
              </label>
            ))}
          </fieldset>
          <p>Nothing is saved if it stops early.</p>
          <p>Probing can upset fragile devices such as old printers and cameras. The scan sends network traffic to every device on the chosen network.</p>
          <p>Device names are looked up through your network&apos;s DNS resolver. Nothing leaves this machine except those probes and DNS lookups.</p>
          <label className="scan-attestation">
            <input type="checkbox" checked={attested} disabled={pending} onChange={(event) => setAttested(event.target.checked)} />
            I own this network or am authorized to scan it
          </label>
          {error !== null && <p role="alert">{error}</p>}
          <div className="scan-actions">
            <button type="button" onClick={onClose}>Cancel</button>
            <button type="submit" disabled={!attested || pending || !target}>{pending ? "Starting scan…" : "Start scan"}</button>
          </div>
        </form>
      </div>
    </div>
  );
}
