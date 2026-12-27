"""HTTP-level tests for the Phase 5A read-only evidence/evidence-bundle/
explanation/review-packet/retrieval-evaluation API (ADR-0013, Task 5A-5).

Builds its own isolated ``FastAPI`` app/client per test, mirroring
``test_evaluation_routes.py``'s exact ``_build_evaluation_api_app`` shape
(``retrieval_repositories=...`` in place of ``evaluation_repositories=...``).
Every route under test here is a GET; every test additionally asserts
``response.request.method == "GET"`` as a runtime confirmation that no
mutating verb was ever issued -- matching decision W.5 (no bounded POST
retrieval/benchmark-trigger endpoint anywhere in this API).
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
    build_in_memory_retrieval_repository_bundle,
)
from app.adapters.postgres.retrieval_mappers import (
    recompute_bundle_checksum,
    recompute_content_checksum,
    recompute_explanation_checksum,
    recompute_human_review_packet_checksum,
)
from app.api.app import create_app
from app.clock import FixedClock
from app.explanation.packet import assemble_rules_packet
from app.explanation.rules_explainer import compute_rule_explanation
from app.schemas.claims import HumanReviewPacket
from app.schemas.enums import ReviewStatus
from app.schemas.provenance import Provenance
from app.scoring.rules import RuleBasedRiskModel
from app.services.commands import CompleteAssessmentReviewCommand
from app.services.reviews import CompleteAssessmentReview
from tests.fixtures.explanation.rules_explanation_fixtures import (
    build_adversarial_affiliation_assessment,
)
from tests.unit.schemas.factories import (
    make_evidence_bundle,
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_human_review_packet,
    make_ranked_evidence_item,
    make_retrieval_configuration,
    make_retrieval_evaluation_result,
    make_retrieval_run,
)

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)

_FORBIDDEN_ERROR_SUBSTRINGS = (
    "Traceback",
    "traceback",
    "Error'>",
    "<class '",
    "app.repositories",
    "app.services",
)


def _build_app(retrieval_repositories: InMemoryRetrievalRepositoryBundle) -> FastAPI:
    return create_app(
        repositories=build_in_memory_repository_bundle(),
        evaluation_repositories=build_in_memory_evaluation_repository_bundle(),
        retrieval_repositories=retrieval_repositories,
        clock=FixedClock(start=START_TIME),
        risk_model=RuleBasedRiskModel(),
    )


async def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    )


# --- evidence documents --------------------------------------------------------


async def test_list_evidence_documents_returns_documents_ordered_by_document_id() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    manifest = make_evidence_corpus_manifest()
    await retrieval_bundle.evidence_corpus_manifests.add(manifest)
    content_a = "fixture document A content"
    content_b = "fixture document B content"
    doc_a = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        content=content_a,
        content_checksum=recompute_content_checksum(content_a),
    )
    doc_b = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        content=content_b,
        content_checksum=recompute_content_checksum(content_b),
    )
    # Seed in reverse-of-expected order to prove the API sorts, not merely
    # passes through insertion/storage order (plan section N/S).
    ordered_ids = sorted([doc_a.evidence_document_id, doc_b.evidence_document_id], key=str)
    first_to_insert = doc_a if doc_a.evidence_document_id == ordered_ids[-1] else doc_b
    second_to_insert = doc_b if first_to_insert is doc_a else doc_a
    await retrieval_bundle.evidence_documents.add_many([first_to_insert, second_to_insert])

    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/evidence/corpora/{manifest.manifest_id}/documents")

    assert response.status_code == 200
    assert response.request.method == "GET"
    body = response.json()
    assert [row["evidence_document_id"] for row in body] == [str(i) for i in ordered_ids]


# --- evidence bundles -----------------------------------------------------------


async def test_get_evidence_bundle_returns_bundle_with_disclosure() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    manifest = make_evidence_corpus_manifest()
    await retrieval_bundle.evidence_corpus_manifests.add(manifest)
    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        content="fixture content",
        content_checksum=recompute_content_checksum("fixture content"),
    )
    await retrieval_bundle.evidence_documents.add_many([document])
    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        content="fixture chunk content",
        content_checksum=recompute_content_checksum("fixture chunk content"),
    )
    await retrieval_bundle.evidence_chunks.add_many([chunk])

    from tests.unit.schemas.factories import make_retrieval_configuration

    retrieval_config = make_retrieval_configuration()
    await retrieval_bundle.retrieval_configurations.add(retrieval_config)

    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=document.evidence_document_id,
        rank=0,
    )
    run = make_retrieval_run(
        retrieval_configuration_id=retrieval_config.retrieval_configuration_id,
        dataset_snapshot_id=chunk.dataset_snapshot_id,
        scenario_id=chunk.scenario_id,
    )
    bundle = make_evidence_bundle(
        retrieval_run_id=run.retrieval_run_id,
        retrieval_configuration_id=retrieval_config.retrieval_configuration_id,
        dataset_snapshot_id=chunk.dataset_snapshot_id,
        scenario_id=chunk.scenario_id,
        items=[item],
    )
    checksum = recompute_bundle_checksum(run, [item], bundle)
    bundle = bundle.model_copy(update={"checksum": checksum})
    await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, [item], bundle)

    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/evidence-bundles/{bundle.bundle_id}")

    assert response.status_code == 200
    assert response.request.method == "GET"
    body = response.json()
    assert body["bundle_id"] == str(bundle.bundle_id)
    assert body["disclosure"]
    assert "checksum" in body


async def test_get_evidence_bundle_missing_returns_404_with_no_internal_detail() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/evidence-bundles/{uuid4()}")

    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "record_not_found"
    raw = response.text
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in raw


async def test_evidence_bundle_tampered_checksum_returns_checksum_integrity_error() -> None:
    """Task 11B: ``ChecksumIntegrityError`` -> ``checksum_integrity_error``
    (500) is raised on *load*, not only on write
    (``InMemoryEvidenceBundleRepository._verify_and_copy``,
    ``PostgresEvidenceBundleRepository`` mirrors it) -- confirmed, at Task
    11A closeout, to have zero HTTP-boundary coverage anywhere. Seeds a
    genuinely valid bundle exactly like
    ``test_get_evidence_bundle_returns_bundle_with_disclosure``, then
    corrupts only the *stored* checksum (never the run/results the GET
    route recomputes against) to simulate persisted-data corruption
    discovered on read."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    manifest = make_evidence_corpus_manifest()
    await retrieval_bundle.evidence_corpus_manifests.add(manifest)
    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        content="fixture content",
        content_checksum=recompute_content_checksum("fixture content"),
    )
    await retrieval_bundle.evidence_documents.add_many([document])
    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        content="fixture chunk content",
        content_checksum=recompute_content_checksum("fixture chunk content"),
    )
    await retrieval_bundle.evidence_chunks.add_many([chunk])

    retrieval_config = make_retrieval_configuration()
    await retrieval_bundle.retrieval_configurations.add(retrieval_config)

    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=document.evidence_document_id,
        rank=0,
    )
    run = make_retrieval_run(
        retrieval_configuration_id=retrieval_config.retrieval_configuration_id,
        dataset_snapshot_id=chunk.dataset_snapshot_id,
        scenario_id=chunk.scenario_id,
    )
    bundle = make_evidence_bundle(
        retrieval_run_id=run.retrieval_run_id,
        retrieval_configuration_id=retrieval_config.retrieval_configuration_id,
        dataset_snapshot_id=chunk.dataset_snapshot_id,
        scenario_id=chunk.scenario_id,
        items=[item],
    )
    checksum = recompute_bundle_checksum(run, [item], bundle)
    bundle = bundle.model_copy(update={"checksum": checksum})
    await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, [item], bundle)

    # Corrupt only the persisted bundle's own checksum field -- simulates
    # storage-level corruption/tampering discovered on read, never a write-
    # time defect (the write above succeeded with a genuinely valid
    # checksum).
    retrieval_bundle.evidence_bundles._bundles[bundle.bundle_id] = bundle.model_copy(  # type: ignore[attr-defined]
        update={"checksum": "0" * 64}
    )

    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/evidence-bundles/{bundle.bundle_id}")

    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "checksum_integrity_error"
    raw = response.text
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in raw


