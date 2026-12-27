import type { EvidenceCitation } from "../api/reviewPacket";
import { formatCompactId, formatScore } from "../utils/format";

export interface CitationListProps {
  citations: EvidenceCitation[];
  /** Optional, keyed by `citation_id`. Carries each citation's
   * `ClaimEvidenceLink.relationship` string so this list can label
   * supports/contradicts -- omitted entirely for citations with no known
   * link (e.g. the "Other cited evidence" orphaned case in
   * `EvidenceSection`). `relationship` is a plain backend `str`, not an
   * enum, so any string value is rendered as given (title-cased), never
   * assumed to be one of only two known values. */
  relationshipByCitationId?: Record<string, string>;
}

function labelForRelationship(relationship: string): string {
  if (relationship.length === 0) {
    return relationship;
  }
  return relationship.charAt(0).toUpperCase() + relationship.slice(1);
}

/**
 * Renders a bounded list of `EvidenceCitation` rows. `quoted_excerpt` is
 * untrusted display content, rendered via plain React interpolation only
 * (never `dangerouslySetInnerHTML`, never a Markdown-to-HTML renderer).
 * Never renders a clickable link -- `EvidenceCitation` carries no
 * URL-shaped field, so `document_id`/`chunk_id` are shown as plain,
 * compact-form identifiers only (locators, never secrets, never links).
 *
 * Renders nothing (not even a placeholder) for an empty `citations` array
 * -- an empty list has no content worth a placeholder message; the caller
 * (`EvidenceSection`) already owns the "no evidence at all" bounded state.
 */
export function CitationList({ citations, relationshipByCitationId }: CitationListProps) {
  if (citations.length === 0) {
    return null;
  }

  return (
    <ul className="citation-list">
      {citations.map((citation) => {
        const relationship = relationshipByCitationId?.[citation.citation_id];
        return (
          <li key={citation.citation_id}>
            <blockquote>{citation.quoted_excerpt}</blockquote>
            <p>
              Classification: {citation.classification} &middot; Retrieval score:{" "}
              {formatScore(citation.retrieval_score)}
            </p>
            <p>
              Document: {formatCompactId(citation.document_id)} &middot; Chunk:{" "}
              {formatCompactId(citation.chunk_id)}
            </p>
            {relationship !== undefined && <p>Relationship: {labelForRelationship(relationship)}</p>}
          </li>
        );
      })}
    </ul>
  );
}
