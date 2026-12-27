"""Unit tests for ``app.claims.citation`` (ADR-0013, Task 5A-4B): citation
grounding (quoted-excerpt substring match), cross-scenario/cross-snapshot
citation rejection (two independently tested conditions, per plan section
I), citations-from-bundle-members-only, and claim-evidence-link
construction (SUPPORTS/CONTRADICTS, contradicting citations preserved).
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.claims.citation import (
    build_citation,
    build_citations_for_bundle,
    build_links_for_claim,
    select_excerpt,
)
from app.schemas.enums import ClaimEvidenceRelationship, EvidentiaryStance
from tests.unit.schemas.factories import (
    make_evidence_chunk,
    make_provenance,
    make_ranked_evidence_item,
)

_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _provenance_factory(_record_id: object) -> object:
    return make_provenance()


def test_select_excerpt_is_always_a_substring_and_deterministic() -> None:
    content = "A " * 200 + "trailing content."
    excerpt = select_excerpt(content)
    assert excerpt in content
    assert select_excerpt(content) == excerpt


def test_build_citation_succeeds_for_a_genuine_substring_excerpt() -> None:
    chunk = make_evidence_chunk(content="The quick brown fox jumps over the lazy dog.")
    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=chunk.evidence_document_id,
        classification=EvidentiaryStance.SUPPORTING,
    )
    citation = build_citation(
        citation_id=uuid4(),
        chunk=chunk,
        item=item,
        quoted_excerpt="quick brown fox",
        expected_dataset_snapshot_id=chunk.dataset_snapshot_id,
        expected_scenario_id=chunk.scenario_id,
        created_at=_TIME,
        provenance=make_provenance(),
    )
    assert citation.quoted_excerpt == "quick brown fox"
    assert citation.chunk_id == chunk.evidence_chunk_id
    assert citation.document_id == chunk.evidence_document_id
    assert citation.source_chunk_checksum == chunk.content_checksum
    assert citation.classification == EvidentiaryStance.SUPPORTING
    assert citation.is_synthetic is True


def test_build_citation_rejects_excerpt_not_a_substring_of_chunk_content() -> None:
    chunk = make_evidence_chunk(content="The quick brown fox jumps over the lazy dog.")
    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id, evidence_document_id=chunk.evidence_document_id
    )
    with pytest.raises(ValueError, match="not an exact substring"):
        build_citation(
            citation_id=uuid4(),
            chunk=chunk,
            item=item,
            quoted_excerpt="a sentence that never appears in the chunk",
            expected_dataset_snapshot_id=chunk.dataset_snapshot_id,
            expected_scenario_id=chunk.scenario_id,
            created_at=_TIME,
            provenance=make_provenance(),
        )


def test_build_citation_rejects_cross_snapshot_chunk() -> None:
    """Cross-snapshot rejection is independently tested from cross-scenario
    (plan section I): here scenario_id agrees but dataset_snapshot_id does
    not."""
    chunk = make_evidence_chunk(content="Fixture content for cross-snapshot rejection.")
    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id, evidence_document_id=chunk.evidence_document_id
    )
    with pytest.raises(ValueError, match="cross-snapshot citation rejected"):
        build_citation(
            citation_id=uuid4(),
            chunk=chunk,
            item=item,
            quoted_excerpt=select_excerpt(chunk.content),
            expected_dataset_snapshot_id=uuid4(),
            expected_scenario_id=chunk.scenario_id,
            created_at=_TIME,
            provenance=make_provenance(),
        )


def test_build_citation_rejects_cross_scenario_chunk() -> None:
    """Cross-scenario rejection is independently tested from cross-snapshot
    (plan section I): here dataset_snapshot_id agrees but scenario_id does
    not."""
    chunk = make_evidence_chunk(content="Fixture content for cross-scenario rejection.")
    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id, evidence_document_id=chunk.evidence_document_id
    )
    with pytest.raises(ValueError, match="cross-scenario citation rejected"):
        build_citation(
            citation_id=uuid4(),
            chunk=chunk,
            item=item,
            quoted_excerpt=select_excerpt(chunk.content),
            expected_dataset_snapshot_id=chunk.dataset_snapshot_id,
            expected_scenario_id=uuid4(),
            created_at=_TIME,
            provenance=make_provenance(),
        )


def test_build_citations_for_bundle_builds_one_citation_per_item_in_order() -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    chunk_a = make_evidence_chunk(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Chunk A content.",
    )
    chunk_b = make_evidence_chunk(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Chunk B content.",
    )
    item_a = make_ranked_evidence_item(
        evidence_chunk_id=chunk_a.evidence_chunk_id,
        evidence_document_id=chunk_a.evidence_document_id,
        rank=0,
        classification=EvidentiaryStance.SUPPORTING,
    )
    item_b = make_ranked_evidence_item(
        evidence_chunk_id=chunk_b.evidence_chunk_id,
        evidence_document_id=chunk_b.evidence_document_id,
        rank=1,
        classification=EvidentiaryStance.CONTRADICTING,
    )
    citation_ids = iter([uuid4(), uuid4()])
    citations = build_citations_for_bundle(
        items=[item_a, item_b],
        chunks_by_id={chunk_a.evidence_chunk_id: chunk_a, chunk_b.evidence_chunk_id: chunk_b},
        expected_dataset_snapshot_id=dataset_snapshot_id,
        expected_scenario_id=scenario_id,
        created_at=_TIME,
        provenance_factory=lambda _record_id: make_provenance(),
        citation_id_factory=lambda: next(citation_ids),
    )
    assert len(citations) == 2
    assert citations[0].chunk_id == chunk_a.evidence_chunk_id
    assert citations[0].classification == EvidentiaryStance.SUPPORTING
    assert citations[1].chunk_id == chunk_b.evidence_chunk_id
    assert citations[1].classification == EvidentiaryStance.CONTRADICTING


def test_build_links_for_claim_preserves_contradicting_citations_and_orders_supports_first() -> (
    None
):
    claim_id = uuid4()
    supporting = [uuid4(), uuid4()]
    contradicting = [uuid4()]
    link_ids = iter([uuid4(), uuid4(), uuid4()])
    links = build_links_for_claim(
        claim_id=claim_id,
        supporting_citation_ids=supporting,
        contradicting_citation_ids=contradicting,
        link_version="v1",
        created_at=_TIME,
        provenance_factory=lambda _record_id: make_provenance(),
        link_id_factory=lambda: next(link_ids),
    )
    assert [link.citation_id for link in links] == [*supporting, *contradicting]
    assert [link.relationship for link in links] == [
        ClaimEvidenceRelationship.SUPPORTS,
        ClaimEvidenceRelationship.SUPPORTS,
        ClaimEvidenceRelationship.CONTRADICTS,
    ]
    assert all(link.claim_id == claim_id for link in links)
    # Contradicting citation is never dropped from the resulting link set.
    assert contradicting[0] in [link.citation_id for link in links]