# --- explanation packets --------------------------------------------------------


async def test_get_explanation_packet_returns_packet_with_disclosure() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    assessment = build_adversarial_affiliation_assessment()
    explanation = compute_rule_explanation(assessment)
    explanation_id = uuid4()
    provenance = Provenance(
        source_system="test-fixture",
        source_id=str(explanation_id),
        retrieved_or_ingested_at=START_TIME,
    )
    packet, rule_components = assemble_rules_packet(
        explanation,
        explanation_id=explanation_id,
        retrieval_run_id=None,
        evidence_bundle_id=None,
        provenance=provenance,
        created_at=START_TIME,
    )
    checksum = recompute_explanation_checksum(packet, [], rule_components)
    packet = packet.model_copy(update={"checksum": checksum})
    await retrieval_bundle.explanations.add(packet, [], rule_components)

    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/explanations/{explanation_id}")

    assert response.status_code == 200
    assert response.request.method == "GET"
    body = response.json()
    assert body["explanation_id"] == str(explanation_id)
    assert body["disclosure"]
    assert body["feature_contributions"] == []
    assert len(body["rule_components"]) == len(rule_components)


async def test_get_explanation_packet_missing_returns_404() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/explanations/{uuid4()}")
    assert response.status_code == 404


# --- human review packets --------------------------------------------------------


