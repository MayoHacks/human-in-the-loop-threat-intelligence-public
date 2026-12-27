"""Pure citation and claim-evidence-link construction/validation (ADR-0013,
Task 5A-4B, plan section I/J).

Accepts only already-loaded ``EvidenceChunk``/``RankedEvidenceItem`` plain
arguments -- no repository Protocol or ``app.services`` import (verified by
``backend/tests/unit/claims/test_architecture_boundary.py``). The one I/O
step section I's "Enforced rules" paragraph requires -- resolving a
citation's ``chunk_id`` via ``EvidenceChunkRepository`` at claim-build time
-- happens in ``app.services.claims``, which passes the already-loaded
``EvidenceChunk`` into ``build_citation``/``build_citations_for_bundle``
below.

Ownership enforcement performed here (both independently tested, per plan
section I): a citation's chunk must belong to the same ``scenario_id`` AND
``dataset_snapshot_id`` the claim/packet is being built for -- cross-
scenario and cross-snapshot citations are both rejected, as two
independently checked conditions. ``quoted_excerpt`` must be an exact
substring of the cited chunk's stored ``content`` -- checked here, at
build time, not merely assumed.
"""

from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from app.schemas.claims import ClaimEvidenceLink, EvidenceCitation
from app.schemas.enums import ClaimEvidenceRelationship
from app.schemas.evidence_corpus import EvidenceChunk
from app.schemas.provenance import Provenance
from app.schemas.retrieval import RankedEvidenceItem

_DEFAULT_EXCERPT_MAX_LENGTH = 240


def select_excerpt(content: str, *, max_length: int = _DEFAULT_EXCERPT_MAX_LENGTH) -> str:
    """Deterministic excerpt selection: the first ``max_length`` characters
    of ``content``, stripped of surrounding whitespace. Always a substring of
    ``content`` by construction -- callers needing a deliberately mismatched
    excerpt (for a rejection test) must construct one independently, never
    via this helper."""
    return content[:max_length].strip()


def build_citation(
    *,
    citation_id: UUID,
    chunk: EvidenceChunk,
    item: RankedEvidenceItem,
    quoted_excerpt: str,
    expected_dataset_snapshot_id: UUID,
    expected_scenario_id: UUID,
    created_at: datetime,
    provenance: Provenance,
) -> EvidenceCitation:
    """Builds one ``EvidenceCitation`` grounded in ``chunk``, validating
    (before construction) that:

    1. ``quoted_excerpt`` is an exact substring of ``chunk.content``.
    2. ``chunk.dataset_snapshot_id``/``chunk.scenario_id`` agree with
       ``expected_dataset_snapshot_id``/``expected_scenario_id`` --
       cross-snapshot and cross-scenario rejection are independently
       checked conditions (plan section I).

    Raises ``ValueError`` (a construction-time domain-validation failure,
    the same category every other pure-module aggregate-invariant check in
    this codebase raises) on any disagreement -- no citation is ever
    constructed from a mismatched chunk.
    """
    if quoted_excerpt not in chunk.content:
        raise ValueError(
            f"quoted_excerpt {quoted_excerpt!r} is not an exact substring of chunk "
            f"{chunk.evidence_chunk_id}'s stored content."
        )
    if chunk.dataset_snapshot_id != expected_dataset_snapshot_id:
        raise ValueError(
            f"EvidenceChunk {chunk.evidence_chunk_id} belongs to dataset_snapshot_id "
            f"{chunk.dataset_snapshot_id}, which does not match the expected "
            f"dataset_snapshot_id {expected_dataset_snapshot_id} -- cross-snapshot citation "
            "rejected."
        )
    if chunk.scenario_id != expected_scenario_id:
        raise ValueError(
            f"EvidenceChunk {chunk.evidence_chunk_id} belongs to scenario_id "
            f"{chunk.scenario_id}, which does not match the expected scenario_id "
            f"{expected_scenario_id} -- cross-scenario citation rejected."
        )
    return EvidenceCitation(
        citation_id=citation_id,
        chunk_id=chunk.evidence_chunk_id,
        document_id=chunk.evidence_document_id,
        quoted_excerpt=quoted_excerpt,
        source_chunk_checksum=chunk.content_checksum,
        retrieval_score=item.score,
        classification=item.classification,
        provenance=provenance,
        created_at=created_at,
    )


def build_citations_for_bundle(
    *,
    items: list[RankedEvidenceItem],
    chunks_by_id: dict[UUID, EvidenceChunk],
    expected_dataset_snapshot_id: UUID,
    expected_scenario_id: UUID,
    created_at: datetime,
    provenance_factory: Callable[[UUID], Provenance],
    citation_id_factory: Callable[[], UUID],
) -> list[EvidenceCitation]:
    """Builds one ``EvidenceCitation`` per ``items`` entry, in ``items``
    order (the bundle's own persisted rank order) -- citations are
    constructed **only** from bundle members (``items``), never from any
    chunk outside the bundle, since this function has no other source of
    chunks to draw from. Raises ``KeyError`` if an item's ``evidence_chunk_id``
    is missing from ``chunks_by_id`` (the caller's resolution step failed to
    supply it) -- ``app.services.claims`` resolves every item's chunk via
    ``EvidenceChunkRepository`` before calling this function, so this should
    never occur in production use.
    """
    citations: list[EvidenceCitation] = []
    for item in items:
        chunk = chunks_by_id[item.evidence_chunk_id]
        citation_id = citation_id_factory()
        citations.append(
            build_citation(
                citation_id=citation_id,
                chunk=chunk,
                item=item,
                quoted_excerpt=select_excerpt(chunk.content),
                expected_dataset_snapshot_id=expected_dataset_snapshot_id,
                expected_scenario_id=expected_scenario_id,
                created_at=created_at,
                provenance=provenance_factory(citation_id),
            )
        )
    return citations


def build_links_for_claim(
    *,
    claim_id: UUID,
    supporting_citation_ids: list[UUID],
    contradicting_citation_ids: list[UUID],
    link_version: str,
    created_at: datetime,
    provenance_factory: Callable[[UUID], Provenance],
    link_id_factory: Callable[[], UUID],
) -> list[ClaimEvidenceLink]:
    """Builds one ``ClaimEvidenceLink`` per citation id named on a claim: a
    ``SUPPORTS`` link for each of ``supporting_citation_ids``, a
    ``CONTRADICTS`` link for each of ``contradicting_citation_ids`` -- in
    that order (supporting links first, then contradicting), so
    contradicting citations are never silently dropped from the resulting
    link set (plan section I's "contradicting citations are always
    preserved" rule)."""
    links: list[ClaimEvidenceLink] = []
    for citation_id in supporting_citation_ids:
        link_id = link_id_factory()
        links.append(
            ClaimEvidenceLink(
                link_id=link_id,
                claim_id=claim_id,
                citation_id=citation_id,
                relationship=ClaimEvidenceRelationship.SUPPORTS,
                link_version=link_version,
                provenance=provenance_factory(link_id),
                created_at=created_at,
            )
        )
    for citation_id in contradicting_citation_ids:
        link_id = link_id_factory()
        links.append(
            ClaimEvidenceLink(
                link_id=link_id,
                claim_id=claim_id,
                citation_id=citation_id,
                relationship=ClaimEvidenceRelationship.CONTRADICTS,
                link_version=link_version,
                provenance=provenance_factory(link_id),
                created_at=created_at,
            )
        )
    return links
