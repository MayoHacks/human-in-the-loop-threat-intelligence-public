import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { makeEvidenceCitation } from "../test/factories";
import { CitationList } from "./CitationList";

describe("CitationList", () => {
  test("renders quoted excerpt, classification, score, and compact document/chunk ids", () => {
    const citation = makeEvidenceCitation({
      quoted_excerpt: "Repeated contact attempts observed in synthetic logs.",
      classification: "synthetic_open_source",
      retrieval_score: 0.834,
      document_id: "ffffffff-0000-0000-0000-000000000001",
      chunk_id: "eeeeeeee-0000-0000-0000-000000000001",
    });

    render(<CitationList citations={[citation]} />);

    expect(
      screen.getByText(/repeated contact attempts observed in synthetic logs/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/synthetic_open_source/)).toBeInTheDocument();
    expect(screen.getByText(/0\.83/)).toBeInTheDocument();
    expect(screen.getByText(/ffffffff/)).toBeInTheDocument();
    expect(screen.getByText(/eeeeeeee/)).toBeInTheDocument();
  });

  test("renders a relationship label when provided, and omits it when not", () => {
    const citation = makeEvidenceCitation({ citation_id: "citation-1" });

    const { rerender } = render(
      <CitationList
        citations={[citation]}
        relationshipByCitationId={{ "citation-1": "supports" }}
      />,
    );
    expect(screen.getByText(/relationship: supports/i)).toBeInTheDocument();

    rerender(<CitationList citations={[citation]} />);
    expect(screen.queryByText(/relationship:/i)).not.toBeInTheDocument();
  });

  test("renders whatever relationship string is given, not only supports/contradicts", () => {
    const citation = makeEvidenceCitation({ citation_id: "citation-1" });

    render(
      <CitationList
        citations={[citation]}
        relationshipByCitationId={{ "citation-1": "related_context" }}
      />,
    );

    expect(screen.getByText(/relationship: related_context/i)).toBeInTheDocument();
  });

  test("a hostile quoted_excerpt string renders as inert text, never an executed element", () => {
    const hostile = '<img src=x onerror=alert(1)>';
    const citation = makeEvidenceCitation({ quoted_excerpt: hostile });

    const { container } = render(<CitationList citations={[citation]} />);

    expect(screen.getByText(hostile)).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });

  test("renders nothing (no <ul>) for an empty citations array", () => {
    const { container } = render(<CitationList citations={[]} />);

    expect(container.querySelector("ul")).toBeNull();
  });
});