async def test_get_review_packet_returns_packet_with_disclosure() -> None:
    """Builds a real ``HumanReviewPacket`` via the real, unmodified
    ``ExplainDeterministicAssessment``/``CreateEvidenceBundleForScenario``/
    ``BuildHumanReviewPacket`` services (mirrors
    ``test_phase_5a_end_to_end_workflow.py``'s own composition), rather than
    hand-assembling a cross-referenced aggregate field by field."""
    from app.clock import FixedClock as _FixedClock
    from app.retrieval.lexical import LexicalRetriever
    from app.services.commands import (
        BuildHumanReviewPacketCommand,
        CreateEvidenceBundleForScenarioCommand,
        ExplainDeterministicAssessmentCommand,
    )
    from app.services.explanation import ExplainDeterministicAssessment
    from app.services.retrieval import CreateEvidenceBundleForScenario
    from app.services.review_packet import BuildHumanReviewPacket
    from synthetic_data.generators.scenario_generator import generate_dataset
    from tests.unit.evaluation.factories import make_manifest
    from tests.unit.schemas.factories import make_retrieval_configuration

    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    evaluation_bundle = build_in_memory_evaluation_repository_bundle()
    clock = _FixedClock(start=START_TIME)

    manifest = make_manifest(seed=17, scenario_count=1)
    await evaluation_bundle.dataset_manifests.add(manifest)
    scenario = generate_dataset(17, 1)[0]

    corpus_manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=manifest.dataset_id, scenario_ids=[scenario.scenario_id]
    )
    await retrieval_bundle.evidence_corpus_manifests.add(corpus_manifest)
    content = f"{scenario.assessment.risk_tier.value} activity detected in the sector."
    document = make_evidence_document(
        evidence_corpus_id=corpus_manifest.manifest_id,
        dataset_snapshot_id=manifest.dataset_id,
        scenario_id=scenario.scenario_id,
        content=content,
        content_checksum=recompute_content_checksum(content),
    )
    await retrieval_bundle.evidence_documents.add_many([document])
    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=corpus_manifest.manifest_id,
        dataset_snapshot_id=manifest.dataset_id,
        scenario_id=scenario.scenario_id,
        content=content,
        content_checksum=recompute_content_checksum(content),
    )
    await retrieval_bundle.evidence_chunks.add_many([chunk])
    retrieval_config = make_retrieval_configuration(top_k=5)
    await retrieval_bundle.retrieval_configurations.add(retrieval_config)

    retriever = LexicalRetriever(
        retrieval_bundle.evidence_chunks, retrieval_bundle.evidence_documents
    )
    create_bundle = CreateEvidenceBundleForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        retriever,
        retrieval_bundle.retrieval_runs,
        main_bundle.audit,
        clock,
    )
    evidence_bundle = await create_bundle.execute(
        CreateEvidenceBundleForScenarioCommand(
            retrieval_configuration_id=retrieval_config.retrieval_configuration_id,
            dataset_snapshot_id=manifest.dataset_id,
            scenario_id=scenario.scenario_id,
        )
    )

    assessment = build_adversarial_affiliation_assessment()
    await main_bundle.assessments.add(assessment)
    explain = ExplainDeterministicAssessment(
        main_bundle.assessments, retrieval_bundle.explanations, main_bundle.audit, clock
    )
    explanation = await explain.execute(
        ExplainDeterministicAssessmentCommand(
            assessment_id=assessment.assessment_id,
            retrieval_run_id=evidence_bundle.retrieval_run_id,
            evidence_bundle_id=evidence_bundle.bundle_id,
        )
    )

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
    packet = await build_packet.execute(
        BuildHumanReviewPacketCommand(
            explanation_id=explanation.explanation_id,
            evidence_bundle_id=evidence_bundle.bundle_id,
        )
    )

    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/review-packets/{packet.packet_id}")

    assert response.status_code == 200
    assert response.request.method == "GET"
    body = response.json()
    assert body["packet_id"] == str(packet.packet_id)
    assert body["disclosure"]
    assert len(body["claims"]) >= 1


