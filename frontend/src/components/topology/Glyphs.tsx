import type { ReactElement } from "react";

import type { NetworkAssetStatus } from "../../api/networkAssessment";
import { statusLabel } from "../../utils/topology/assessment";

/** Original stroke-only device icons on a 24 x 24 grid. Decorative: the type is always also in text. */
const ICONS: Record<string, ReactElement> = {
  router_gateway: (
    <>
      <rect x="3" y="13" width="18" height="7" rx="1.5" />
      <path d="M7 13V8M17 13V8M12 13V5" />
      <circle cx="7" cy="16.5" r=".6" />
      <circle cx="11" cy="16.5" r=".6" />
    </>
  ),
  network_device: (
    <>
      <rect x="2.5" y="8" width="19" height="9" rx="1.5" />
      <path d="M6 12v2M9 12v2M12 12v2M15 12v2M18 12v2" />
    </>
  ),
  server: (
    <>
      <rect x="4" y="4" width="16" height="7" rx="1.5" />
      <rect x="4" y="13" width="16" height="7" rx="1.5" />
      <circle cx="7.5" cy="7.5" r=".7" />
      <circle cx="7.5" cy="16.5" r=".7" />
    </>
  ),
  workstation: (
    <>
      <rect x="3" y="5" width="18" height="11" rx="1.5" />
      <path d="M9 20h6M12 16v4" />
    </>
  ),
  printer: (
    <>
      <path d="M7 9V4h10v5" />
      <rect x="3.5" y="9" width="17" height="8" rx="1.5" />
      <rect x="7" y="14" width="10" height="6" rx=".8" />
    </>
  ),
  camera: (
    <>
      <rect x="3" y="7" width="14" height="10" rx="1.5" />
      <path d="M17 11l4-2v6l-4-2z" />
      <circle cx="10" cy="12" r="2.5" />
    </>
  ),
  other_iot: (
    <>
      <rect x="7" y="7" width="10" height="10" rx="1.5" />
      <path d="M10 4v3M14 4v3M10 17v3M14 17v3M4 10h3M4 14h3M17 10h3M17 14h3" />
    </>
  ),
  unknown: (
    <>
      <rect x="4" y="4" width="16" height="16" rx="2" strokeDasharray="3 2.5" />
      <path d="M9.6 9.6a2.4 2.4 0 1 1 3.4 2.2c-.7.4-1 .9-1 1.6M12 16.6v.1" />
    </>
  ),
};

/** The icon's drawing alone, for placing inside an outer SVG (the map). */
export function TypeGlyph({ type }: { type: string }) {
  return (
    <g fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      {ICONS[type] ?? ICONS.unknown}
    </g>
  );
}

export function TypeIcon({ type, size = 18 }: { type: string; size?: number }) {
  return (
    <svg
      className="topo-icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      aria-hidden="true"
      focusable="false"
    >
      <TypeGlyph type={type} />
    </svg>
  );
}

/** A distinct shape and glyph per status, centred on 0,0 and about 16 px: color is never the only signal. */
export function MarkShape({ status }: { status: string }) {
  switch (status) {
    case "bad":
      return (
        <>
          <polygon points="-3.5,-8 3.5,-8 8,-3.5 8,3.5 3.5,8 -3.5,8 -8,3.5 -8,-3.5" />
          <path className="glyph" d="M-3.2 -3.2L3.2 3.2M3.2 -3.2L-3.2 3.2" />
        </>
      );
    case "suspicious":
      return (
        <>
          <polygon points="0,-8.5 8.5,6.5 -8.5,6.5" />
          <path className="glyph" d="M0 -3V2M0 4.6v.1" />
        </>
      );
    case "good":
      return (
        <>
          <circle r="8" />
          <path className="glyph" d="M-3.6 .3L-1 3 3.8 -2.6" />
        </>
      );
    case "normal":
      return (
        <>
          <circle r="8" />
          <path className="glyph" d="M-3.2 0H3.2" />
        </>
      );
    default:
      return (
        <>
          <circle r="8" strokeDasharray="3 2.2" />
          <path className="glyph" d="M-2.2 -2.4a2.3 2.3 0 1 1 3.3 2c-.7.4-1 .8-1 1.5M0 4.8v.1" />
        </>
      );
  }
}

export function StatusMark({ status, size = 16 }: { status: string; size?: number }) {
  return (
    <svg
      className={`topo-mark topo-mark--${status}`}
      width={size}
      height={size}
      viewBox="-9.5 -9.5 19 19"
      aria-hidden="true"
      focusable="false"
    >
      <MarkShape status={status} />
    </svg>
  );
}

/** Marker and text together: the status is always named in words. */
export function StatusBadge({ status }: { status: NetworkAssetStatus | string }) {
  return (
    <span className={`topo-status topo-status--${status}`}>
      <StatusMark status={status} />
      {statusLabel(status)}
    </span>
  );
}
