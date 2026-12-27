"""Integration tests for ``BuildHumanReviewPacket`` (ADR-0013, Task 5A-4B)
against real in-memory repository I/O, including the audit-event side
effect (the three-part audit test's Part 1/Part 2 -- Part 3 reuses the
existing generic append-only trigger test,
``tests/db/test_audit_immutability.py``, which is action-agnostic and needs
no per-action reimplementation).

Mirrors ``tests/integration/test_explanation_services.py``'s structure:
seeds a real, deterministic-rules ``Assessment`` -> ``ExplanationPacket``
via the real, unmodified ``ExplainDeterministicAssessment`` service, then a
real, hand-constructed evidence corpus/retrieval-run/bundle (mirroring
``tests/contract/test_claims_repositories.py``'s own aggregate-construction
convention -- a synthetic, hand-built fixture, no real retriever needed),
then exercises the real ``BuildHumanReviewPacket`` service end-to-end.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.adapters.memory import InMemoryRepositoryBundle, build_in_memory_repository_bundle
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
    build_in_memory_retrieval_repository_bundle,
)
from app.adapters.postgres.retrieval_mappers import (
    recompute_bundle_checksum,
    recompute_content_checksum,
    recompute_explanation_checksum,
)
from app.clock import FixedClock
from app.repositories.errors import RecordNotFoundError
from app.schemas.assessment import Assessment
from app.schemas.enums import (
    AuditAction,
    ClaimType,
    EvidentiaryStance,
    ExplanationKind,
    ReviewStatus,
)
from app.schemas.explanation import ExplanationPacket, FeatureContribution
from app.schemas.provenance import Provenance
from app.schemas.retrieval import EvidenceBundle
from app.services.claims import resolve_claims_citations_and_links
from app.services.commands import (
    BuildHumanReviewPacketCommand,
    ExplainDeterministicAssessmentCommand,
)
from app.services.explanation import ExplainDeterministicAssessment
from app.services.review_packet import BuildHumanReviewPacket
from tests.fixtures.explanation.rules_explanation_fixtures import (
    build_adversarial_affiliation_assessment,
)
from tests.unit.schemas.factories import (
    make_evidence_bundle,
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_human_review,
    make_ranked_evidence_item,
    make_retrieval_configuration,
    make_retrieval_run,
)

FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class _Environment:
    main_bundle: InMemoryRepositoryBundle
    retrieval_bundle: InMemoryRetrievalRepositoryBundle
    assessment: Assessment
    explanation: ExplanationPacket
    evidence_bundle: EvidenceBundle
    build_packet: BuildHumanReviewPacket
    clock: FixedClock


async def _seed_environment() -> _Environment:
    main_bundle = build_in_memory_repository_bundle()
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    clock = FixedClock(start=FIXED_TIME)

    assessment = build_adversarial_affiliation_assessment()
    await main_bundle.assessments.add(assessment)

    explain = ExplainDeterministicAssessment(
        main_bundle.assessments, retrieval_bundle.explanations, main_bundle.audit, clock
    )
    explanation = await explain.execute(
        ExplainDeterministicAssessmentCommand(assessment_id=assessment.assessment_id)
    )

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
        content="Fixture supporting document content for BuildHumanReviewPacket.",
    )
    document = document.model_copy(
        update={"content_checksum": recompute_content_checksum(document.content)}
    )
    contradicting_document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Fixture contradicting document content for BuildHumanReviewPacket.",
        evidentiary_stance=EvidentiaryStance.CONTRADICTING,
    )
    contradicting_document = contradicting_document.model_copy(
        update={"content_checksum": recompute_content_checksum(contradicting_document.content)}
    )
    await retrieval_bundle.evidence_documents.add_many([document, contradicting_document])

    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Fixture supporting chunk content for citation grounding.",
    )
    chunk = chunk.model_copy(update={"content_checksum": recompute_content_checksum(chunk.content)})
    contradicting_chunk = make_evidence_chunk(
        evidence_document_id=contradicting_document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Fixture contradicting chunk content for citation grounding.",
    )
    contradicting_chunk = contradicting_chunk.model_copy(
        update={"content_checksum": recompute_content_checksum(contradicting_chunk.content)}
    )
    await retrieval_bundle.evidence_chunks.add_many([chunk, contradicting_chunk])

    config = make_retrieval_configuration()
    await retrieval_bundle.retrieval_configurations.add(config)

    run = make_retrieval_run(
        retrieval_configuration_id=config.retrieval_configuration_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
    )
    supporting_item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=document.evidence_document_id,
        rank=0,
        classification=EvidentiaryStance.SUPPORTING,
    )
    contradicting_item = make_ranked_evidence_item(
        evidence_chunk_id=contradicting_chunk.evidence_chunk_id,
        evidence_document_id=contradicting_document.evidence_document_id,
        rank=1,
        classification=EvidentiaryStance.CONTRADICTING,
    )
    items = [supporting_item, contradicting_item]
    evidence_bundle = make_evidence_bundle(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        retrieval_configuration_id=config.retrieval_configuration_id,
        retrieval_run_id=run.retrieval_run_id,
        items=items,
    )
    evidence_bundle = evidence_bundle.model_copy(
        update={"checksum": recompute_bundle_checksum(run, items, evidence_bundle)}
    )
    await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, items, evidence_bundle)

    build_packet = BuildHumanReviewPacket(
        main_bundle.assessments,
        retrieval_bundle.explanations,
        retrieval_bundle.evidence_bundles,
        retrieval_bundle.evidence_chunks,
        main_bundle.reviews,
        retrieval_bundle.human_review_packets,
        main_bundle.audit,
        clock,
    )

    return _Environment(
        main_bundle=main_bundle,
        retrieval_bundle=retrieval_bundle,
        assessment=assessment,
        explanation=explanation,
        evidence_bundle=evidence_bundle,
        build_packet=build_packet,
        clock=clock,
    )


async def test_build_human_review_packet_happy_path_persists_claims_citations_and_links() -> None:
    env = await _seed_environment()
    build_packet = env.build_packet
    explanation = env.explanation
    evidence_bundle = env.evidence_bundle
    retrieval_bundle = env.retrieval_bundle

    packet = await build_packet.execute(
        BuildHumanReviewPacketCommand(
            explanation_id=explanation.explanation_id, evidence_bundle_id=evidence_bundle.bundle_id
        )
    )

    assert packet.supporting_evidence_count == 1
    assert packet.contradicting_evidence_count == 1

    loaded_packet, loaded_claims, loaded_citations, loaded_links = (
        await retrieval_bundle.human_review_packets.get(packet.packet_id)
    )
    assert loaded_packet == packet
    assert len(loaded_citations) == 2
    assert len(loaded_links) >= 1

    support_claim = next(
        claim for claim in loaded_claims if claim.claim_type == ClaimType.EVIDENCE_SUPPORT
    )
    assert len(support_claim.contradicting_citation_ids) == 1
    contradicting_citation = next(
        citation
        for citation in loaded_citations
        if citation.classification == EvidentiaryStance.CONTRADICTING
    )
    assert contradicting_citation.citation_id in support_claim.contradicting_citation_ids


async def test_build_human_review_packet_records_exactly_one_audit_event_with_expected_shape() -> (
    None
):
    env = await _seed_environment()
    build_packet = env.build_packet
    explanation = env.explanation
    evidence_bundle = env.evidence_bundle
    main_bundle = env.main_bundle
    clock = env.clock

    packet = await build_packet.execute(
        BuildHumanReviewPacketCommand(
            explanation_id=explanation.explanation_id, evidence_bundle_id=evidence_bundle.bundle_id
        )
    )

    events = await main_bundle.audit.list_all()
    assert len(events) == 2  # one EXPLANATION_GENERATED (seeding) + one HUMAN_REVIEW_PACKET_BUILT
    packet_events = [
        event for event in events if event.action == AuditAction.HUMAN_REVIEW_PACKET_BUILT
    ]
    assert len(packet_events) == 1
    event = packet_events[0]
    assert event.subject_type == "HumanReviewPacket"
    assert event.subject_id == packet.packet_id
    assert event.occurred_at == clock.now()
    assert event.is_synthetic is True
    assert event.details["explanation_id"] == str(explanation.explanation_id)
    assert event.details["evidence_bundle_id"] == str(evidence_bundle.bundle_id)
    assert event.provenance is not None


async def test_build_human_review_packet_never_writes_a_human_review_reflects_existing() -> None:
    env = await _seed_environment()
    build_packet = env.build_packet
    explanation = env.explanation
    evidence_bundle = env.evidence_bundle
    main_bundle = env.main_bundle
    assessment = env.assessment

    packet_before = await build_packet.execute(
        BuildHumanReviewPacketCommand(
            explanation_id=explanation.explanation_id, evidence_bundle_id=evidence_bundle.bundle_id
        )
    )
    assert packet_before.decision is None
    reviews_before = await main_bundle.reviews.list_for_assessment(assessment.assessment_id)
    assert reviews_before == []

    review = make_human_review(
        assessment_id=assessment.assessment_id,
        decision=ReviewStatus.APPROVED,
        reviewer_id="analyst-1",
    )
    await main_bundle.reviews.add(review)

    packet_after = await build_packet.execute(
        BuildHumanReviewPacketCommand(
            explanation_id=explanation.explanation_id, evidence_bundle_id=evidence_bundle.bundle_id
        )
    )
    assert packet_after.decision == ReviewStatus.APPROVED
    assert packet_after.reviewer_id == "analyst-1"
    # Building the packet never itself created another review -- exactly
    # the one review submitted above still exists.
    reviews_after = await main_bundle.reviews.list_for_assessment(assessment.assessment_id)
    assert len(reviews_after) == 1
    assert reviews_after[0].review_id == review.review_id
    # The two packets are genuinely distinct rows, never a mutation.
    assert packet_before.packet_id != packet_after.packet_id


async def test_build_human_review_packet_raises_not_found_for_unknown_explanation_and_appends_no_audit_event() -> (  # noqa: E501
    None
):
    env = await _seed_environment()
    build_packet = env.build_packet
    evidence_bundle = env.evidence_bundle
    main_bundle = env.main_bundle

    events_before = await main_bundle.audit.list_all()
    with pytest.raises(RecordNotFoundError):
        await build_packet.execute(
            BuildHumanReviewPacketCommand(
                explanation_id=uuid4(), evidence_bundle_id=evidence_bundle.bundle_id
            )
        )
    events_after = await main_bundle.audit.list_all()
    assert events_after == events_before


async def test_resolve_claims_citations_and_links_rejects_unsupported_chunk_id() -> None:
    """Unsupported citation (nonexistent chunk id) rejected at build time
    (plan section I) -- a hand-constructed ``EvidenceBundle`` fixture
    referencing a chunk id never registered in ``evidence_chunks``, exactly
    mirroring the existing "no real retriever needed" convention already
    used for Task 5A-2B/5A-3's own ownership tests."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    explanation = _minimal_logistic_explanation()
    bogus_item = make_ranked_evidence_item(
        evidence_chunk_id=uuid4(), evidence_document_id=uuid4(), rank=0
    )
    bundle = make_evidence_bundle(
        dataset_snapshot_id=explanation.dataset_snapshot_id,
        scenario_id=explanation.scenario_id,
        items=[bogus_item],
    )
    with pytest.raises(RecordNotFoundError):
        await resolve_claims_citations_and_links(
            evidence_chunks=retrieval_bundle.evidence_chunks,
            explanation=explanation,
            evidence_bundle=bundle,
            assessment=None,
            created_at=FIXED_TIME,
        )