async def test_get_review_packet_missing_returns_404() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/review-packets/{uuid4()}")
    assert response.status_code == 404


# --- Task 8E: current_human_review nesting (ADR-0016) ----------------------
#
# _build_app(retrieval_repositories) builds a fresh, disconnected main
# repository bundle internally (never returned to the caller). Any test
# below that needs a review completed AFTER packet construction to be
# visible to the running app's own GetHumanReviewPacket.get_current_review
# (which reads via app.state.repositories.reviews) must build the app
# first, then use app.state.repositories/app.state.evaluation_repositories/
# app.state.clock -- not a second, freshly-constructed
# build_in_memory_repository_bundle() -- for every subsequent step. See
# the required fixture-wiring correction documented for this task.


async def _build_review_packet_via_real_services(
    app: FastAPI, retrieval_bundle: InMemoryRetrievalRepositoryBundle, *, seed: int
) -> tuple[UUID, UUID]:
    """Builds a real ``HumanReviewPacket`` through the real, unmodified
    ``ExplainDeterministicAssessment``/``CreateEvidenceBundleForScenario``/
    ``BuildHumanReviewPacket`` services -- mirrors
    ``test_get_review_packet_returns_packet_with_disclosure``'s own
    construction sequence exactly, except using ``app.state.repositories``/
    ``app.state.evaluation_repositories``/``app.state.clock`` (the SAME
    objects the running ``app`` itself reads through) in place of a second,
    disconnected bundle -- so a review completed afterward against those
    same objects is visible through the running app. Returns
    ``(packet_id, assessment_id)``.
    """
    from app.retrieval.lexical import LexicalRetriever
    from app.services.commands import (
        BuildHumanReviewPacketCommand,
        CreateEvidenceBundleForScenarioCommand,
        ExplainDeterministicAssessmentCommand,
    )
    from app.services.explanation import ExplainDeterministicAssessment
    from app.services.retrieval import CreateEvidenceBundleForScenario
    from app.services.review_packet import BuildHumanReviewPacket
    from synthetic_data.generators.scenario_generator import generate_dataset
    from tests.unit.evaluation.factories import make_manifest

    main_bundle = app.state.repositories
    evaluation_bundle = app.state.evaluation_repositories
    clock = app.state.clock

    manifest = make_manifest(seed=seed, scenario_count=1)
    await evaluation_bundle.dataset_manifests.add(manifest)
    scenario = generate_dataset(seed, 1)[0]

    corpus_manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=manifest.dataset_id, scenario_ids=[scenario.scenario_id]
    )
    await retrieval_bundle.evidence_corpus_manifests.add(corpus_manifest)
    content = f"{scenario.assessment.risk_tier.value} activity detected in the sector."
    document = make_evidence_document(
        evidence_corpus_id=corpus_manifest.manifest_id,
        dataset_snapshot_id=manifest.dataset_id,
        scenario_id=scenario.scenario_id,
        content=content,
        content_checksum=recompute_content_checksum(content),
    )
    await retrieval_bundle.evidence_documents.add_many([document])
    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=corpus_manifest.manifest_id,
        dataset_snapshot_id=manifest.dataset_id,
        scenario_id=scenario.scenario_id,
        content=content,
        content_checksum=recompute_content_checksum(content),
    )
    await retrieval_bundle.evidence_chunks.add_many([chunk])
    retrieval_config = make_retrieval_configuration(top_k=5)
    await retrieval_bundle.retrieval_configurations.add(retrieval_config)

    retriever = LexicalRetriever(
        retrieval_bundle.evidence_chunks, retrieval_bundle.evidence_documents
    )
    create_bundle = CreateEvidenceBundleForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        retriever,
        retrieval_bundle.retrieval_runs,
        main_bundle.audit,
        clock,
    )
    evidence_bundle = await create_bundle.execute(
        CreateEvidenceBundleForScenarioCommand(
            retrieval_configuration_id=retrieval_config.retrieval_configuration_id,
            dataset_snapshot_id=manifest.dataset_id,
            scenario_id=scenario.scenario_id,
        )
    )

    assessment = build_adversarial_affiliation_assessment()
    await main_bundle.assessments.add(assessment)
    explain = ExplainDeterministicAssessment(
        main_bundle.assessments, retrieval_bundle.explanations, main_bundle.audit, clock
    )
    explanation = await explain.execute(
        ExplainDeterministicAssessmentCommand(
            assessment_id=assessment.assessment_id,
            retrieval_run_id=evidence_bundle.retrieval_run_id,
            evidence_bundle_id=evidence_bundle.bundle_id,
        )
    )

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
    packet = await build_packet.execute(
        BuildHumanReviewPacketCommand(
            explanation_id=explanation.explanation_id,
            evidence_bundle_id=evidence_bundle.bundle_id,
        )
    )
    return packet.packet_id, assessment.assessment_id


