import { useEffect, useState } from "react";
import { Link } from "react-router";

import { getNetworkMode, type NetworkDiscoveryMode } from "../api/network";
import { isDataMode } from "../api/networkMode";

/**
 * The dashboard's network-discovery mode label (ADR-0018 amendment 2026-11-22, 18E). Always says
 * which mode the backend is in; only when the mode is `passive` or `active` does it offer the way to the local
 * network view. When the mode is `off` (the default) no link and no topology page exist. If the mode
 * cannot be read (an older backend, no connection) nothing is shown: the label never guesses.
 */
function modeText(mode: NetworkDiscoveryMode): string {
  if (mode === "active") {
    return "Active (this application can scan your own network when you start a scan)";
  }
  return mode === "passive" ? "Passive (imports only)" : "Off";
}

export function NetworkDiscoveryLabel() {
  const [mode, setMode] = useState<NetworkDiscoveryMode | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getNetworkMode(controller.signal)
      .then((response) => setMode(response.mode))
      .catch(() => {
        // Quiet by design: an unreadable mode shows no label.
      });
    return () => controller.abort();
  }, []);

  if (mode === null) {
    return null;
  }

  return (
    <p className="network-discovery" data-mode={mode}>
      <span className="network-discovery__label">Network discovery</span>
      <span className="network-discovery__mode">{modeText(mode)}</span>
      {isDataMode(mode) ? (
        <Link className="network-discovery__link" to="/network">
          Open the local network view
        </Link>
      ) : (
        <span className="network-discovery__note">No network data is read or shown.</span>
      )}
    </p>
  );
}