def _minimal_logistic_explanation() -> ExplanationPacket:
    return ExplanationPacket(
        explanation_id=uuid4(),
        schema_version="explanation-packet-v1",
        explanation_kind=ExplanationKind.LOGISTIC_REGRESSION,
        explanation_generator_id="test-generator",
        explanation_generator_version="1.0.0",
        dataset_snapshot_id=uuid4(),
        scenario_id=uuid4(),
        model_id=uuid4(),
        model_version="v1",
        training_run_id=uuid4(),
        raw_probability=0.5,
        calibrated_probability=0.5,
        threshold=0.5,
        calibration_present=True,
        should_abstain=False,
        provenance=Provenance(
            source_system="test", source_id="test-1", retrieved_or_ingested_at=FIXED_TIME
        ),
        created_at=FIXED_TIME,
        disclosure="Fixture disclosure.",
        checksum="0" * 64,
    )


async def _seed_logistic_environment(
    *,
    bundle_dataset_snapshot_id: UUID,
    bundle_scenario_id: UUID,
    explanation_dataset_snapshot_id: UUID,
    explanation_scenario_id: UUID,
) -> tuple[InMemoryRetrievalRepositoryBundle, ExplanationPacket, EvidenceBundle]:
    """Seeds a full, valid evidence-corpus/retrieval-run/``EvidenceBundle``
    chain (real, always-populated ``dataset_snapshot_id``/``scenario_id``:
    the caller-supplied ``bundle_dataset_snapshot_id``/``bundle_scenario_id``)
    plus one real, persisted LOGISTIC_REGRESSION ``ExplanationPacket`` whose
    own ``dataset_snapshot_id``/``scenario_id`` are the independently
    caller-supplied ``explanation_dataset_snapshot_id``/
    ``explanation_scenario_id`` -- so a caller can construct either an
    agreeing or a deliberately conflicting pair (2026-08-05 production-
    defect regression test below).

    LOGISTIC_REGRESSION is used here, unlike ``_seed_environment``'s
    DETERMINISTIC_RULES, because only LOGISTIC_REGRESSION's
    ``ExplanationPacket`` ever carries a non-null ``dataset_snapshot_id``/
    ``scenario_id`` at all (``backend/app/schemas/explanation.py``) -- the
    one dimension this regression test exists to exercise.
    """
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()

    manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=bundle_dataset_snapshot_id, scenario_ids=[bundle_scenario_id]
    )
    await retrieval_bundle.evidence_corpus_manifests.add(manifest)

    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=bundle_dataset_snapshot_id,
        scenario_id=bundle_scenario_id,
        content="Fixture document content for the ownership-provenance regression test.",
    )
    document = document.model_copy(
        update={"content_checksum": recompute_content_checksum(document.content)}
    )
    await retrieval_bundle.evidence_documents.add_many([document])

    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=bundle_dataset_snapshot_id,
        scenario_id=bundle_scenario_id,
        content="Fixture chunk content for the ownership-provenance regression test.",
    )
    chunk = chunk.model_copy(update={"content_checksum": recompute_content_checksum(chunk.content)})
    await retrieval_bundle.evidence_chunks.add_many([chunk])

    config = make_retrieval_configuration()
    await retrieval_bundle.retrieval_configurations.add(config)

    run = make_retrieval_run(
        retrieval_configuration_id=config.retrieval_configuration_id,
        dataset_snapshot_id=bundle_dataset_snapshot_id,
        scenario_id=bundle_scenario_id,
    )
    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=document.evidence_document_id,
        rank=0,
        classification=EvidentiaryStance.SUPPORTING,
    )
    evidence_bundle = make_evidence_bundle(
        dataset_snapshot_id=bundle_dataset_snapshot_id,
        scenario_id=bundle_scenario_id,
        retrieval_configuration_id=config.retrieval_configuration_id,
        retrieval_run_id=run.retrieval_run_id,
        items=[item],
    )
    evidence_bundle = evidence_bundle.model_copy(
        update={"checksum": recompute_bundle_checksum(run, [item], evidence_bundle)}
    )
    await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, [item], evidence_bundle)

    explanation_id = uuid4()
    feature_contribution = FeatureContribution(
        feature_contribution_id=uuid4(),
        explanation_id=explanation_id,
        feature_position=0,
        feature_name="fixture_feature",
        feature_set_version="v1",
        raw_value=1.0,
        preprocessed_value=1.0,
        coefficient=0.5,
        contribution=0.5,
    )
    explanation = ExplanationPacket(
        explanation_id=explanation_id,
        schema_version="explanation-packet-v1",
        explanation_kind=ExplanationKind.LOGISTIC_REGRESSION,
        explanation_generator_id="test-generator",
        explanation_generator_version="1.0.0",
        dataset_snapshot_id=explanation_dataset_snapshot_id,
        scenario_id=explanation_scenario_id,
        model_id=uuid4(),
        model_version="v1",
        training_run_id=uuid4(),
        retrieval_run_id=run.retrieval_run_id,
        evidence_bundle_id=evidence_bundle.bundle_id,
        raw_probability=0.6,
        calibrated_probability=0.55,
        threshold=0.5,
        calibration_present=True,
        should_abstain=False,
        provenance=Provenance(
            source_system="test", source_id="test-1", retrieved_or_ingested_at=FIXED_TIME
        ),
        created_at=FIXED_TIME,
        disclosure="Fixture disclosure.",
        checksum="0" * 64,
    )
    explanation = explanation.model_copy(
        update={"checksum": recompute_explanation_checksum(explanation, [feature_contribution], [])}
    )
    await retrieval_bundle.explanations.add(explanation, [feature_contribution], [])

    return retrieval_bundle, explanation, evidence_bundle