async def _seed_minimal_review_packet(
    retrieval_bundle: InMemoryRetrievalRepositoryBundle,
    *,
    assessment_id: UUID | None,
    **packet_overrides: object,
) -> HumanReviewPacket:
    """Builds and persists a minimal, real ``HumanReviewPacket`` -- with a
    real, registered linked ``ExplanationPacket`` and ``EvidenceBundle`` (so
    ``HumanReviewPacketRepository.add``'s own ownership validation passes) --
    directly against ``retrieval_bundle``, without the full assessment/
    review-linkage chain ``_build_review_packet_via_real_services`` builds.
    Used for the ``assessment_id=None`` case (no Assessment/review linkage
    needed at all) and, via ``**packet_overrides`` (Task 10D.1, e.g.
    ``created_at=...``), for seeding a second, independent packet against
    the SAME ``assessment_id`` to exercise
    ``HumanReviewPacketRepository.get_for_assessment``'s latest-``created_at``
    selection through the HTTP layer.
    """
    assessment = build_adversarial_affiliation_assessment()
    rule_explanation = compute_rule_explanation(assessment)
    explanation_id = uuid4()
    explanation_provenance = Provenance(
        source_system="test-fixture",
        source_id=str(explanation_id),
        retrieved_or_ingested_at=START_TIME,
    )
    explanation_packet, rule_components = assemble_rules_packet(
        rule_explanation,
        explanation_id=explanation_id,
        retrieval_run_id=None,
        evidence_bundle_id=None,
        provenance=explanation_provenance,
        created_at=START_TIME,
    )
    explanation_checksum = recompute_explanation_checksum(explanation_packet, [], rule_components)
    explanation_packet = explanation_packet.model_copy(update={"checksum": explanation_checksum})
    await retrieval_bundle.explanations.add(explanation_packet, [], rule_components)

    retrieval_config = make_retrieval_configuration()
    run = make_retrieval_run(retrieval_configuration_id=retrieval_config.retrieval_configuration_id)
    bundle = make_evidence_bundle(
        retrieval_run_id=run.retrieval_run_id,
        retrieval_configuration_id=run.retrieval_configuration_id,
        dataset_snapshot_id=run.dataset_snapshot_id,
        scenario_id=run.scenario_id,
        items=[],
    )
    bundle_checksum = recompute_bundle_checksum(run, [], bundle)
    bundle = bundle.model_copy(update={"checksum": bundle_checksum})
    await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, [], bundle)

    packet = make_human_review_packet(
        assessment_id=assessment_id,
        explanation_id=explanation_packet.explanation_id,
        evidence_bundle_id=bundle.bundle_id,
        **packet_overrides,
    )
    packet_checksum = recompute_human_review_packet_checksum(packet, [], [], [])
    packet = packet.model_copy(update={"checksum": packet_checksum})
    await retrieval_bundle.human_review_packets.add(packet, [], [], [])
    return packet


