"""Claim/citation/link construction I/O composition (ADR-0013, Task 5A-4B).

Performs the one I/O step ``app.claims.citation``/``app.claims
.review_packet`` deliberately cannot perform themselves (resolving each
cited chunk via ``EvidenceChunkRepository``), then delegates all actual
construction to the pure functions in ``app.claims.citation``/``app.claims
.review_packet`` -- this module is the service-layer boundary those pure
modules' own docstrings describe, not a second construction mechanism.

Not itself a full application service with its own audit trail --
``BuildHumanReviewPacket`` (``app.services.review_packet``) is the one
state-changing, audited service that calls this module's function as one
step of its own composition.
"""

from collections.abc import Callable
from datetime import datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.claims.citation import build_citations_for_bundle, build_links_for_claim
from app.claims.review_packet import construct_claims, construct_claims_for_rules_assessment
from app.repositories.retrieval_interfaces import EvidenceChunkRepository
from app.schemas.assessment import Assessment
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation
from app.schemas.enums import ExplanationKind
from app.schemas.explanation import ExplanationPacket
from app.schemas.provenance import Provenance
from app.schemas.retrieval import EvidenceBundle

_CLAIM_PROVENANCE_SOURCE_SYSTEM = "deterministic-claim-generator"
_LINK_VERSION = "claim-evidence-link-v1"


class _GeneratedId(BaseModel):
    """A single fresh id, produced via a ``default_factory=uuid4`` field --
    mirrors ``app.services.explanation``'s/``app.services.retrieval``'s
    identical ``_GeneratedId``/``_new_id`` indirection, so this module never
    contains a bare, directly-called uuid4 (see
    ``tests/api/test_determinism_guard.py``)."""

    model_config = ConfigDict(frozen=True)

    value: UUID = Field(default_factory=uuid4)


def _new_id() -> UUID:
    return _GeneratedId().value


def _claim_provenance(created_at: datetime) -> Callable[[UUID], Provenance]:
    def _factory(record_id: UUID) -> Provenance:
        return Provenance(
            source_system=_CLAIM_PROVENANCE_SOURCE_SYSTEM,
            source_id=str(record_id),
            retrieved_or_ingested_at=created_at,
        )

    return _factory


async def resolve_claims_citations_and_links(
    *,
    evidence_chunks: EvidenceChunkRepository,
    explanation: ExplanationPacket,
    evidence_bundle: EvidenceBundle,
    assessment: Assessment | None,
    created_at: datetime,
) -> tuple[list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]]:
    """Resolves every bundle item's ``EvidenceChunk`` (I/O), then builds the
    complete claim/citation/link set for one ``BuildHumanReviewPacket`` call
    via the pure ``app.claims.citation``/``app.claims.review_packet``
    functions.

    ``dataset_snapshot_id``/``scenario_id`` used for claim construction and
    citation cross-scenario/cross-snapshot validation are drawn from
    ``evidence_bundle`` (always populated, exactly one snapshot/scenario per
    bundle -- Decision 2), never from ``explanation`` (nullable for the
    DETERMINISTIC_RULES family, per ``ExplanationPacket``'s own documented
    field-level note).
    """
    chunks_by_id = {
        item.evidence_chunk_id: await evidence_chunks.get(item.evidence_chunk_id)
        for item in evidence_bundle.items
    }

    citations = build_citations_for_bundle(
        items=evidence_bundle.items,
        chunks_by_id=chunks_by_id,
        expected_dataset_snapshot_id=evidence_bundle.dataset_snapshot_id,
        expected_scenario_id=evidence_bundle.scenario_id,
        created_at=created_at,
        provenance_factory=_claim_provenance(created_at),
        citation_id_factory=_new_id,
    )

    if explanation.explanation_kind == ExplanationKind.LOGISTIC_REGRESSION:
        claims = construct_claims(
            explanation=explanation,
            evidence_bundle=evidence_bundle,
            citations=citations,
            dataset_snapshot_id=evidence_bundle.dataset_snapshot_id,
            scenario_id=evidence_bundle.scenario_id,
            assessment_id=explanation.assessment_id,
            created_at=created_at,
            provenance_factory=_claim_provenance(created_at),
            claim_id_factory=_new_id,
        )
    else:
        assert assessment is not None
        claims = construct_claims_for_rules_assessment(
            assessment=assessment,
            evidence_bundle=evidence_bundle,
            citations=citations,
            dataset_snapshot_id=evidence_bundle.dataset_snapshot_id,
            scenario_id=evidence_bundle.scenario_id,
            created_at=created_at,
            provenance_factory=_claim_provenance(created_at),
            claim_id_factory=_new_id,
        )

    links: list[ClaimEvidenceLink] = []
    for claim in claims:
        links.extend(
            build_links_for_claim(
                claim_id=claim.claim_id,
                supporting_citation_ids=claim.supporting_citation_ids,
                contradicting_citation_ids=claim.contradicting_citation_ids,
                link_version=_LINK_VERSION,
                created_at=created_at,
                provenance_factory=_claim_provenance(created_at),
                link_id_factory=_new_id,
            )
        )

    return claims, citations, links