async def test_build_human_review_packet_derives_ownership_from_evidence_bundle() -> None:
    """Regression test for the 2026-08-05 production defect (security-
    governance-reviewer finding, independently confirmed by test-auditor):
    ``compose_human_review_packet`` previously sourced
    ``HumanReviewPacket.dataset_snapshot_id``/``scenario_id`` from
    ``ExplanationPacket`` (nullable, ``None`` for DETERMINISTIC_RULES)
    instead of ``EvidenceBundle`` (always non-null) -- silently defeating
    both adapters' repository-level cross-scenario/cross-snapshot citation-
    ownership check for every DETERMINISTIC_RULES packet, the only family
    ``_seed_environment`` above exercises end-to-end.

    LOGISTIC_REGRESSION is used here instead -- the only explanation family
    whose own ``dataset_snapshot_id``/``scenario_id`` are ever non-null --
    specifically so a genuinely conflicting ``ExplanationPacket`` can be
    constructed at all, and this test exercises the real
    ``BuildHumanReviewPacket`` service end-to-end (never a hand-built
    aggregate, unlike ``tests/contract/test_claims_repositories.py``'s own
    ownership tests), through the real, current production code.

    Against the pre-fix implementation (which sourced ownership from
    ``explanation`` and never compared it to ``evidence_bundle`` at all),
    part 2 below would not have raised anything -- the mismatched
    ``ExplanationPacket`` would have been silently accepted and a
    ``HumanReviewPacket`` with the wrong ownership context would have been
    persisted -- so ``pytest.raises`` would fail with "DID NOT RAISE"
    against that prior behavior, proving this test genuinely exercises the
    fix.

    Adapter-agnostic by construction: the raise happens inside the pure
    ``compose_human_review_packet`` function, before either adapter's
    ``HumanReviewPacketRepository.add`` is ever called -- so this one
    in-memory test covers both adapters' behavior for this specific defect
    without needing a dedicated PostgreSQL duplicate (PostgreSQL/in-memory
    parity for the *unaffected* downstream ownership/checksum/rollback
    machinery remains separately covered by
    ``tests/contract/test_claims_repositories.py`` and
    ``tests/db/test_claims_atomicity.py``, both parametrized over both
    adapters and re-run unmodified by this fix).
    """
    main_bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=FIXED_TIME)

    # 1. Authoritative-source case: EvidenceBundle and ExplanationPacket
    # agree. Proves the persisted packet's ownership fields equal
    # EvidenceBundle's (not merely "whatever explanation happened to have"),
    # per the finalized contract.
    shared_dataset_snapshot_id = uuid4()
    shared_scenario_id = uuid4()
    agreeing_retrieval_bundle, agreeing_explanation, agreeing_evidence_bundle = (
        await _seed_logistic_environment(
            bundle_dataset_snapshot_id=shared_dataset_snapshot_id,
            bundle_scenario_id=shared_scenario_id,
            explanation_dataset_snapshot_id=shared_dataset_snapshot_id,
            explanation_scenario_id=shared_scenario_id,
        )
    )
    agreeing_build_packet = BuildHumanReviewPacket(
        main_bundle.assessments,
        agreeing_retrieval_bundle.explanations,
        agreeing_retrieval_bundle.evidence_bundles,
        agreeing_retrieval_bundle.evidence_chunks,
        main_bundle.reviews,
        agreeing_retrieval_bundle.human_review_packets,
        main_bundle.audit,
        clock,
    )
    agreeing_packet = await agreeing_build_packet.execute(
        BuildHumanReviewPacketCommand(
            explanation_id=agreeing_explanation.explanation_id,
            evidence_bundle_id=agreeing_evidence_bundle.bundle_id,
        )
    )
    assert agreeing_packet.dataset_snapshot_id == agreeing_evidence_bundle.dataset_snapshot_id
    assert agreeing_packet.scenario_id == agreeing_evidence_bundle.scenario_id
    # The corrected checksum genuinely covers the corrected (now non-null)
    # ownership fields -- part of the existing canonical field set, not a
    # checksum redesign.
    loaded_packet, _claims, _citations, _links = (
        await agreeing_retrieval_bundle.human_review_packets.get(agreeing_packet.packet_id)
    )
    assert loaded_packet.dataset_snapshot_id == agreeing_evidence_bundle.dataset_snapshot_id
    assert loaded_packet.checksum == agreeing_packet.checksum

    # 2. Mismatch-rejection case: ExplanationPacket's dataset_snapshot_id/
    # scenario_id deliberately disagree with EvidenceBundle's.
    mismatched_retrieval_bundle, mismatched_explanation, mismatched_evidence_bundle = (
        await _seed_logistic_environment(
            bundle_dataset_snapshot_id=uuid4(),
            bundle_scenario_id=uuid4(),
            explanation_dataset_snapshot_id=uuid4(),
            explanation_scenario_id=uuid4(),
        )
    )
    mismatched_build_packet = BuildHumanReviewPacket(
        main_bundle.assessments,
        mismatched_retrieval_bundle.explanations,
        mismatched_retrieval_bundle.evidence_bundles,
        mismatched_retrieval_bundle.evidence_chunks,
        main_bundle.reviews,
        mismatched_retrieval_bundle.human_review_packets,
        main_bundle.audit,
        clock,
    )
    events_before = await main_bundle.audit.list_all()
    with pytest.raises(ValueError, match="disagrees with EvidenceBundle") as excinfo:
        await mismatched_build_packet.execute(
            BuildHumanReviewPacketCommand(
                explanation_id=mismatched_explanation.explanation_id,
                evidence_bundle_id=mismatched_evidence_bundle.bundle_id,
            )
        )
    # No evaluation-truth wording leaks into the rejection error.
    error_message = str(excinfo.value).lower()
    assert "relevance_label" not in error_message
    assert "ground_truth" not in error_message
    # No successful audit event -- the raise happens inside the pure
    # compose_human_review_packet call, strictly before BuildHumanReviewPacket
    # .execute reaches either HumanReviewPacketRepository.add (step 13) or
    # the audit-event append (steps 14-15); .add is therefore never called at
    # all for this failed build, so no HumanReviewPacket/AnalysisClaim/
    # EvidenceCitation/ClaimEvidenceLink is ever written -- the audit-event
    # invariant below is the same proof technique already established by
    # test_build_human_review_packet_raises_not_found_for_unknown_
    # explanation_and_appends_no_audit_event above.
    events_after = await main_bundle.audit.list_all()
    assert events_after == events_before
    # Prerequisite authoritative records (the real seeded chunk) remain
    # intact -- this failed build touched none of them.
    seeded_chunk_id = mismatched_evidence_bundle.items[0].evidence_chunk_id
    seeded_chunk = await mismatched_retrieval_bundle.evidence_chunks.get(seeded_chunk_id)
    assert seeded_chunk.evidence_chunk_id == seeded_chunk_id
