/**
 * Small, deterministic display-formatting helpers shared by the assessment
 * queue and detail views (Task 10C). Intentionally minimal -- no generic
 * formatting framework (ADR-0018 D18).
 */

/**
 * Formats an ISO-8601 timestamp string as an explicit UTC string (e.g.
 * `"2026-09-02 14:45 UTC"`), using `Intl.DateTimeFormat` with an explicit
 * `timeZone: "UTC"` -- never dependent on the runtime/test environment's
 * local timezone (matches the backend's own `UtcDatetime` domain type,
 * which is always UTC already).
 */
export function formatTimestampUtc(iso: string): string {
  const date = new Date(iso);
  const formatter = new Intl.DateTimeFormat("en-CA", {
    timeZone: "UTC",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
  const parts = formatter.formatToParts(date);
  const lookup = (type: Intl.DateTimeFormatPartTypes): string =>
    parts.find((part) => part.type === type)?.value ?? "";
  const datePart = `${lookup("year")}-${lookup("month")}-${lookup("day")}`;
  const timePart = `${lookup("hour")}:${lookup("minute")}`;
  return `${datePart} ${timePart} UTC`;
}

/**
 * Formats an ISO-8601 timestamp in the viewer's own time zone (the system setting), with the zone's
 * short name, e.g. `"2026-11-23 19:07 CST"`. Used for the local network pages, where the person
 * reading is the person who ran the scan. `timeZone` is for tests; leave it out to use the system's.
 */
export function formatTimestampLocal(iso: string, timeZone?: string): string {
  const date = new Date(iso);
  const formatter = new Intl.DateTimeFormat("en-US", {
    ...(timeZone === undefined ? {} : { timeZone }),
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZoneName: "short",
  });
  const parts = formatter.formatToParts(date);
  const lookup = (type: Intl.DateTimeFormatPartTypes): string =>
    parts.find((part) => part.type === type)?.value ?? "";
  const hour = lookup("hour") === "24" ? "00" : lookup("hour");
  return `${lookup("year")}-${lookup("month")}-${lookup("day")} ${hour}:${lookup("minute")} ${lookup("timeZoneName")}`;
}

/**
 * Formats a 0.0-1.0 risk/confidence score as a fixed 2-decimal plain
 * number string (e.g. `"0.62"`) -- deliberately never a percentage (see
 * `docs/architecture.md`'s Phase 10 section and ADR-0018 D16's
 * scenario-theming constraints: a percentage framing invites a
 * "probability of threat" reading this project's safety boundaries
 * caution against).
 */
export function formatScore(score: number): string {
  return score.toFixed(2);
}

/**
 * Returns the first 8 characters of a UUID string, for compact display in
 * the assessment queue. The full value must always remain available
 * alongside this (e.g. via a `title` attribute or the detail page
 * heading) -- an 8-character prefix is never, on its own, described as a
 * unique or authoritative identifier.
 */
export function formatCompactId(id: string): string {
  return id.slice(0, 8);
}
