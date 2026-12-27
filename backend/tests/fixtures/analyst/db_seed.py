"""Shared Postgres seed helper for Phase 6 Task 6D's database-layer test
suites (``tests/contract/test_analyst_repository_contract.py``,
``tests/db/test_analyst_migrations.py``,
``tests/db/test_analyst_immutability.py``,
``tests/db/test_analyst_atomicity.py``).

Every Task 6D Postgres table ultimately roots back to exactly one real
``human_review_packets`` row (``generation_attempts.human_review_packet_id``
is the only Phase 6 foreign key into a Phase 5A table, ADR-0014 D11). This
module builds that one real row -- and every Phase 5A parent it in turn
requires (evidence corpus -> retrieval run/bundle -> assessment ->
explanation) -- via real repository ``add``/``add_many``/
``add_complete_aggregate`` calls, never a hand-rolled raw insert, mirroring
``tests/db/test_claims_migrations.py``'s ``_seed_chain``/
``tests/db/test_claims_atomicity.py``'s ``_seed_valid_chain`` exactly (this
module exists so those two nearly-identical private helpers are not
duplicated a third time for Task 6D's four analyst test files).
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.postgres.repositories import PostgresAssessmentRepository
from app.adapters.postgres.retrieval_mappers import (
    recompute_bundle_checksum,
    recompute_content_checksum,
    recompute_explanation_checksum,
    recompute_human_review_packet_checksum,
)
from app.adapters.postgres.retrieval_repositories import (
    PostgresEvidenceChunkRepository,
    PostgresEvidenceCorpusManifestRepository,
    PostgresEvidenceDocumentRepository,
    PostgresExplanationRepository,
    PostgresHumanReviewPacketRepository,
    PostgresRetrievalConfigurationRepository,
    PostgresRetrievalRunRepository,
)
from app.schemas.claims import HumanReviewPacket
from app.schemas.enums import EvidentiaryStance, ExplanationKind, RiskTier, RuleComponentKind
from app.schemas.explanation import ExplanationPacket, RuleExplanationComponent
from app.schemas.provenance import Provenance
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

SEED_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _provenance() -> Provenance:
    return Provenance(
        source_system="test", source_id="analyst-seed", retrieved_or_ingested_at=SEED_TIME
    )


async def seed_human_review_packet(session: AsyncSession, *, packet_id: UUID | None = None) -> UUID:
    """Builds and writes one complete, real, valid ``HumanReviewPacket`` (no
    claims/citations/links -- Task 6D's tables never need any) via
    ``session``, plus every Phase 5A parent row it requires -- never
    committed here (contract-test sessions read their own uncommitted
    writes back within the same test; ``tests/db`` sessions commit
    themselves at whichever point their own test needs). Returns the new
    ``packet_id`` (``packet_id`` may be supplied explicitly; a fresh one is
    minted otherwise).
    """
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()

    manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=dataset_snapshot_id, scenario_ids=[scenario_id]
    )
    await PostgresEvidenceCorpusManifestRepository(session).add(manifest)

    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Fixture analyst-seed document content.",
    )
    document = document.model_copy(
        update={"content_checksum": recompute_content_checksum(document.content)}
    )
    await PostgresEvidenceDocumentRepository(session).add_many([document])

    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Fixture analyst-seed chunk content.",
    )
    chunk = chunk.model_copy(update={"content_checksum": recompute_content_checksum(chunk.content)})
    await PostgresEvidenceChunkRepository(session).add_many([chunk])

    config = make_retrieval_configuration()
    await PostgresRetrievalConfigurationRepository(session).add(config)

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
    await PostgresRetrievalRunRepository(session).add_complete_aggregate(run, [item], bundle)

    assessment = make_assessment()
    await PostgresAssessmentRepository(session).add(assessment)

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
        evidence_bundle_id=bundle.bundle_id,
        ruleset_id="deterministic-rules-baseline",
        ruleset_version="v1",
        should_abstain=False,
        provenance=_provenance(),
        created_at=SEED_TIME,
        disclosure="Fixture disclosure.",
        checksum="0" * 64,
    )
    explanation = explanation.model_copy(
        update={"checksum": recompute_explanation_checksum(explanation, [], rule_components)}
    )
    await PostgresExplanationRepository(session).add(explanation, [], rule_components)

    packet = HumanReviewPacket(
        packet_id=packet_id if packet_id is not None else uuid4(),
        schema_version="human-review-packet-v1",
        dataset_snapshot_id=None,
        scenario_id=None,
        assessment_id=assessment.assessment_id,
        explanation_id=explanation.explanation_id,
        evidence_bundle_id=bundle.bundle_id,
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
        created_at=SEED_TIME,
        disclosure="Fixture disclosure.",
        checksum="0" * 64,
    )
    checksum = recompute_human_review_packet_checksum(packet, [], [], [])
    packet = packet.model_copy(update={"checksum": checksum})
    await PostgresHumanReviewPacketRepository(session).add(packet, [], [], [])

    return packet.packet_id
