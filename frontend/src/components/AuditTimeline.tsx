import type { AuditEvent } from "../api/audit";
import { formatTimestampUtc } from "../utils/format";

export interface AuditTimelineProps {
  /** Already-fetched, server-ordered (ascending `(occurred_at, event_id)`)
   * audit events for one assessment. This component never fetches and
   * never re-sorts -- it renders in the order given. */
  events: AuditEvent[];
  /** Lets the caller choose the correct heading level for wherever this
   * component is placed in the page's heading outline (e.g. `h3` if it is
   * one of the detail page's own top-level sections, `h4` if nested inside
   * one). Defaults to `h3`. The `aria-labelledby`/`id` pairing stays fixed
   * regardless of the chosen tag. */
  headingLevel?: "h3" | "h4";
  /** When set, a dashed final step with this text marks the current state ("Awaiting human review
   * (no decision recorded yet)"). It is the current state, never an invented future event. */
  pendingLabel?: string | null;
}

/**
 * Renders a bounded, read-only, chronological list of `AuditEvent` rows for
 * one assessment. Deliberately never renders `details` (a `dict[str,str]`,
 * internal/debug-shaped) or the raw `provenance` object verbatim -- neither
 * is required display content per this task's field classification.
 */
export function AuditTimeline({ events, headingLevel = "h3", pendingLabel = null }: AuditTimelineProps) {
  const Heading = headingLevel;

  return (
    <section aria-labelledby="audit-timeline-heading" className="audit-timeline">
      <Heading id="audit-timeline-heading">Assessment Audit History</Heading>

      {events.length === 0 ? (
        <p role="status">No audit history recorded for this assessment.</p>
      ) : (
        <ol className="history-stepper">
          {events.map((event, index) => (
            <li
              key={event.event_id}
              className={
                pendingLabel === null && index === events.length - 1
                  ? "history-step history-step--current"
                  : "history-step"
              }
            >
              <details>
                <summary>
                  <strong>{event.action}</strong>
                  <time dateTime={event.occurred_at}>{formatTimestampUtc(event.occurred_at)}</time>
                </summary>
                <p>
                  Actor: {event.actor} ({event.actor_type})
                </p>
                {event.reason !== null && <p>Reason: {event.reason}</p>}
                {(event.previous_state !== null || event.new_state !== null) && (
                  <p>
                    {event.previous_state ?? "(unknown)"} &rarr; {event.new_state ?? "(unknown)"}
                  </p>
                )}
              </details>
            </li>
          ))}
          {pendingLabel !== null && (
            <li className="history-step history-step--pending">
              <p className="history-step__label">{pendingLabel}</p>
            </li>
          )}
        </ol>
      )}
    </section>
  );
}