async def test_get_review_packet_current_human_review_is_null_before_any_review() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    app = _build_app(retrieval_bundle)

    packet_id, _assessment_id = await _build_review_packet_via_real_services(
        app, retrieval_bundle, seed=101
    )

    async with await _client(app) as client:
        response = await client.get(f"/api/v1/review-packets/{packet_id}")

    assert response.status_code == 200
    assert response.json()["current_human_review"] is None


async def test_current_human_review_reflects_review_completed_after_packet_build() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    app = _build_app(retrieval_bundle)
    main_bundle = app.state.repositories
    clock = app.state.clock

    packet_id, assessment_id = await _build_review_packet_via_real_services(
        app, retrieval_bundle, seed=102
    )

    complete_review = CompleteAssessmentReview(
        main_bundle.assessments, main_bundle.reviews, main_bundle.audit, clock
    )
    clock.advance(timedelta(minutes=1))
    result = await complete_review.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=assessment_id,
            reviewer_id="analyst-1",
            decision=ReviewStatus.APPROVED,
            rationale="Consistent with the available evidence.",
        )
    )

    async with await _client(app) as client:
        response = await client.get(f"/api/v1/review-packets/{packet_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["current_human_review"] is not None
    assert body["current_human_review"]["review_id"] == str(result.review.review_id)
    assert body["current_human_review"]["decision"] == "approved"
    # The packet's own flat, build-time-snapshot fields are never updated by
    # a review completed afterward -- the actual, non-vacuous staleness-gap
    # proof (not merely a docstring claim).
    assert body["decision"] is None
    assert body["reviewer_id"] is None
    assert body["rationale"] is None
    assert body["decided_at"] is None


async def test_get_review_packet_current_human_review_reflects_latest_after_escalation() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    app = _build_app(retrieval_bundle)
    main_bundle = app.state.repositories
    clock = app.state.clock

    packet_id, assessment_id = await _build_review_packet_via_real_services(
        app, retrieval_bundle, seed=103
    )

    complete_review = CompleteAssessmentReview(
        main_bundle.assessments, main_bundle.reviews, main_bundle.audit, clock
    )
    clock.advance(timedelta(minutes=1))
    escalate_result = await complete_review.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=assessment_id,
            reviewer_id="analyst-1",
            decision=ReviewStatus.ESCALATED,
            rationale="Needs senior review.",
            escalation_reason="Ambiguous adversarial affiliation.",
        )
    )
    clock.advance(timedelta(minutes=1))
    approve_result = await complete_review.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=assessment_id,
            reviewer_id="analyst-2",
            decision=ReviewStatus.APPROVED,
            rationale="Escalation resolved; approving.",
        )
    )

    async with await _client(app) as client:
        response = await client.get(f"/api/v1/review-packets/{packet_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["current_human_review"]["review_id"] == str(approve_result.review.review_id)
    assert body["current_human_review"]["decision"] == "approved"
    assert body["current_human_review"]["review_id"] != str(escalate_result.review.review_id)


async def test_current_human_review_null_when_packet_has_no_assessment() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    packet = await _seed_minimal_review_packet(retrieval_bundle, assessment_id=None)

    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/review-packets/{packet.packet_id}")

    assert response.status_code == 200
    assert response.json()["current_human_review"] is None
    assert response.json()["assessment_id"] is None


# --- Task 10D.1: assessment -> review-packet discovery bridge --------------
#
# GET /assessments/{assessment_id}/review-packet exposes the already-
# existing HumanReviewPacketRepository.get_for_assessment capability
# (ADR-0018 D17's stop-and-propose contingency). It returns the identical
# HumanReviewPacketResponse shape GET /review-packets/{packet_id} already
# returns -- no new DTO -- so these tests focus on the new route's own
# behavior (assessment-keyed lookup, 404/422 semantics, latest-packet
# selection reaching the HTTP layer, and working with zero HumanReview
# ever recorded) rather than re-proving HumanReviewPacketResponse's field
# shape, which the tests above already do, or the exhaustive tie-break
# logic itself, which backend/tests/contract/test_claims_repositories.py
# already proves at the repository layer.


async def test_get_review_packet_for_assessment_matches_get_review_packet_by_id() -> None:
    """Proves discovery works via assessment_id, returns the same DTO the
    existing packet_id-keyed route returns, and requires no HumanReview at
    all -- _build_review_packet_via_real_services never submits one, so
    this is also the direct proof that reviewed_packet_id plays no part in
    this discovery path."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    app = _build_app(retrieval_bundle)
    packet_id, assessment_id = await _build_review_packet_via_real_services(
        app, retrieval_bundle, seed=201
    )

    async with await _client(app) as client:
        by_assessment = await client.get(f"/api/v1/assessments/{assessment_id}/review-packet")
        by_packet_id = await client.get(f"/api/v1/review-packets/{packet_id}")

    assert by_assessment.status_code == 200
    assert by_assessment.request.method == "GET"
    assert by_assessment.json() == by_packet_id.json()
    assert by_assessment.json()["packet_id"] == str(packet_id)
    assert by_assessment.json()["current_human_review"] is None


async def test_get_review_packet_for_assessment_missing_returns_404() -> None:
    """A random, genuinely unmatched assessment_id and an assessment that
    exists but has no packet built yet produce the identical 404 --
    get_for_assessment queries only the packets table by foreign key and
    never separately checks assessment existence, so this endpoint cannot
    (and does not need to) distinguish the two cases."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/assessments/{uuid4()}/review-packet")
    assert response.status_code == 404


