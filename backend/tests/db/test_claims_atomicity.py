"""Transaction-boundary atomicity for ``RetrievalPostgresUnitOfWork``'s
``PostgresHumanReviewPacketRepository`` (Phase 5A, Task 5A-4B; ADR-0013).

Mirrors ``tests/db/test_explanation_atomicity.py``'s exact pattern, applied
to ``PostgresHumanReviewPacketRepository.add``'s four-table write sequence
(``human_review_packets`` -> ``claims`` -> ``citations`` ->
``claim_evidence_links``). The in-memory adapter has no transaction concept
to test this against; this is Postgres-only.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.adapters.postgres.repositories import (
    PostgresAssessmentRepository,
    PostgresAuditRepository,
    PostgresReviewRepository,
)
from app.adapters.postgres.retrieval_mappers import (
    recompute_bundle_checksum,
    recompute_content_checksum,
    recompute_explanation_checksum,
    recompute_human_review_packet_checksum,
)
from app.adapters.postgres.retrieval_repositories import (
    PostgresEvidenceBundleRepository,
    PostgresEvidenceChunkRepository,
    PostgresExplanationRepository,
)
from app.adapters.postgres.retrieval_unit_of_work import RetrievalPostgresUnitOfWork
from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.clock import FixedClock
from app.db.claims_models import (
    citations as citations_table,
)
from app.db.claims_models import (
    claim_evidence_links as claim_evidence_links_table,
)
from app.db.claims_models import (
    claims as claims_table,
)
from app.db.claims_models import (
    human_review_packets as human_review_packets_table,
)
from app.repositories.errors import ChecksumIntegrityError, OwnershipIntegrityError
from app.repositories.retrieval_interfaces import HumanReviewPacketRepository
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.schemas.enums import (
    ClaimEvidenceRelationship,
    ClaimType,
    EvidenceReliability,
    EvidentiaryStance,
    ExplanationKind,
    RiskTier,
    RuleComponentKind,
)
from app.schemas.evidence_corpus import EvidenceChunk, EvidenceDocument
from app.schemas.explanation import ExplanationPacket, RuleExplanationComponent
from app.schemas.provenance import Provenance
from app.services.commands import BuildHumanReviewPacketCommand
from app.services.review_packet import BuildHumanReviewPacket
from tests.db.conftest import MigratedDatabase
from tests.unit.schemas.factories import (
    make_assessment,
    make_evidence_bundle,
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_ranked_evidence_item,
    make_retrieval_configuration,
    make_retrieval_run,
)

FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _provenance() -> Provenance:
    return Provenance(source_system="test", source_id="test-1", retrieved_or_ingested_at=FIXED_TIME)


@dataclass(frozen=True)
class _SeededChain:
    dataset_snapshot_id: UUID
    scenario_id: UUID
    assessment_id: UUID
    chunk: EvidenceChunk
    document: EvidenceDocument
    evidence_bundle_id: UUID
    explanation_id: UUID


async def _seed_valid_chain(migrated_database: MigratedDatabase) -> _SeededChain:
    """Seeds a complete, valid parent chain (mirrors
    ``tests/contract/test_claims_repositories.py``'s ``_build_aggregate``),
    each step committed in its own ``RetrievalPostgresUnitOfWork``/
    ``PostgresUnitOfWork`` context, so the aggregate under test below is
    attempted against real, already-committed Postgres state."""
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()

    manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=dataset_snapshot_id, scenario_ids=[scenario_id]
    )
    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Fixture claims-atomicity document content.",
    )
    document = document.model_copy(
        update={"content_checksum": recompute_content_checksum(document.content)}
    )
    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Fixture claims-atomicity chunk content for grounding.",
    )
    chunk = chunk.model_copy(update={"content_checksum": recompute_content_checksum(chunk.content)})

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.evidence_corpus_manifests.add(manifest)
        await bundle.evidence_documents.add_many([document])
        await bundle.evidence_chunks.add_many([chunk])

    config = make_retrieval_configuration()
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
    bundle_model = make_evidence_bundle(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        retrieval_configuration_id=config.retrieval_configuration_id,
        retrieval_run_id=run.retrieval_run_id,
        items=[item],
    )
    bundle_model = bundle_model.model_copy(
        update={"checksum": recompute_bundle_checksum(run, [item], bundle_model)}
    )

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.retrieval_configurations.add(config)
        await bundle.retrieval_runs.add_complete_aggregate(run, [item], bundle_model)

    assessment = make_assessment()
    async with PostgresUnitOfWork(migrated_database.session_factory) as main_bundle:
        await main_bundle.assessments.add(assessment)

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
        assessment_id=assessment.assessment_id,
        retrieval_run_id=run.retrieval_run_id,
        evidence_bundle_id=bundle_model.bundle_id,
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
    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.explanations.add(explanation, [], rule_components)

    return _SeededChain(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        assessment_id=assessment.assessment_id,
        chunk=chunk,
        document=document,
        evidence_bundle_id=bundle_model.bundle_id,
        explanation_id=explanation.explanation_id,
    )


def _packet_aggregate(
    chain: _SeededChain,
) -> tuple[HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]]:
    chunk = chain.chunk
    document = chain.document
    citation = EvidenceCitation(
        citation_id=uuid4(),
        chunk_id=chunk.evidence_chunk_id,
        document_id=document.evidence_document_id,
        quoted_excerpt=chunk.content[:20],
        source_chunk_checksum=chunk.content_checksum,
        retrieval_score=0.5,
        classification=EvidentiaryStance.SUPPORTING,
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
        dataset_snapshot_id=chain.dataset_snapshot_id,
        scenario_id=chain.scenario_id,
        assessment_id=chain.assessment_id,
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
    packet = HumanReviewPacket(
        packet_id=uuid4(),
        schema_version="human-review-packet-v1",
        dataset_snapshot_id=None,
        scenario_id=None,
        assessment_id=chain.assessment_id,
        explanation_id=chain.explanation_id,
        evidence_bundle_id=chain.evidence_bundle_id,
        explanation_kind=ExplanationKind.DETERMINISTIC_RULES,
        raw_probability=None,
        calibrated_probability=None,
        risk_score=0.4,
        risk_tier=RiskTier.MODERATE,
        threshold=None,
        should_abstain=False,
        uncertainty_lower=None,
        uncertainty_upper=None,
        supporting_evidence_count=1,
        contradicting_evidence_count=0,
        missing_evidence_indicators=False,
        baseline_vs_trained_comparison=None,
        model_version=None,
        ruleset_version="v1",
        provenance=_provenance(),
        decision=None,
        reviewer_id=None,
        rationale=None,
        decided_at=None,
        created_at=FIXED_TIME,
        disclosure="Fixture disclosure.",
        checksum="0" * 64,
    )
    checksum = recompute_human_review_packet_checksum(packet, [claim], [citation], [link])
    packet = packet.model_copy(update={"checksum": checksum})
    return packet, [claim], [citation], [link]


async def test_checksum_failure_rolls_back_before_any_row_is_written(
    migrated_database: MigratedDatabase,
) -> None:
    chain = await _seed_valid_chain(migrated_database)
    packet, claims, citations, links = _packet_aggregate(chain)
    bad_packet = packet.model_copy(update={"checksum": "f" * 64})

    with pytest.raises(ChecksumIntegrityError):
        async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.human_review_packets.add(bad_packet, claims, citations, links)

    async with migrated_database.engine.connect() as connection:
        packet_rows = (
            await connection.execute(
                select(human_review_packets_table).where(
                    human_review_packets_table.c.packet_id == bad_packet.packet_id
                )
            )
        ).all()
        assert packet_rows == []
        claim_rows = (
            await connection.execute(
                select(claims_table).where(claims_table.c.claim_id == claims[0].claim_id)
            )
        ).all()
        assert claim_rows == []
        citation_rows = (
            await connection.execute(
                select(citations_table).where(
                    citations_table.c.citation_id == citations[0].citation_id
                )
            )
        ).all()
        assert citation_rows == []
        link_rows = (
            await connection.execute(
                select(claim_evidence_links_table).where(
                    claim_evidence_links_table.c.link_id == links[0].link_id
                )
            )
        ).all()
        assert link_rows == []


async def test_ownership_failure_rolls_back_before_any_row_is_written(
    migrated_database: MigratedDatabase,
) -> None:
    chain = await _seed_valid_chain(migrated_database)
    packet, claims, citations, links = _packet_aggregate(chain)
    conflicting_claim = claims[0].model_copy(update={"assessment_id": uuid4()})
    checksum = recompute_human_review_packet_checksum(packet, [conflicting_claim], citations, links)
    packet = packet.model_copy(update={"checksum": checksum})

    with pytest.raises(OwnershipIntegrityError):
        async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.human_review_packets.add(packet, [conflicting_claim], citations, links)

    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                select(human_review_packets_table).where(
                    human_review_packets_table.c.packet_id == packet.packet_id
                )
            )
        ).all()
        assert rows == []


async def test_successful_write_persists_all_four_tables_atomically(
    migrated_database: MigratedDatabase,
) -> None:
    chain = await _seed_valid_chain(migrated_database)
    packet, claims, citations, links = _packet_aggregate(chain)

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.human_review_packets.add(packet, claims, citations, links)

    async with migrated_database.engine.connect() as connection:
        packet_rows = (
            await connection.execute(
                select(human_review_packets_table).where(
                    human_review_packets_table.c.packet_id == packet.packet_id
                )
            )
        ).all()
        assert len(packet_rows) == 1
        claim_rows = (
            await connection.execute(
                select(claims_table).where(claims_table.c.packet_id == packet.packet_id)
            )
        ).all()
        assert len(claim_rows) == 1
        citation_rows = (
            await connection.execute(
                select(citations_table).where(citations_table.c.packet_id == packet.packet_id)
            )
        ).all()
        assert len(citation_rows) == 1
        link_rows = (
            await connection.execute(
                select(claim_evidence_links_table).where(
                    claim_evidence_links_table.c.packet_id == packet.packet_id
                )
            )
        ).all()
        assert len(link_rows) == 1


async def test_no_update_path_exists_for_any_of_the_four_tables(
    migrated_database: MigratedDatabase,
) -> None:
    """Structural proof of append-only-ness: ``PostgresHumanReviewPacketRepository``
    exposes no ``update``/``delete`` method at all."""
    import app.adapters.postgres.retrieval_repositories as module

    source = module.__file__
    assert source is not None
    with open(source, encoding="utf-8") as handle:
        repo_source = handle.read()
    # Scoped structural check: within PostgresHumanReviewPacketRepository's
    # own class body there is no "async def update"/"async def delete".
    class_start = repo_source.index("class PostgresHumanReviewPacketRepository")
    class_body = repo_source[class_start:]
    assert "async def update" not in class_body
    assert "async def delete" not in class_body


class _AlwaysFailingHumanReviewPacketRepository:
    """See ``tests/db/test_retrieval_service_atomicity.py``'s identical
    ``_AlwaysFailingRetrievalRunRepository`` double -- reused here to prove
    the same "zero audit events on persistence failure" guarantee holds for
    ``BuildHumanReviewPacket`` when every OTHER dependency
    (``PostgresAssessmentRepository``, ``PostgresExplanationRepository``,
    ``PostgresEvidenceBundleRepository``, ``PostgresEvidenceChunkRepository``,
    ``PostgresReviewRepository``, ``PostgresAuditRepository``) is a real
    Postgres adapter, not only in-memory."""

    async def add(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
    ) -> None:
        raise ChecksumIntegrityError("simulated checksum failure against real Postgres deps")

    async def get(
        self, packet_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        raise NotImplementedError

    async def get_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        raise NotImplementedError


async def test_build_human_review_packet_appends_no_audit_event_against_real_postgres_on_failure(
    migrated_database: MigratedDatabase,
) -> None:
    """Mirrors ``tests/db/test_retrieval_service_atomicity.py``'s
    ``test_create_evidence_bundle_appends_no_audit_event_against_real_postgres_on_failure``
    and ``tests/db/test_evidence_corpus_atomicity.py``'s
    ``test_register_evidence_corpus_service_rolls_back_via_real_postgres_unit_of_work``:
    proves ``BuildHumanReviewPacket``'s separate, post-write
    ``self._audit.append(...)`` call is never reached when the aggregate
    write itself fails, against two real Postgres unit-of-work objects (one
    for the failing aggregate write, one for the audit repository whose
    emptiness this test asserts)."""
    chain = await _seed_valid_chain(migrated_database)

    session = migrated_database.session_factory()
    try:
        assessments = PostgresAssessmentRepository(session)
        explanations = PostgresExplanationRepository(session)
        evidence_bundles = PostgresEvidenceBundleRepository(session)
        evidence_chunks = PostgresEvidenceChunkRepository(session)
        reviews = PostgresReviewRepository(session)
        audit_repo = PostgresAuditRepository(session)
        failing_packets: HumanReviewPacketRepository = _AlwaysFailingHumanReviewPacketRepository()
        clock = FixedClock(start=FIXED_TIME)

        service = BuildHumanReviewPacket(
            assessments,
            explanations,
            evidence_bundles,
            evidence_chunks,
            reviews,
            failing_packets,
            audit_repo,
            clock,
        )
        command = BuildHumanReviewPacketCommand(
            explanation_id=chain.explanation_id,
            evidence_bundle_id=chain.evidence_bundle_id,
        )

        with pytest.raises(ChecksumIntegrityError):
            await service.execute(command)

        events = await audit_repo.list_all()
        assert events == []
    finally:
        await session.close()
