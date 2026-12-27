import type { HumanReviewPacket } from "../api/reviewPacket";
import { SECTION_IDS, type SectionIndices } from "../utils/detailSections";
import { AnalystNarrativeSection } from "./AnalystNarrativeSection";
import { EvidenceSection } from "./EvidenceSection";
import { SectionIndex } from "./SectionIndex";
import { VerificationSection } from "./VerificationSection";

export interface ReviewPacketSectionProps {
  /** The caller (a future checkpoint) is responsible for only rendering
   * this component once `packet` is successfully loaded and non-null --
   * this component never handles loading/error/null states itself. */
  packet: HumanReviewPacket;
  /** The 01 to 08 labels for this packet's section and the three inside it; none shown when absent. */
  sectionIndices?: SectionIndices;
}

/**
 * The visible container proving the whole packet composition is
 * machine-generated and non-authoritative. Deliberately NEVER renders
 * `packet.decision`/`reviewer_id`/`rationale`/`decided_at` (a FROZEN
 * build-time snapshot -- rule 3) and NEVER renders `packet.
 * current_human_review` either: the current human disposition surface
 * remains exclusively `HumanDispositionSummary` (fed from `/reviews`) --
 * this component does not duplicate or conflict with it.
 */
export function ReviewPacketSection({ packet, sectionIndices }: ReviewPacketSectionProps) {
  return (
    <section
      id={SECTION_IDS.packet}
      aria-labelledby="review-packet-heading"
      className="review-packet-section"
    >
      <h3 id="review-packet-heading">
        <SectionIndex value={sectionIndices?.packet} />
        Machine-Generated Review Packet Composition
      </h3>
      <p className="review-packet-section__caption">
        Composed from claims, evidence, and machine-generated analysis. Non-authoritative.
      </p>

      {packet.should_abstain && (
        <div className="review-packet-section__abstention">
          <p>This packet&apos;s composition abstained from full analysis.</p>
          {packet.abstention_reason_codes.length > 0 && (
            <ul>
              {packet.abstention_reason_codes.map((code) => (
                <li key={code}>{code}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <EvidenceSection
        claims={packet.claims}
        citations={packet.citations}
        links={packet.links}
        supportingEvidenceCount={packet.supporting_evidence_count}
        contradictingEvidenceCount={packet.contradicting_evidence_count}
        sectionIndex={sectionIndices?.evidence}
      />
      <AnalystNarrativeSection
        analystOutput={packet.analyst_output}
        availability={packet.analyst_composition_availability}
        sectionIndex={sectionIndices?.narrative}
      />
      <VerificationSection
        verificationResult={packet.verification_result}
        sectionIndex={sectionIndices?.verification}
      />

      <p className="review-packet-section__disclosure">{packet.disclosure}</p>
    </section>
  );
}
