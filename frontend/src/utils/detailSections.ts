/**
 * The detail page's sections, in reading order, for the section rail and the 01 to 08 labels on
 * each section (design-spec.md, "Section panels and headings" and "Section rail"). The packet and
 * the three sections inside it exist only when a review packet has been built, so the list and
 * the indices follow what is actually on the page.
 */

export const SECTION_IDS = {
  assessment: "section-assessment",
  packet: "section-packet",
  evidence: "section-evidence",
  narrative: "section-narrative",
  verification: "section-verification",
  provenance: "section-provenance",
  humanReview: "section-human-review",
  audit: "section-audit",
} as const;

export type SectionKey = keyof typeof SECTION_IDS;

export interface RailSection {
  key: SectionKey;
  id: string;
  label: string;
  /** A two-digit position, "01" and up, matching the label shown on the section itself. */
  index: string;
}

const LABELS: Readonly<Record<SectionKey, string>> = {
  assessment: "Assessment",
  packet: "Packet",
  evidence: "Evidence",
  narrative: "Narrative",
  verification: "Verification",
  provenance: "Provenance",
  humanReview: "Human review",
  audit: "Audit",
};

const ORDER: readonly SectionKey[] = [
  "assessment",
  "packet",
  "evidence",
  "narrative",
  "verification",
  "provenance",
  "humanReview",
  "audit",
];

const PACKET_KEYS: ReadonlySet<SectionKey> = new Set([
  "packet",
  "evidence",
  "narrative",
  "verification",
]);

export function buildRailSections(hasPacket: boolean): RailSection[] {
  return ORDER.filter((key) => hasPacket || !PACKET_KEYS.has(key)).map((key, position) => ({
    key,
    id: SECTION_IDS[key],
    label: LABELS[key],
    index: String(position + 1).padStart(2, "0"),
  }));
}

export type SectionIndices = Readonly<Partial<Record<SectionKey, string>>>;

export function indicesOf(sections: readonly RailSection[]): SectionIndices {
  return Object.fromEntries(sections.map((section) => [section.key, section.index]));
}
