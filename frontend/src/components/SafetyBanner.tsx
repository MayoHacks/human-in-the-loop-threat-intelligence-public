/**
 * One persistent top banner, present on every route including 404
 * (ADR-0018 D16). Neutral, professional styling -- no alarm-red, no
 * warning iconography, no visual treatment resembling a targeting/
 * fire-control interface. Static: one outlined chip per label and an
 * accent rule above (see `shell.css`); never a ticker or any motion. The
 * words are the same as before; the separators became chips, and the
 * plain spaces between them keep the text readable for assistive
 * technology.
 */
export function SafetyBanner({ variant = "synthetic" }: { variant?: "synthetic" | "local-network" }) {
  if (variant === "local-network") {
    // The local network view carries its own labels, never the synthetic ones (ADR-0018 amendment
    // 2026-11-22): this data is the owner's own, imported from a file, and stays on this machine.
    return (
      <div className="safety-banner" role="status">
        <strong className="safety-banner__chip">LOCAL NETWORK DATA</strong>{" "}
        <strong className="safety-banner__chip">RESEARCH / CAPSTONE</strong>{" "}
        <strong className="safety-banner__chip">NON-OPERATIONAL</strong>{" "}
        <span className="safety-banner__text">
          your own network, imported from a file; it stays on this machine; decision support only.
        </span>
      </div>
    );
  }
  return (
    <div className="safety-banner" role="status">
      <strong className="safety-banner__chip">SYNTHETIC DATA</strong>{" "}
      <strong className="safety-banner__chip">RESEARCH / CAPSTONE</strong>{" "}
      <strong className="safety-banner__chip">NON-OPERATIONAL</strong>{" "}
      <span className="safety-banner__text">no real-world targeting or decision authority.</span>
    </div>
  );
}
