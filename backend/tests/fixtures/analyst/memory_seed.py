"""In-memory equivalent of ``tests.fixtures.analyst.db_seed.seed_human_review_packet``
(Phase 6 Task 6E), for orchestration/service/CLI/API tests that need a real,
fully-linked ``HumanReviewPacket`` -> ``ExplanationPacket`` -> ``EvidenceBundle``
chain without a live database.

Builds every parent row through real in-memory repository ``add``/
``add_many``/``add_complete_aggregate`` calls (never a hand-rolled dict),
mirroring ``db_seed.py``'s identical "never a raw insert" discipline, so an
``AnalystAgent`` exercised against the returned bundles sees exactly the same
shape of data ``app.repositories.retrieval_interfaces``'s real adapters would
return.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.adapters.memory import InMemoryRepositoryBundle
from app.adapters.memory_retrieval import InMemoryRetrievalRepositoryBundle
from app.adapters.postgres.retrieval_mappers import (
    recompute_bundle_checksum,
    recompute_content_checksum,
    recompute_explanation_checksum,
    recompute_human_review_packet_checksum,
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
        source_system="test", source_id="analyst-memory-seed", retrieved_or_ingested_at=SEED_TIME
    )


async def seed_human_review_packet_in_memory(
    retrieval_bundle: InMemoryRetrievalRepositoryBundle,
    main_bundle: InMemoryRepositoryBundle,
    *,
    packet_id: UUID | None = None,
    packet_overrides: dict[str, Any] | None = None,
) -> UUID:
    """Builds and writes one complete, real, valid ``HumanReviewPacket`` (no
    claims/citations/links) into the given in-memory bundles, plus every
    Phase 5A parent row it requires. Returns the new ``packet_id``.

    ``packet_overrides`` (e.g. ``should_abstain``/``abstention_reason_codes``/
    ``uncertainty_lower``/``uncertainty_upper``) are applied *before* the
    checksum is (re)computed, so the written packet is always genuinely
    valid/checksum-consistent -- never a private-storage mutation after the
    fact (``HumanReviewPacketRepository`` has no ``UPDATE`` path by design).
    """
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()

    manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=dataset_snapshot_id, scenario_ids=[scenario_id]
    )
    await retrieval_bundle.evidence_corpus_manifests.add(manifest)

    content = "Fixture analyst-seed document content."
    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=content,
        content_checksum=recompute_content_checksum(content),
    )
    await retrieval_bundle.evidence_documents.add_many([document])

    chunk_content = "Fixture analyst-seed chunk content."
    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=chunk_content,
        content_checksum=recompute_content_checksum(chunk_content),
    )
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

    assessment = make_assessment()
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
    await retrieval_bundle.explanations.add(explanation, [], rule_components)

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
    if packet_overrides:
        packet = packet.model_copy(update=packet_overrides)
    checksum = recompute_human_review_packet_checksum(packet, [], [], [])
    packet = packet.model_copy(update={"checksum": checksum})
    await retrieval_bundle.human_review_packets.add(packet, [], [], [])

    return packet.packet_id