async def test_get_review_packet_for_assessment_malformed_uuid_returns_422() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get("/api/v1/assessments/not-a-uuid/review-packet")
    assert response.status_code == 422
    body = response.json()
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in response.text
    assert body["code"] == "validation_error"


async def test_get_review_packet_for_assessment_returns_latest_packet_when_multiple_exist() -> None:
    """Two independent packets seeded against the SAME assessment_id at
    different created_at timestamps -- the route must return the later
    one. This is a thin proof that the new service method/route correctly
    delegates to get_for_assessment's already-exhaustively-tested
    latest-wins selection, not a re-derivation of that selection logic."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    assessment_id = uuid4()
    older_packet = await _seed_minimal_review_packet(
        retrieval_bundle, assessment_id=assessment_id, created_at=START_TIME
    )
    newer_packet = await _seed_minimal_review_packet(
        retrieval_bundle,
        assessment_id=assessment_id,
        created_at=START_TIME + timedelta(minutes=5),
    )

    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/assessments/{assessment_id}/review-packet")

    assert response.status_code == 200
    assert response.json()["packet_id"] == str(newer_packet.packet_id)
    assert response.json()["packet_id"] != str(older_packet.packet_id)


async def test_get_review_packet_for_assessment_is_idempotent() -> None:
    """Repeated GETs return byte-identical bodies -- a bounded sanity check
    that this strictly-read endpoint (no repository write method is ever
    invoked by execute_for_assessment/_compose) causes no side effect."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    app = _build_app(retrieval_bundle)
    _packet_id, assessment_id = await _build_review_packet_via_real_services(
        app, retrieval_bundle, seed=202
    )

    async with await _client(app) as client:
        first = await client.get(f"/api/v1/assessments/{assessment_id}/review-packet")
        second = await client.get(f"/api/v1/assessments/{assessment_id}/review-packet")

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()


