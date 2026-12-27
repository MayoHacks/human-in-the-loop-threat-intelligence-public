"""Repository-contract tests for the Task 5A-4B ``ClaimRepository``/
``CitationRepository``/``HumanReviewPacketRepository`` (ADR-0013): ``add``
(ownership-then-checksum-then-write order), ``get``, ``get_for_assessment``,
plus the full field-by-field Decision-4 checksum-sensitivity test.

Written against the ``retrieval_bundle`` fixture (never a concrete adapter
class directly), so every repository-level test here runs identically
against both the in-memory and PostgreSQL adapters (adapter parity),
mirroring ``test_explanation_repository.py``'s/``test_retrieval_run_
repositories.py``'s shape.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import update

from app.adapters.memory import InMemoryReviewRepository
from app.adapters.memory_retrieval import (
    InMemoryHumanReviewPacketRepository,
    build_in_memory_retrieval_repository_bundle,
)
from app.adapters.postgres.retrieval_mappers import (
    recompute_bundle_checksum,
    recompute_content_checksum,
    recompute_explanation_checksum,
    recompute_human_review_packet_checksum,
)
from app.adapters.postgres.retrieval_repositories import PostgresHumanReviewPacketRepository
from app.db.claims_models import citations as citations_table
from app.repositories.errors import (
    ChecksumIntegrityError,
    DuplicateIdentifierError,
    OwnershipIntegrityError,
    RecordNotFoundError,
)
from app.repositories.retrieval_bundle import RetrievalRepositoryBundle
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.schemas.enums import (
    ClaimEvidenceRelationship,
    ClaimType,
    EvidenceReliability,
    EvidentiaryStance,
    ExplanationKind,
    ReviewStatus,
    RiskTier,
    RuleComponentKind,
)
from app.schemas.explanation import ExplanationPacket, RuleExplanationComponent
from app.schemas.provenance import Provenance
from app.schemas.review import HumanReview
from tests.contract.conftest import (
    EXPLANATION_TEST_ASSESSMENT_ID,
    EXPLANATION_TEST_REVIEW_RATIONALE,
    EXPLANATION_TEST_REVIEWED_AT,
    EXPLANATION_TEST_REVIEWER_ID,
)
from tests.unit.schemas.factories import (
    make_evidence_bundle,
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_provenance,
    make_ranked_evidence_item,
    make_retrieval_configuration,
    make_retrieval_run,
)

FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _provenance(**overrides: Any) -> Provenance:
    return make_provenance(**overrides)


class _Aggregate:
    def __init__(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
        *,
        dataset_snapshot_id: UUID,
        scenario_id: UUID,
        chunk_id: UUID,
        document_id: UUID,
    ) -> None:
        self.packet = packet
        self.claims = claims
        self.citations = citations
        self.links = links
        self.dataset_snapshot_id = dataset_snapshot_id
        self.scenario_id = scenario_id
        self.chunk_id = chunk_id
        self.document_id = document_id


async def _build_aggregate(
    retrieval_bundle: RetrievalRepositoryBundle,
    *,
    assessment_id: UUID = EXPLANATION_TEST_ASSESSMENT_ID,
    packet_overrides: dict[str, Any] | None = None,
) -> _Aggregate:
    """Builds and persists a complete, valid parent chain (corpus manifest
    -> document -> chunk -> retrieval config/run -> evidence bundle ->
    DETERMINISTIC_RULES explanation) via the real repositories in
    ``retrieval_bundle``, then constructs (but does not yet persist) a
    matching, checksum-valid ``HumanReviewPacket`` aggregate (packet +
    one claim + one citation + one link)."""
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()

    manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=dataset_snapshot_id, scenario_ids=[scenario_id]
    )
    await retrieval_bundle.evidence_corpus_manifests.add(manifest)

    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Fixture claims-contract document content.",
    )
    document = document.model_copy(
        update={"content_checksum": recompute_content_checksum(document.content)}
    )
    await retrieval_bundle.evidence_documents.add_many([document])

    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Fixture claims-contract chunk content for citation grounding.",
    )
    chunk = chunk.model_copy(update={"content_checksum": recompute_content_checksum(chunk.content)})
    await retrieval_bundle.evidence_chunks.add_many([chunk])

    config = make_retrieval_configuration()
    await retrieval_bundle.retrieval_configurations.add(config)

    run = make_retrieval_run(
        retrieval_configuration_id=config.retrieval_configuration_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
    )
    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=document.evidence_document_id,
        rank=0,
        classification=EvidentiaryStance.SUPPORTING,
    )
    bundle = make_evidence_bundle(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        retrieval_configuration_id=config.retrieval_configuration_id,
        retrieval_run_id=run.retrieval_run_id,
        items=[item],
    )
    bundle = bundle.model_copy(update={"checksum": recompute_bundle_checksum(run, [item], bundle)})
    await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, [item], bundle)

    explanation_id = uuid4()
    rule_components = [
        RuleExplanationComponent(
            rule_component_id=uuid4(),
            explanation_id=explanation_id,
            rule_id=kind,
            rule_version="v1",
            stable_order=index,
            triggered=index == 0,
            contribution=0.1 if index == 0 else 0.0,
            supporting_evidence_ids=(),
            description="Fixture rule description." if index == 0 else "Not triggered.",
        )
        for index, kind in enumerate(RuleComponentKind)
    ]
    explanation = ExplanationPacket(
        explanation_id=explanation_id,
        schema_version="explanation-packet-v1",
        explanation_kind=ExplanationKind.DETERMINISTIC_RULES,
        explanation_generator_id="test-generator",
        explanation_generator_version="1.0.0",
        assessment_id=assessment_id,
        retrieval_run_id=run.retrieval_run_id,
        evidence_bundle_id=bundle.bundle_id,
        ruleset_id="deterministic-rules-baseline",
        ruleset_version="v1",
        should_abstain=False,
        provenance=_provenance(),
        created_at=FIXED_TIME,
        disclosure="Fixture disclosure.",
        checksum="0" * 64,
    )
    explanation = explanation.model_copy(
        update={"checksum": recompute_explanation_checksum(explanation, [], rule_components)}
    )
    await retrieval_bundle.explanations.add(explanation, [], rule_components)

    citation = EvidenceCitation(
        citation_id=uuid4(),
        chunk_id=chunk.evidence_chunk_id,
        document_id=document.evidence_document_id,
        quoted_excerpt=chunk.content[:20],
        source_chunk_checksum=chunk.content_checksum,
        retrieval_score=item.score,
        classification=item.classification,
        provenance=_provenance(),
        created_at=FIXED_TIME,
    )
    claim = AnalysisClaim(
        claim_id=uuid4(),
        claim_type=ClaimType.EVIDENCE_SUPPORT,
        claim_text="1 supporting and 0 contradicting record(s) were retrieved for this assessment.",
        support_level=EvidenceReliability.HIGH,
        supporting_citation_ids=[citation.citation_id],
        contradicting_citation_ids=[],
        has_sufficient_support=True,
        insufficient_support_reason=None,
        generator_id="deterministic-claim-generator",
        generator_version="claim-templates-v1",
        provenance=_provenance(),
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        assessment_id=assessment_id,
    )
    link = ClaimEvidenceLink(
        link_id=uuid4(),
        claim_id=claim.claim_id,
        citation_id=citation.citation_id,
        relationship=ClaimEvidenceRelationship.SUPPORTS,
        link_version="claim-evidence-link-v1",
        provenance=_provenance(),
        created_at=FIXED_TIME,
    )

    packet_defaults: dict[str, Any] = {
        "packet_id": uuid4(),
        "schema_version": "human-review-packet-v1",
        "dataset_snapshot_id": None,
        "scenario_id": None,
        "assessment_id": assessment_id,
        "explanation_id": explanation.explanation_id,
        "evidence_bundle_id": bundle.bundle_id,
        "explanation_kind": ExplanationKind.DETERMINISTIC_RULES,
        "raw_probability": None,
        "calibrated_probability": None,
        "risk_score": 0.4,
        "risk_tier": "moderate",
        "threshold": None,
        "should_abstain": False,
        "abstention_reason_codes": (),
        "uncertainty_lower": None,
        "uncertainty_upper": None,
        "supporting_evidence_count": 1,
        "contradicting_evidence_count": 0,
        "missing_evidence_indicators": False,
        "baseline_vs_trained_comparison": None,
        "model_version": None,
        "ruleset_version": "v1",
        "provenance": _provenance(),
        "decision": None,
        "reviewer_id": None,
        "rationale": None,
        "decided_at": None,
        "created_at": FIXED_TIME,
        "disclosure": "Fixture disclosure.",
        "checksum": "0" * 64,
    }
    if packet_overrides:
        packet_defaults.update(packet_overrides)
    packet = HumanReviewPacket(**packet_defaults)
    checksum = recompute_human_review_packet_checksum(packet, [claim], [citation], [link])
    packet = packet.model_copy(update={"checksum": checksum})

    return _Aggregate(
        packet,
        [claim],
        [citation],
        [link],
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        chunk_id=chunk.evidence_chunk_id,
        document_id=document.evidence_document_id,
    )


# --- add / get / get_for_assessment round trips -----------------------------


async def test_add_and_get_round_trips(retrieval_bundle: RetrievalRepositoryBundle) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    await retrieval_bundle.human_review_packets.add(
        aggregate.packet, aggregate.claims, aggregate.citations, aggregate.links
    )

    loaded_packet, loaded_claims, loaded_citations, loaded_links = (
        await retrieval_bundle.human_review_packets.get(aggregate.packet.packet_id)
    )
    assert loaded_packet == aggregate.packet
    assert loaded_claims == aggregate.claims
    assert loaded_citations == aggregate.citations
    assert loaded_links == aggregate.links


async def test_get_for_assessment_round_trips(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    await retrieval_bundle.human_review_packets.add(
        aggregate.packet, aggregate.claims, aggregate.citations, aggregate.links
    )
    loaded_packet, _claims, _citations, _links = (
        await retrieval_bundle.human_review_packets.get_for_assessment(
            EXPLANATION_TEST_ASSESSMENT_ID
        )
    )
    assert loaded_packet.packet_id == aggregate.packet.packet_id


async def test_get_raises_record_not_found_for_unknown_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.human_review_packets.get(uuid4())


async def test_get_for_assessment_raises_record_not_found_for_unknown_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.human_review_packets.get_for_assessment(uuid4())


async def test_claim_repository_get_and_list_for_packet(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    await retrieval_bundle.human_review_packets.add(
        aggregate.packet, aggregate.claims, aggregate.citations, aggregate.links
    )
    loaded = await retrieval_bundle.claims.get(aggregate.claims[0].claim_id)
    assert loaded == aggregate.claims[0]
    listed = await retrieval_bundle.claims.list_for_packet(aggregate.packet.packet_id)
    assert listed == aggregate.claims


async def test_claim_repository_get_raises_record_not_found(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.claims.get(uuid4())


async def test_claim_repository_list_for_unknown_packet_returns_empty_list(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    assert await retrieval_bundle.claims.list_for_packet(uuid4()) == []


async def test_citation_repository_get_and_list_for_packet(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    await retrieval_bundle.human_review_packets.add(
        aggregate.packet, aggregate.claims, aggregate.citations, aggregate.links
    )
    loaded = await retrieval_bundle.citations.get(aggregate.citations[0].citation_id)
    assert loaded == aggregate.citations[0]
    listed = await retrieval_bundle.citations.list_for_packet(aggregate.packet.packet_id)
    assert listed == aggregate.citations


async def test_citation_repository_get_raises_record_not_found(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.citations.get(uuid4())


# --- persisted-order preservation (distinct from checksum-sensitivity-to-
# reordering) --------------------------------------------------------------


async def test_persisted_order_is_preserved_on_load(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    # Add a second claim/citation/link so ordering is actually meaningful.
    second_citation = aggregate.citations[0].model_copy(
        update={"citation_id": uuid4(), "created_at": FIXED_TIME}
    )
    second_claim = aggregate.claims[0].model_copy(
        update={
            "claim_id": uuid4(),
            "claim_type": ClaimType.UNCERTAINTY_NOTE,
            "claim_text": "This assessment's stated uncertainty band spans 0.1000 to 0.9000.",
            "supporting_citation_ids": [],
            "contradicting_citation_ids": [],
            "has_sufficient_support": False,
            "insufficient_support_reason": "Uncertainty note is not evidence-grounded.",
        }
    )
    second_link = aggregate.links[0].model_copy(
        update={"link_id": uuid4(), "citation_id": second_citation.citation_id}
    )
    claims = [*aggregate.claims, second_claim]
    citations = [*aggregate.citations, second_citation]
    links = [*aggregate.links, second_link]
    checksum = recompute_human_review_packet_checksum(aggregate.packet, claims, citations, links)
    packet = aggregate.packet.model_copy(update={"checksum": checksum})

    await retrieval_bundle.human_review_packets.add(packet, claims, citations, links)

    _loaded_packet, loaded_claims, loaded_citations, loaded_links = (
        await retrieval_bundle.human_review_packets.get(packet.packet_id)
    )
    assert [claim.claim_id for claim in loaded_claims] == [claim.claim_id for claim in claims]
    assert [c.citation_id for c in loaded_citations] == [c.citation_id for c in citations]
    assert [link.link_id for link in loaded_links] == [link.link_id for link in links]


# --- checksum: mismatch on write / corruption on load -----------------------


async def test_add_rejects_mismatched_checksum(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    bad_packet = aggregate.packet.model_copy(update={"checksum": "f" * 64})
    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.human_review_packets.add(
            bad_packet, aggregate.claims, aggregate.citations, aggregate.links
        )
    # No partial write: neither the packet nor its children exist afterward.
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.human_review_packets.get(bad_packet.packet_id)


async def test_add_rejects_duplicate_packet_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    await retrieval_bundle.human_review_packets.add(
        aggregate.packet, aggregate.claims, aggregate.citations, aggregate.links
    )
    duplicate = await _build_aggregate(retrieval_bundle)
    duplicate.packet = duplicate.packet.model_copy(
        update={"packet_id": aggregate.packet.packet_id}
    )
    checksum = recompute_human_review_packet_checksum(
        duplicate.packet, duplicate.claims, duplicate.citations, duplicate.links
    )
    duplicate.packet = duplicate.packet.model_copy(update={"checksum": checksum})
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.human_review_packets.add(
            duplicate.packet, duplicate.claims, duplicate.citations, duplicate.links
        )


async def test_add_rejects_duplicate_claim_id_under_a_different_packet(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    first = await _build_aggregate(retrieval_bundle)
    await retrieval_bundle.human_review_packets.add(
        first.packet, first.claims, first.citations, first.links
    )
    second = await _build_aggregate(retrieval_bundle)
    reused_claim = second.claims[0].model_copy(update={"claim_id": first.claims[0].claim_id})
    # Keep the link internally consistent with the renamed claim id, so the
    # duplicate-identifier rejection is isolated from an unrelated
    # ownership-consistency rejection.
    relinked = second.links[0].model_copy(update={"claim_id": reused_claim.claim_id})
    checksum = recompute_human_review_packet_checksum(
        second.packet, [reused_claim], second.citations, [relinked]
    )
    second.packet = second.packet.model_copy(update={"checksum": checksum})
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.human_review_packets.add(
            second.packet, [reused_claim], second.citations, [relinked]
        )


async def test_add_rejects_duplicate_citation_id_under_a_different_packet(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    first = await _build_aggregate(retrieval_bundle)
    await retrieval_bundle.human_review_packets.add(
        first.packet, first.claims, first.citations, first.links
    )
    second = await _build_aggregate(retrieval_bundle)
    reused_citation = second.citations[0].model_copy(
        update={"citation_id": first.citations[0].citation_id}
    )
    # Keep the claim/link internally consistent with the renamed citation
    # id, so the duplicate-identifier rejection is isolated from an
    # unrelated ownership-consistency rejection.
    relinked_claim = second.claims[0].model_copy(
        update={"supporting_citation_ids": [reused_citation.citation_id]}
    )
    relinked_link = second.links[0].model_copy(update={"citation_id": reused_citation.citation_id})
    checksum = recompute_human_review_packet_checksum(
        second.packet, [relinked_claim], [reused_citation], [relinked_link]
    )
    second.packet = second.packet.model_copy(update={"checksum": checksum})
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.human_review_packets.add(
            second.packet, [relinked_claim], [reused_citation], [relinked_link]
        )


async def test_add_rejects_duplicate_link_id_under_a_different_packet(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    first = await _build_aggregate(retrieval_bundle)
    await retrieval_bundle.human_review_packets.add(
        first.packet, first.claims, first.citations, first.links
    )
    second = await _build_aggregate(retrieval_bundle)
    reused_link = second.links[0].model_copy(update={"link_id": first.links[0].link_id})
    checksum = recompute_human_review_packet_checksum(
        second.packet, second.claims, second.citations, [reused_link]
    )
    second.packet = second.packet.model_copy(update={"checksum": checksum})
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.human_review_packets.add(
            second.packet, second.claims, second.citations, [reused_link]
        )


# --- conflicting-packet_id write rejection (claim/citation/link) -----------


async def test_add_rejects_claim_with_conflicting_dataset_snapshot_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(
        retrieval_bundle, packet_overrides={"dataset_snapshot_id": uuid4(), "scenario_id": uuid4()}
    )
    conflicting_claim = aggregate.claims[0].model_copy(
        update={"dataset_snapshot_id": uuid4()}
    )
    checksum = recompute_human_review_packet_checksum(
        aggregate.packet, [conflicting_claim], aggregate.citations, aggregate.links
    )
    packet = aggregate.packet.model_copy(update={"checksum": checksum})
    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.human_review_packets.add(
            packet, [conflicting_claim], aggregate.citations, aggregate.links
        )


async def test_add_rejects_claim_with_conflicting_assessment_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    conflicting_claim = aggregate.claims[0].model_copy(update={"assessment_id": uuid4()})
    checksum = recompute_human_review_packet_checksum(
        aggregate.packet, [conflicting_claim], aggregate.citations, aggregate.links
    )
    packet = aggregate.packet.model_copy(update={"checksum": checksum})
    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.human_review_packets.add(
            packet, [conflicting_claim], aggregate.citations, aggregate.links
        )


async def test_add_rejects_citation_whose_chunk_belongs_to_another_snapshot(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """Corrected 2026-08-05 after a test-auditor finding: the prior version
    of this test overrode only the packet's dataset_snapshot_id/scenario_id,
    leaving the claim (built with the original seeded chain's ids) also in
    disagreement with the packet -- and since both adapters check claim
    ownership before citation/chunk ownership, the OwnershipIntegrityError
    it raised was actually attributable to that claim mismatch (already
    covered separately by test_add_rejects_claim_with_conflicting_dataset_
    snapshot_id above), never to the citation/chunk cross-snapshot branch
    this test names. The claim is now kept consistent with the overridden
    packet fields below, isolating the citation's real chunk (which still
    belongs to the original seeded dataset_snapshot_id) as the single
    disagreeing dimension."""
    overridden_dataset_snapshot_id = uuid4()
    overridden_scenario_id = uuid4()
    aggregate = await _build_aggregate(
        retrieval_bundle,
        packet_overrides={
            "dataset_snapshot_id": overridden_dataset_snapshot_id,
            "scenario_id": overridden_scenario_id,
        },
    )
    consistent_claim = aggregate.claims[0].model_copy(
        update={
            "dataset_snapshot_id": overridden_dataset_snapshot_id,
            "scenario_id": overridden_scenario_id,
        }
    )
    checksum = recompute_human_review_packet_checksum(
        aggregate.packet, [consistent_claim], aggregate.citations, aggregate.links
    )
    packet = aggregate.packet.model_copy(update={"checksum": checksum})
    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.human_review_packets.add(
            packet, [consistent_claim], aggregate.citations, aggregate.links
        )
    # No partial write: neither the packet nor its children exist afterward.
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.human_review_packets.get(packet.packet_id)


async def test_add_rejects_citation_whose_chunk_belongs_to_another_scenario(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """Repository-level counterpart to the snapshot test above, added
    2026-08-05 (test-auditor-recommended coverage gap): proves
    HumanReviewPacketRepository.add rejects a citation whose real,
    registered EvidenceChunk belongs to a different scenario_id than the
    packet/claim being persisted -- independently of the cross-snapshot
    check, mirroring app.claims.citation.build_citation's own independently
    tested cross-scenario/cross-snapshot distinction (plan section I) at
    the repository-ownership layer.

    Only ``scenario_id`` is overridden on the packet -- ``dataset_snapshot_id``
    is deliberately left at its default ``None`` (both adapters' ownership
    checks skip the dataset_snapshot_id comparison entirely whenever
    ``packet.dataset_snapshot_id is None``, mirroring the pure-function-level
    isolation already used by
    ``test_citation.py::test_build_citation_rejects_cross_scenario_chunk``,
    "here dataset_snapshot_id agrees... but scenario_id does not"). This is
    a self-correction within the same remediation pass: an earlier draft of
    this test overrode both dataset_snapshot_id and scenario_id together,
    which -- since both adapters check dataset_snapshot_id before
    scenario_id -- meant the dataset_snapshot_id branch fired first and the
    scenario_id branch this test names was never actually exercised,
    reproducing the exact masking defect this remediation pass exists to
    fix (caught by architecture-reviewer's confirmation pass before commit).
    """
    overridden_scenario_id = uuid4()
    aggregate = await _build_aggregate(
        retrieval_bundle,
        packet_overrides={"scenario_id": overridden_scenario_id},
    )
    consistent_claim = aggregate.claims[0].model_copy(
        update={"scenario_id": overridden_scenario_id}
    )
    checksum = recompute_human_review_packet_checksum(
        aggregate.packet, [consistent_claim], aggregate.citations, aggregate.links
    )
    packet = aggregate.packet.model_copy(update={"checksum": checksum})

    with pytest.raises(OwnershipIntegrityError) as excinfo:
        await retrieval_bundle.human_review_packets.add(
            packet, [consistent_claim], aggregate.citations, aggregate.links
        )
    # No evaluation-truth wording leaks into the rejection error.
    message = str(excinfo.value).lower()
    assert "relevance_label" not in message
    assert "ground_truth" not in message

    # No partial write of any of the four rows.
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.human_review_packets.get(packet.packet_id)
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.claims.get(consistent_claim.claim_id)
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.citations.get(aggregate.citations[0].citation_id)
    # Valid prerequisite seed records (chunk/document/manifest/config/run/
    # bundle/explanation, all committed by _build_aggregate's own seeding
    # calls before the rejected add) remain intact and queryable.
    seeded_chunk = await retrieval_bundle.evidence_chunks.get(aggregate.chunk_id)
    assert seeded_chunk.evidence_chunk_id == aggregate.chunk_id
    # No audit event is possible at this repository-contract layer at all:
    # HumanReviewPacketRepository.add has no audit call of its own -- the
    # audit event is only ever appended by the BuildHumanReviewPacket
    # *service* (app/services/review_packet.py), a layer above this direct
    # repository call. That guarantee (a failed build leaves no audit
    # event) is covered separately by
    # test_build_human_review_packet_raises_not_found_for_unknown_
    # explanation_and_appends_no_audit_event in
    # tests/integration/test_review_packet_service.py.


async def test_add_rejects_link_referencing_a_claim_outside_this_aggregate(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    stray_link = aggregate.links[0].model_copy(update={"link_id": uuid4(), "claim_id": uuid4()})
    links = [stray_link]
    checksum = recompute_human_review_packet_checksum(
        aggregate.packet, aggregate.claims, aggregate.citations, links
    )
    packet = aggregate.packet.model_copy(update={"checksum": checksum})
    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.human_review_packets.add(
            packet, aggregate.claims, aggregate.citations, links
        )


async def test_add_rejects_link_referencing_a_citation_outside_this_aggregate(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    stray_link = aggregate.links[0].model_copy(update={"link_id": uuid4(), "citation_id": uuid4()})
    links = [stray_link]
    checksum = recompute_human_review_packet_checksum(
        aggregate.packet, aggregate.claims, aggregate.citations, links
    )
    packet = aggregate.packet.model_copy(update={"checksum": checksum})
    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.human_review_packets.add(
            packet, aggregate.claims, aggregate.citations, links
        )


async def test_add_rejects_claim_referencing_a_citation_outside_this_aggregate(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    stray_claim = aggregate.claims[0].model_copy(
        update={"supporting_citation_ids": [uuid4()]}
    )
    checksum = recompute_human_review_packet_checksum(
        aggregate.packet, [stray_claim], aggregate.citations, aggregate.links
    )
    packet = aggregate.packet.model_copy(update={"checksum": checksum})
    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.human_review_packets.add(
            packet, [stray_claim], aggregate.citations, aggregate.links
        )


# --- evidence_bundle_id ownership consistency (happy + rejection path) -----


async def test_add_accepts_matching_evidence_bundle_id_happy_path(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    # Happy path: aggregate.packet.evidence_bundle_id already agrees with
    # the linked ExplanationPacket's own evidence_bundle_id (both set to
    # the same bundle in _build_aggregate) -- must succeed.
    await retrieval_bundle.human_review_packets.add(
        aggregate.packet, aggregate.claims, aggregate.citations, aggregate.links
    )
    loaded_packet, _c, _ci, _l = await retrieval_bundle.human_review_packets.get(
        aggregate.packet.packet_id
    )
    assert loaded_packet.evidence_bundle_id == aggregate.packet.evidence_bundle_id


async def test_add_rejects_evidence_bundle_id_disagreeing_with_linked_explanation(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    aggregate = await _build_aggregate(retrieval_bundle)
    # Build a second, real, unrelated EvidenceBundle so the packet's
    # evidence_bundle_id references a real (but wrong) bundle -- proving
    # this is genuinely an ownership disagreement, not merely a missing
    # foreign key.
    other = await _build_aggregate(retrieval_bundle)
    mismatched_packet = aggregate.packet.model_copy(
        update={"evidence_bundle_id": other.packet.evidence_bundle_id}
    )
    checksum = recompute_human_review_packet_checksum(
        mismatched_packet, aggregate.claims, aggregate.citations, aggregate.links
    )
    mismatched_packet = mismatched_packet.model_copy(update={"checksum": checksum})
    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.human_review_packets.add(
            mismatched_packet, aggregate.claims, aggregate.citations, aggregate.links
        )


# --- redecision produces a new, independently checksummed packet -----------
# (never a mutation of the original) -----------------------------------------


async def test_redecision_produces_a_new_packet_and_leaves_the_original_byte_for_byte_unmutated(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    first = await _build_aggregate(retrieval_bundle)
    await retrieval_bundle.human_review_packets.add(
        first.packet, first.claims, first.citations, first.links
    )
    pre_redecision_snapshot = (
        await retrieval_bundle.human_review_packets.get(first.packet.packet_id)
    )

    # Build a second packet for the same assessment (simulating a later
    # human decision) -- a new packet_id, never an edit of the first.
    second = await _build_aggregate(retrieval_bundle)
    second.packet = second.packet.model_copy(
        update={
            "decision": ReviewStatus.APPROVED,
            "reviewer_id": EXPLANATION_TEST_REVIEWER_ID,
            "rationale": EXPLANATION_TEST_REVIEW_RATIONALE,
            "decided_at": EXPLANATION_TEST_REVIEWED_AT,
        }
    )
    checksum = recompute_human_review_packet_checksum(
        second.packet, second.claims, second.citations, second.links
    )
    second.packet = second.packet.model_copy(update={"checksum": checksum})
    await retrieval_bundle.human_review_packets.add(
        second.packet, second.claims, second.citations, second.links
    )
    assert second.packet.packet_id != first.packet.packet_id

    post_redecision_snapshot = (
        await retrieval_bundle.human_review_packets.get(first.packet.packet_id)
    )
    assert post_redecision_snapshot == pre_redecision_snapshot


async def test_get_for_assessment_returns_latest_created_at_tie_broken_by_packet_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    earlier = await _build_aggregate(retrieval_bundle)
    earlier.packet = earlier.packet.model_copy(update={"created_at": FIXED_TIME})
    checksum = recompute_human_review_packet_checksum(
        earlier.packet, earlier.claims, earlier.citations, earlier.links
    )
    earlier.packet = earlier.packet.model_copy(update={"checksum": checksum})
    await retrieval_bundle.human_review_packets.add(
        earlier.packet, earlier.claims, earlier.citations, earlier.links
    )

    later = await _build_aggregate(retrieval_bundle)
    later_time = datetime(2026, 1, 2, tzinfo=UTC)
    later.packet = later.packet.model_copy(update={"created_at": later_time})
    checksum = recompute_human_review_packet_checksum(
        later.packet, later.claims, later.citations, later.links
    )
    later.packet = later.packet.model_copy(update={"checksum": checksum})
    await retrieval_bundle.human_review_packets.add(
        later.packet, later.claims, later.citations, later.links
    )

    loaded_packet, _c, _ci, _l = await retrieval_bundle.human_review_packets.get_for_assessment(
        EXPLANATION_TEST_ASSESSMENT_ID
    )
    assert loaded_packet.packet_id == later.packet.packet_id


async def test_get_for_assessment_breaks_a_genuine_created_at_tie_by_ascending_packet_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """Decision 4 point 8 specifies ties broken by ``packet_id`` ascending
    -- distinct from the "latest created_at wins" case above, which never
    exercises two packets sharing the exact same ``created_at``. Added
    2026-08-05 after an architecture-reviewer finding that both adapters'
    prior implementation broke ties by the *largest* packet_id instead."""
    lower_id_packet = await _build_aggregate(retrieval_bundle)
    higher_id_packet = await _build_aggregate(retrieval_bundle)
    lower_id, higher_id = sorted(
        [lower_id_packet.packet.packet_id, higher_id_packet.packet.packet_id]
    )
    if lower_id_packet.packet.packet_id != lower_id:
        lower_id_packet, higher_id_packet = higher_id_packet, lower_id_packet

    for aggregate in (lower_id_packet, higher_id_packet):
        aggregate.packet = aggregate.packet.model_copy(update={"created_at": FIXED_TIME})
        checksum = recompute_human_review_packet_checksum(
            aggregate.packet, aggregate.claims, aggregate.citations, aggregate.links
        )
        aggregate.packet = aggregate.packet.model_copy(update={"checksum": checksum})
        await retrieval_bundle.human_review_packets.add(
            aggregate.packet, aggregate.claims, aggregate.citations, aggregate.links
        )

    loaded_packet, _c, _ci, _l = await retrieval_bundle.human_review_packets.get_for_assessment(
        EXPLANATION_TEST_ASSESSMENT_ID
    )
    assert loaded_packet.packet_id == lower_id


# --- corrupted-content-on-load detection (added 2026-08-05, closes a
# test-auditor-identified gap: section S's Task 5A-4B checksum-and-
# persistence row explicitly names "corrupted-content-on-load detected
# (ChecksumIntegrityError)" as distinct from mismatched-checksum-on-write --
# no prior test exercised the load path specifically) -------------------------


def _corruption_target(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> InMemoryHumanReviewPacketRepository | PostgresHumanReviewPacketRepository:
    repo = retrieval_bundle.human_review_packets
    if isinstance(repo, InMemoryHumanReviewPacketRepository | PostgresHumanReviewPacketRepository):
        return repo
    pytest.fail(f"Unrecognized adapter: {type(repo)!r}")  # pragma: no cover


async def test_corrupted_stored_citation_is_detected_on_load(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """Persists a valid aggregate via ``add``, then mutates the stored
    ``EvidenceCitation.retrieval_score`` directly -- bypassing the
    repository entirely, simulating storage-level corruption after a
    trusted write -- and confirms both ``get`` and ``get_for_assessment``
    reject it on load rather than silently returning untrusted data."""
    aggregate = await _build_aggregate(retrieval_bundle)
    await retrieval_bundle.human_review_packets.add(
        aggregate.packet, aggregate.claims, aggregate.citations, aggregate.links
    )
    citation_id = aggregate.citations[0].citation_id

    repo = _corruption_target(retrieval_bundle)
    if isinstance(repo, InMemoryHumanReviewPacketRepository):
        stored_citations = repo._citations[aggregate.packet.packet_id]
        repo._citations[aggregate.packet.packet_id] = [
            citation.model_copy(update={"retrieval_score": 0.01})
            if citation.citation_id == citation_id
            else citation
            for citation in stored_citations
        ]
    else:
        assert isinstance(repo, PostgresHumanReviewPacketRepository)
        await repo._session.execute(
            update(citations_table)
            .where(citations_table.c.citation_id == citation_id)
            .values(retrieval_score=0.01)
        )

    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.human_review_packets.get(aggregate.packet.packet_id)
    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.human_review_packets.get_for_assessment(
            EXPLANATION_TEST_ASSESSMENT_ID
        )


# --- Decision 4 field-by-field checksum sensitivity (every field, not a
# representative subset) -----------------------------------------------------


def _fixed_aggregate() -> tuple[
    HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
]:
    packet_id = UUID("10000000-0000-0000-0000-000000000001")
    claim_id = UUID("20000000-0000-0000-0000-000000000001")
    citation_id = UUID("30000000-0000-0000-0000-000000000001")
    link_id = UUID("40000000-0000-0000-0000-000000000001")
    packet = HumanReviewPacket(
        packet_id=packet_id,
        schema_version="human-review-packet-v1",
        dataset_snapshot_id=UUID("50000000-0000-0000-0000-000000000001"),
        scenario_id=UUID("60000000-0000-0000-0000-000000000001"),
        assessment_id=UUID("70000000-0000-0000-0000-000000000001"),
        explanation_id=UUID("80000000-0000-0000-0000-000000000001"),
        evidence_bundle_id=UUID("90000000-0000-0000-0000-000000000001"),
        explanation_kind=ExplanationKind.LOGISTIC_REGRESSION,
        raw_probability=0.6,
        calibrated_probability=0.55,
        risk_score=None,
        risk_tier=None,
        threshold=0.5,
        should_abstain=False,
        abstention_reason_codes=("code_a",),
        uncertainty_lower=0.4,
        uncertainty_upper=0.7,
        supporting_evidence_count=1,
        contradicting_evidence_count=0,
        missing_evidence_indicators=False,
        baseline_vs_trained_comparison=None,
        model_version="v1",
        ruleset_version=None,
        provenance=make_provenance(),
        decision=ReviewStatus.APPROVED,
        reviewer_id="analyst-1",
        rationale="Fixture rationale.",
        decided_at=FIXED_TIME,
        created_at=FIXED_TIME,
        disclosure="Fixture disclosure.",
        checksum="0" * 64,
    )
    claim = AnalysisClaim(
        claim_id=claim_id,
        claim_type=ClaimType.EVIDENCE_SUPPORT,
        claim_text="1 supporting and 0 contradicting record(s) were retrieved for this assessment.",
        support_level=EvidenceReliability.HIGH,
        supporting_citation_ids=[citation_id],
        contradicting_citation_ids=[],
        has_sufficient_support=True,
        insufficient_support_reason=None,
        generator_id="deterministic-claim-generator",
        generator_version="claim-templates-v1",
        provenance=make_provenance(),
        dataset_snapshot_id=UUID("50000000-0000-0000-0000-000000000001"),
        scenario_id=UUID("60000000-0000-0000-0000-000000000001"),
        assessment_id=UUID("70000000-0000-0000-0000-000000000001"),
    )
    citation = EvidenceCitation(
        citation_id=citation_id,
        chunk_id=UUID("a0000000-0000-0000-0000-000000000001"),
        document_id=UUID("b0000000-0000-0000-0000-000000000001"),
        quoted_excerpt="Fixture quoted excerpt.",
        source_chunk_checksum="deadbeef",
        retrieval_score=0.5,
        classification=EvidentiaryStance.SUPPORTING,
        provenance=make_provenance(),
        created_at=FIXED_TIME,
    )
    link = ClaimEvidenceLink(
        link_id=link_id,
        claim_id=claim_id,
        citation_id=citation_id,
        relationship=ClaimEvidenceRelationship.SUPPORTS,
        link_version="claim-evidence-link-v1",
        provenance=make_provenance(),
        created_at=FIXED_TIME,
    )
    return packet, [claim], [citation], [link]


_PacketMutation = tuple[
    HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
]


def _mutate_packet(field: str, value: Any) -> _PacketMutation:
    packet, claims, citations, links = _fixed_aggregate()
    return packet.model_copy(update={field: value}), claims, citations, links


def _mutate_claim(field: str, value: Any) -> _PacketMutation:
    packet, claims, citations, links = _fixed_aggregate()
    mutated_claim = claims[0].model_copy(update={field: value})
    return packet, [mutated_claim], citations, links


def _mutate_citation(field: str, value: Any) -> _PacketMutation:
    packet, claims, citations, links = _fixed_aggregate()
    mutated_citation = citations[0].model_copy(update={field: value})
    return packet, claims, [mutated_citation], links


def _mutate_link(field: str, value: Any) -> _PacketMutation:
    packet, claims, citations, links = _fixed_aggregate()
    mutated_link = links[0].model_copy(update={field: value})
    return packet, claims, citations, [mutated_link]


_CHECKSUM_FIELD_MUTATIONS: list[tuple[str, _PacketMutation]] = [
    ("packet_id", _mutate_packet("packet_id", uuid4())),
    ("schema_version", _mutate_packet("schema_version", "v2")),
    ("dataset_snapshot_id", _mutate_packet("dataset_snapshot_id", uuid4())),
    ("scenario_id", _mutate_packet("scenario_id", uuid4())),
    ("assessment_id", _mutate_packet("assessment_id", uuid4())),
    ("explanation_id", _mutate_packet("explanation_id", uuid4())),
    ("evidence_bundle_id", _mutate_packet("evidence_bundle_id", uuid4())),
    ("explanation_kind", _mutate_packet("explanation_kind", ExplanationKind.DETERMINISTIC_RULES)),
    ("raw_probability", _mutate_packet("raw_probability", 0.99)),
    ("calibrated_probability", _mutate_packet("calibrated_probability", 0.11)),
    # risk_score/risk_tier are None on the LOGISTIC_REGRESSION fixture packet
    # (mutually exclusive with raw_probability/calibrated_probability per
    # HumanReviewPacket's own kind-conditional validator) -- model_copy(...)
    # bypasses that validator (same established technique
    # test_retrieval_run_repositories.py's own is_synthetic mutation uses),
    # so the checksum function's own field coverage is still directly
    # provable independent of that unrelated schema-level constraint.
    ("risk_score", _mutate_packet("risk_score", 0.9)),
    ("risk_tier", _mutate_packet("risk_tier", RiskTier.CRITICAL)),
    ("ruleset_version", _mutate_packet("ruleset_version", "v2")),
    ("is_synthetic", _mutate_packet("is_synthetic", False)),
    ("threshold", _mutate_packet("threshold", 0.9)),
    ("should_abstain", _mutate_packet("should_abstain", True)),
    ("abstention_reason_codes", _mutate_packet("abstention_reason_codes", ("code_b",))),
    ("uncertainty_lower", _mutate_packet("uncertainty_lower", 0.05)),
    ("uncertainty_upper", _mutate_packet("uncertainty_upper", 0.95)),
    ("supporting_evidence_count", _mutate_packet("supporting_evidence_count", 9)),
    ("contradicting_evidence_count", _mutate_packet("contradicting_evidence_count", 9)),
    ("missing_evidence_indicators", _mutate_packet("missing_evidence_indicators", True)),
    (
        "baseline_vs_trained_comparison",
        _mutate_packet("baseline_vs_trained_comparison", {"delta": 0.1}),
    ),
    ("model_version", _mutate_packet("model_version", "v2")),
    ("provenance", _mutate_packet("provenance", make_provenance(source_id="different"))),
    ("decision", _mutate_packet("decision", ReviewStatus.REJECTED)),
    ("reviewer_id", _mutate_packet("reviewer_id", "analyst-2")),
    ("rationale", _mutate_packet("rationale", "Different rationale.")),
    ("decided_at", _mutate_packet("decided_at", datetime(2026, 1, 3, tzinfo=UTC))),
    ("claim.claim_id", _mutate_claim("claim_id", uuid4())),
    ("claim.claim_type", _mutate_claim("claim_type", ClaimType.RISK_SUMMARY)),
    ("claim.claim_text", _mutate_claim("claim_text", "A different claim text entirely.")),
    ("claim.support_level", _mutate_claim("support_level", EvidenceReliability.LOW)),
    ("claim.supporting_citation_ids", _mutate_claim("supporting_citation_ids", [uuid4()])),
    ("claim.contradicting_citation_ids", _mutate_claim("contradicting_citation_ids", [uuid4()])),
    ("claim.has_sufficient_support", _mutate_claim("has_sufficient_support", False)),
    (
        "claim.insufficient_support_reason",
        _mutate_claim("insufficient_support_reason", "Different reason."),
    ),
    ("claim.is_synthetic", _mutate_claim("is_synthetic", False)),
    ("claim.generator_id", _mutate_claim("generator_id", "different-generator")),
    ("claim.generator_version", _mutate_claim("generator_version", "v2")),
    ("claim.provenance", _mutate_claim("provenance", make_provenance(source_id="different"))),
    ("claim.dataset_snapshot_id", _mutate_claim("dataset_snapshot_id", uuid4())),
    ("claim.scenario_id", _mutate_claim("scenario_id", uuid4())),
    ("claim.assessment_id", _mutate_claim("assessment_id", uuid4())),
    ("citation.citation_id", _mutate_citation("citation_id", uuid4())),
    ("citation.chunk_id", _mutate_citation("chunk_id", uuid4())),
    ("citation.document_id", _mutate_citation("document_id", uuid4())),
    ("citation.quoted_excerpt", _mutate_citation("quoted_excerpt", "A different excerpt.")),
    ("citation.source_chunk_checksum", _mutate_citation("source_chunk_checksum", "f" * 64)),
    ("citation.retrieval_score", _mutate_citation("retrieval_score", 0.99)),
    (
        "citation.classification",
        _mutate_citation("classification", EvidentiaryStance.CONTRADICTING),
    ),
    ("citation.provenance", _mutate_citation("provenance", make_provenance(source_id="different"))),
    ("citation.is_synthetic", _mutate_citation("is_synthetic", False)),
    ("citation.created_at", _mutate_citation("created_at", datetime(2026, 1, 4, tzinfo=UTC))),
    ("link.link_id", _mutate_link("link_id", uuid4())),
    ("link.claim_id", _mutate_link("claim_id", uuid4())),
    ("link.citation_id", _mutate_link("citation_id", uuid4())),
    ("link.relationship", _mutate_link("relationship", ClaimEvidenceRelationship.CONTRADICTS)),
    ("link.link_version", _mutate_link("link_version", "v2")),
    ("link.provenance", _mutate_link("provenance", make_provenance(source_id="different"))),
    ("link.is_synthetic", _mutate_link("is_synthetic", False)),
    ("link.created_at", _mutate_link("created_at", datetime(2026, 1, 4, tzinfo=UTC))),
]


@pytest.mark.parametrize(
    "label,mutated",
    _CHECKSUM_FIELD_MUTATIONS,
    ids=[label for label, _ in _CHECKSUM_FIELD_MUTATIONS],
)
def test_recompute_human_review_packet_checksum_is_sensitive_to_each_canonical_field(
    label: str, mutated: _PacketMutation
) -> None:
    baseline_packet, baseline_claims, baseline_citations, baseline_links = _fixed_aggregate()
    baseline = recompute_human_review_packet_checksum(
        baseline_packet, baseline_claims, baseline_citations, baseline_links
    )

    mutated_packet, mutated_claims, mutated_citations, mutated_links = mutated
    mutated_checksum = recompute_human_review_packet_checksum(
        mutated_packet, mutated_claims, mutated_citations, mutated_links
    )
    assert mutated_checksum != baseline, f"checksum did not change when mutating {label!r}"


def test_recompute_human_review_packet_checksum_is_sensitive_to_ordering() -> None:
    packet, claims, citations, links = _fixed_aggregate()
    second_citation = citations[0].model_copy(update={"citation_id": uuid4()})
    second_claim = claims[0].model_copy(update={"claim_id": uuid4()})
    second_link = links[0].model_copy(
        update={"link_id": uuid4(), "citation_id": second_citation.citation_id}
    )
    ordered_claims = [claims[0], second_claim]
    ordered_citations = [citations[0], second_citation]
    ordered_links = [links[0], second_link]
    baseline = recompute_human_review_packet_checksum(
        packet, ordered_claims, ordered_citations, ordered_links
    )
    reordered = recompute_human_review_packet_checksum(
        packet, list(reversed(ordered_claims)), list(reversed(ordered_citations)),
        list(reversed(ordered_links)),
    )
    assert reordered != baseline


def test_recompute_human_review_packet_checksum_is_deterministic() -> None:
    packet, claims, citations, links = _fixed_aggregate()
    first = recompute_human_review_packet_checksum(packet, claims, citations, links)
    second = recompute_human_review_packet_checksum(packet, claims, citations, links)
    assert first == second


assert len(_CHECKSUM_FIELD_MUTATIONS) == 62, (
    "expected one mutation case per every packet (29)/claim (15)/citation (10)/link (8) field "
    "named in Decision 4 point 2's canonical set (citation.created_at/link.created_at added "
    "2026-08-05 after an architecture-reviewer finding that recompute_human_review_packet_"
    "checksum silently omitted both) "
    f"; got {len(_CHECKSUM_FIELD_MUTATIONS)}"
)


# --- Phase 14 task C6: a decided packet must match a persisted HumanReview ----


def _decided(aggregate: _Aggregate, **overrides: Any) -> _Aggregate:
    fields: dict[str, Any] = {
        "decision": ReviewStatus.APPROVED,
        "reviewer_id": EXPLANATION_TEST_REVIEWER_ID,
        "rationale": EXPLANATION_TEST_REVIEW_RATIONALE,
        "decided_at": EXPLANATION_TEST_REVIEWED_AT,
        **overrides,
    }
    packet = aggregate.packet.model_copy(update=fields)
    checksum = recompute_human_review_packet_checksum(
        packet, aggregate.claims, aggregate.citations, aggregate.links
    )
    aggregate.packet = packet.model_copy(update={"checksum": checksum})
    return aggregate


async def test_postgres_add_accepts_a_decision_matching_a_persisted_review(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    if not isinstance(retrieval_bundle.human_review_packets, PostgresHumanReviewPacketRepository):
        pytest.skip("the in_memory bundle is isolated from reviews; see the wired-reviews test")
    aggregate = _decided(await _build_aggregate(retrieval_bundle))

    await retrieval_bundle.human_review_packets.add(
        aggregate.packet, aggregate.claims, aggregate.citations, aggregate.links
    )

    stored_packet, *_ = await retrieval_bundle.human_review_packets.get(
        aggregate.packet.packet_id
    )
    assert stored_packet.decision == ReviewStatus.APPROVED


@pytest.mark.parametrize(
    "override",
    [
        {"reviewer_id": "someone-who-never-reviewed"},
        {"rationale": "An invented rationale."},
        {"decided_at": datetime(2026, 1, 2, tzinfo=UTC)},
        {"decision": ReviewStatus.REJECTED},
    ],
    ids=["reviewer_id", "rationale", "decided_at", "decision"],
)
async def test_postgres_add_rejects_a_decision_matching_no_persisted_review(
    retrieval_bundle: RetrievalRepositoryBundle, override: dict[str, Any]
) -> None:
    if not isinstance(retrieval_bundle.human_review_packets, PostgresHumanReviewPacketRepository):
        pytest.skip("the in_memory bundle is isolated from reviews; see the wired-reviews test")
    aggregate = _decided(await _build_aggregate(retrieval_bundle), **override)

    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.human_review_packets.add(
            aggregate.packet, aggregate.claims, aggregate.citations, aggregate.links
        )

    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.human_review_packets.get(aggregate.packet.packet_id)


async def test_in_memory_add_checks_the_decision_when_a_review_repository_is_wired() -> None:
    reviews = InMemoryReviewRepository()
    bundle = build_in_memory_retrieval_repository_bundle(reviews=reviews)
    await reviews.add(
        HumanReview(
            assessment_id=EXPLANATION_TEST_ASSESSMENT_ID,
            reviewer_id=EXPLANATION_TEST_REVIEWER_ID,
            decision=ReviewStatus.APPROVED,
            rationale=EXPLANATION_TEST_REVIEW_RATIONALE,
            reviewed_at=EXPLANATION_TEST_REVIEWED_AT,
        )
    )

    accepted = _decided(await _build_aggregate(bundle))
    await bundle.human_review_packets.add(
        accepted.packet, accepted.claims, accepted.citations, accepted.links
    )

    invented = _decided(await _build_aggregate(bundle), reviewer_id="someone-who-never-reviewed")
    with pytest.raises(OwnershipIntegrityError):
        await bundle.human_review_packets.add(
            invented.packet, invented.claims, invented.citations, invented.links
        )
