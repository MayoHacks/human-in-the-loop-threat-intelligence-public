import type { AnalysisClaim, ClaimEvidenceLink, EvidenceCitation } from "../api/reviewPacket";
import { SECTION_IDS } from "../utils/detailSections";
import { CitationList } from "./CitationList";
import { SectionIndex } from "./SectionIndex";

export interface EvidenceSectionProps {
  claims: AnalysisClaim[];
  citations: EvidenceCitation[];
  links: ClaimEvidenceLink[];
  /** Packet-level `supporting_evidence_count` -- the one place this
   * SUPPORTING-classified count is surfaced, per this checkpoint's field
   * taxonomy. */
  supportingEvidenceCount: number;
  /** Packet-level `contradicting_evidence_count`, same taxonomy note. */
  contradictingEvidenceCount: number;
  /** The 01 to 08 label shown in the summary; none shown when absent. */
  sectionIndex?: string;
}

/**
 * The packet's evidence/claims/citations composition. Never fetches, never
 * reads `Assessment.evidence_ids` (an unrelated id space). Wrapped in a
 * native `<details>` (collapsed by default -- potentially large content).
 *
 * Heading-hierarchy note: the visible `<summary>` text effectively serves
 * as this section's heading, but `<summary>` carries no heading role for
 * assistive technology / axe's heading-outline checks. Rather than rely on
 * `<summary>` alone, a `<h3>` with the same "Evidence" text is included but
 * visually hidden via the existing `.visually-hidden` utility class (the
 * same pattern `AssessmentTable`'s `<caption>` already uses) -- this keeps
 * the section correctly discoverable in the page's heading outline without
 * duplicating visible text or changing the `<summary>`'s own copy.
 */
export function EvidenceSection({
  claims,
  citations,
  links,
  supportingEvidenceCount,
  contradictingEvidenceCount,
  sectionIndex,
}: EvidenceSectionProps) {
  if (claims.length === 0 && citations.length === 0) {
    return (
      <div id={SECTION_IDS.evidence} className="evidence-section">
        <h3 className="visually-hidden">Evidence</h3>
        <p role="status">No evidence composed for this packet.</p>
      </div>
    );
  }

  const citationsById = new Map(citations.map((citation) => [citation.citation_id, citation]));
  const referencedCitationIds = new Set(links.map((link) => link.citation_id));
  const orphanedCitations = citations.filter(
    (citation) => !referencedCitationIds.has(citation.citation_id),
  );

  return (
    <div id={SECTION_IDS.evidence} className="evidence-section">
      <h3 className="visually-hidden">Evidence</h3>
      <details>
        <summary>
          <SectionIndex value={sectionIndex} />
          Evidence ({claims.length} claims, {citations.length} citations)
        </summary>

        <p>
          {supportingEvidenceCount} supporting / {contradictingEvidenceCount} contradicting evidence
          items
        </p>

        {claims.map((claim) => {
          const claimLinks = links.filter((link) => link.claim_id === claim.claim_id);
          const linkedCitations = claimLinks
            .map((link) => citationsById.get(link.citation_id))
            .filter((citation): citation is EvidenceCitation => citation !== undefined);
          const relationshipByCitationId: Record<string, string> = {};
          for (const link of claimLinks) {
            relationshipByCitationId[link.citation_id] = link.relationship;
          }

          return (
            <div key={claim.claim_id} className="evidence-section__claim">
              <p>{claim.claim_text}</p>
              <p>
                Claim type: {claim.claim_type} &middot; Support level: {claim.support_level}
              </p>
              {!claim.has_sufficient_support && claim.insufficient_support_reason !== null && (
                <p className="evidence-section__caveat">
                  Insufficient support: {claim.insufficient_support_reason}
                </p>
              )}
              <CitationList
                citations={linkedCitations}
                relationshipByCitationId={relationshipByCitationId}
              />
            </div>
          );
        })}

        {orphanedCitations.length > 0 && (
          <div className="evidence-section__orphaned">
            <h4>Other cited evidence</h4>
            <CitationList citations={orphanedCitations} />
          </div>
        )}
      </details>
    </div>
  );
}