# --- retrieval-evaluation results ------------------------------------------------


async def test_list_retrieval_evaluation_results_ordered_by_scenario_and_metric() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    run_id = uuid4()
    scenario_a = uuid4()
    scenario_b = uuid4()
    higher = max(scenario_a, scenario_b)
    lower = min(scenario_a, scenario_b)
    # Seed in scrambled order relative to the expected (scenario_id,
    # metric_name) key (plan section N/S).
    results = [
        make_retrieval_evaluation_result(run_id=run_id, scenario_id=higher, metric_name="mrr"),
        make_retrieval_evaluation_result(
            run_id=run_id, scenario_id=lower, metric_name="recall_at_5"
        ),
        make_retrieval_evaluation_result(run_id=run_id, scenario_id=lower, metric_name="mrr"),
    ]
    await retrieval_bundle.retrieval_evaluation_results.add_many(results)

    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/retrieval-evaluation/runs/{run_id}/results")

    assert response.status_code == 200
    assert response.request.method == "GET"
    body = response.json()
    expected_order = sorted(results, key=lambda r: (str(r.scenario_id), r.metric_name))
    assert [row["result_id"] for row in body] == [str(r.result_id) for r in expected_order]
    for row in body:
        assert row["disclosure"]


async def test_list_retrieval_evaluation_results_unknown_run_returns_empty_list() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    app = _build_app(retrieval_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/retrieval-evaluation/runs/{uuid4()}/results")
    assert response.status_code == 200
    assert response.json() == []


# --- no free-text query parameter anywhere -------------------------------------


async def test_no_new_phase_5a_route_accepts_a_free_text_query_parameter() -> None:
    """Security-tier check: none of the five new routes accepts an
    unbounded/free-text query-string parameter (plan section S)."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    app = _build_app(retrieval_bundle)
    openapi = app.openapi()
    # Exact new Task 5A-5 route paths -- deliberately not a bare
    # "/api/v1/evidence" prefix, which would also match the pre-existing,
    # unrelated Phase 2 evidence-ingestion POST route.
    new_route_paths = {
        "/api/v1/evidence/corpora/{evidence_corpus_id}/documents",
        "/api/v1/evidence-bundles/{bundle_id}",
        "/api/v1/explanations/{explanation_id}",
        "/api/v1/review-packets/{packet_id}",
        "/api/v1/retrieval-evaluation/runs/{run_id}/results",
    }
    for path, methods in openapi["paths"].items():
        if path not in new_route_paths:
            continue
        for method, operation in methods.items():
            assert method == "get"
            for parameter in operation.get("parameters", []):
                assert parameter["in"] == "path", (
                    f"{path} exposes a non-path (e.g. query-string) parameter: {parameter}"
                )
