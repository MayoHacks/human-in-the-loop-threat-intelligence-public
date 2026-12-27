import { render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, test } from "vitest";

import { makeAnalysisClaim, makeClaimEvidenceLink, makeEvidenceCitation } from "../test/factories";
import { EvidenceSection } from "./EvidenceSection";

describe("EvidenceSection", () => {
  test('renders "No evidence composed for this packet." when claims and citations are both empty', () => {
    render(
      <EvidenceSection
        claims={[]}
        citations={[]}
        links={[]}
        supportingEvidenceCount={0}
        contradictingEvidenceCount={0}
      />,
    );

    expect(screen.getByText(/no evidence composed for this packet/i)).toBeInTheDocument();
  });

  test("groups two linked citations under their claim, and shows insufficient_support_reason only when has_sufficient_support is false", () => {
    const claim = makeAnalysisClaim({
      claim_id: "claim-1",
      claim_text: "Elevated contact frequency.",
      has_sufficient_support: false,
      insufficient_support_reason: "Only one independent source corroborates this claim.",
    });
    const citationA = makeEvidenceCitation({
      citation_id: "citation-a",
      quoted_excerpt: "Excerpt A",
    });
    const citationB = makeEvidenceCitation({
      citation_id: "citation-b",
      quoted_excerpt: "Excerpt B",
    });
    const linkA = makeClaimEvidenceLink({
      link_id: "link-a",
      claim_id: "claim-1",
      citation_id: "citation-a",
      relationship: "supports",
    });
    const linkB = makeClaimEvidenceLink({
      link_id: "link-b",
      claim_id: "claim-1",
      citation_id: "citation-b",
      relationship: "contradicts",
    });

    render(
      <EvidenceSection
        claims={[claim]}
        citations={[citationA, citationB]}
        links={[linkA, linkB]}
        supportingEvidenceCount={1}
        contradictingEvidenceCount={1}
      />,
    );

    expect(screen.getByText(/elevated contact frequency/i)).toBeInTheDocument();
    expect(screen.getByText(/excerpt a/i)).toBeInTheDocument();
    expect(screen.getByText(/excerpt b/i)).toBeInTheDocument();
    expect(
      screen.getByText(/only one independent source corroborates this claim/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/other cited evidence/i)).not.toBeInTheDocument();
  });

  test("does not show insufficient_support_reason when has_sufficient_support is true", () => {
    const claim = makeAnalysisClaim({
      has_sufficient_support: true,
      insufficient_support_reason: null,
    });

    render(
      <EvidenceSection
        claims={[claim]}
        citations={[]}
        links={[]}
        supportingEvidenceCount={0}
        contradictingEvidenceCount={0}
      />,
    );

    expect(screen.queryByText(/insufficient support/i)).not.toBeInTheDocument();
  });

  test("an orphaned citation with no link renders once under 'Other cited evidence' and not duplicated under any claim", () => {
    const claim = makeAnalysisClaim({ claim_id: "claim-1" });
    const linkedCitation = makeEvidenceCitation({
      citation_id: "citation-linked",
      quoted_excerpt: "Linked excerpt",
    });
    const orphanedCitation = makeEvidenceCitation({
      citation_id: "citation-orphan",
      quoted_excerpt: "Orphaned excerpt",
    });
    const link = makeClaimEvidenceLink({
      claim_id: "claim-1",
      citation_id: "citation-linked",
    });

    render(
      <EvidenceSection
        claims={[claim]}
        citations={[linkedCitation, orphanedCitation]}
        links={[link]}
        supportingEvidenceCount={1}
        contradictingEvidenceCount={0}
      />,
    );

    expect(screen.getByText(/other cited evidence/i)).toBeInTheDocument();
    expect(screen.getAllByText(/orphaned excerpt/i)).toHaveLength(1);
    expect(screen.getAllByText(/linked excerpt/i)).toHaveLength(1);
  });

  test("a hostile claim_text/quoted_excerpt string renders as inert text, never an executed element", () => {
    const hostile = '<img src=x onerror=alert(1)>';
    const claim = makeAnalysisClaim({ claim_id: "claim-1", claim_text: hostile });
    const citation = makeEvidenceCitation({ citation_id: "citation-1", quoted_excerpt: hostile });
    const link = makeClaimEvidenceLink({ claim_id: "claim-1", citation_id: "citation-1" });

    const { container } = render(
      <EvidenceSection
        claims={[claim]}
        citations={[citation]}
        links={[link]}
        supportingEvidenceCount={1}
        contradictingEvidenceCount={0}
      />,
    );

    expect(screen.getAllByText(hostile).length).toBeGreaterThan(0);
    expect(container.querySelector("img")).toBeNull();
  });

  test("the expanded state has no detectable automated accessibility violations", async () => {
    const claim = makeAnalysisClaim({ claim_id: "claim-1" });
    const citation = makeEvidenceCitation({ citation_id: "citation-1" });
    const link = makeClaimEvidenceLink({ claim_id: "claim-1", citation_id: "citation-1" });

    const { container } = render(
      <EvidenceSection
        claims={[claim]}
        citations={[citation]}
        links={[link]}
        supportingEvidenceCount={1}
        contradictingEvidenceCount={0}
      />,
    );

    const detailsElement = container.querySelector("details");
    if (detailsElement !== null) {
      detailsElement.open = true;
    }

    const results = await axe(container);
    expect(results).toHaveNoViolations();
  });
});
