import type { AnalystCompositionAvailability, AnalystOutput } from "../api/reviewPacket";
import { SECTION_IDS } from "../utils/detailSections";
import { humanizeToken } from "../utils/labels";
import { SectionIndex } from "./SectionIndex";

export interface AnalystNarrativeSectionProps {
  analystOutput: AnalystOutput | null;
  availability: AnalystCompositionAvailability;
  /** The 01 to 08 label for this section; none shown when absent. */
  sectionIndex?: string;
}

/** Splits a segment's `text` on blank-line paragraph boundaries into plain
 * `<p>` blocks -- never a Markdown parser, never `dangerouslySetInnerHTML`.
 * Falls back to the whole (trimmed) string as a single paragraph if no
 * blank-line boundary is present. */
function toParagraphs(text: string): string[] {
  const blocks = text
    .split(/\n{2,}/)
    .map((block) => block.trim())
    .filter((block) => block.length > 0);
  return blocks.length > 0 ? blocks : [text];
}

/**
 * Renders one packet's machine-generated analyst narrative. Always
 * expanded (no `<details>` -- bounded/short content, per plan). Never
 * attempts to reconstruct narrative content from `claims`/verification/
 * other packet fields when `availability` withholds it (rules 17/18) --
 * the `"agent_narrative_unavailable"` fail-closed state renders a fixed,
 * bounded message and nothing more.
 */
export function AnalystNarrativeSection({
  analystOutput,
  availability,
  sectionIndex,
}: AnalystNarrativeSectionProps) {
  return (
    <div id={SECTION_IDS.narrative} className="analyst-narrative-section">
      <h3>
        <SectionIndex value={sectionIndex} />
        Machine-Generated Analyst Narrative
      </h3>
      <p className="analyst-narrative-section__caption">
        Machine-generated analysis. Non-authoritative. Synthetic research content.
      </p>

      {availability === "not_generated" && (
        <p role="status">No analyst narrative has been generated for this packet yet.</p>
      )}

      {availability === "agent_narrative_unavailable" && (
        <p role="status">
          An analyst narrative was attempted for this packet but is not available for display.
        </p>
      )}

      {availability === "available" && analystOutput === null && (
        // Defensive fallback only: per the backend contract,
        // `analyst_composition_availability === "available"` guarantees a
        // non-null `analyst_output`. This branch should never execute in
        // practice, but rendering the same bounded "not generated" copy
        // here (rather than nothing, or an error) keeps this component's
        // output total over its own prop-type domain.
        <p role="status">No analyst narrative has been generated for this packet yet.</p>
      )}

      {availability === "available" && analystOutput !== null && (
        <>
          {analystOutput.should_abstain && (
            <div className="analyst-narrative-section__abstention">
              <p>This analysis abstained from a full narrative.</p>
              {analystOutput.abstention_reason_codes.length > 0 && (
                <ul>
                  {analystOutput.abstention_reason_codes.map((code) => (
                    <li key={code}>{code}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {/* `segments` is already server-ordered by `sequence_index` --
              never re-sorted client-side. One heading per segment (rather
              than grouping consecutive same-kind segments under a single
              heading) is the simpler of the two options the spec allows,
              and keeps each segment's `segment_kind` label unambiguous
              even if two non-consecutive segments share a kind. */}
          {analystOutput.segments.map((segment) => (
            <div key={segment.segment_id} className="analyst-narrative-section__segment">
              <h4 title={segment.segment_kind}>{humanizeToken(segment.segment_kind)}</h4>
              {toParagraphs(segment.text).map((paragraph, index) => (
                <p key={index}>{paragraph}</p>
              ))}
            </div>
          ))}
        </>
      )}
    </div>
  );
}
