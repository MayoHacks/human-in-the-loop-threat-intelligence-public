"""End-to-end synthetic-workflow integration test for the whole of Phase 5A
(ADR-0013, Task 5A-5, plan section S's "End-to-end synthetic workflow" row).

Exercises the full chain in one scenario/dataset-snapshot fixture, every
step against the real service/repository (nothing mocked): (1) a registered
synthetic dataset snapshot and scenario; (2) ``RegisterEvidenceCorpus``
generates and persists ``EvidenceDocument``/``EvidenceChunk`` rows (Task
5A-2A); (3) ``CreateEvidenceBundleForScenario`` executes retrieval and
persists a ``RetrievalRun``/``EvidenceBundle`` (Task 5A-2B/5A-3); (4)
``ExplainDeterministicAssessment`` persists an ``ExplanationPacket`` (Task
5A-4A); (5) ``BuildHumanReviewPacket`` composes and persists a
``HumanReviewPacket`` citing that bundle and packet (Task 5A-4B); (6)
``RunRetrievalBenchmark`` scores the same scenario against hand-seeded
``RetrievalGroundTruthLabel`` rows and persists a
``retrieval_evaluation_results`` batch (Task 5A-5); (7) each of the CLI
read-only scripts' underlying services (``ListEvidenceDocuments``,
``GetEvidenceBundle``, ``GetExplanationPacket``, ``GetHumanReviewPacket``,
``GetRetrievalEvaluationResult`` -- every Task 5A-5 CLI read-only script is a
"thin, mechanical layer" (plan section X) wrapping exactly one of these
services with zero additional logic, so exercising the service directly
against the same repository bundle a real CLI invocation would use is
equivalent for this test's purpose; the CLI scripts' own argv-parsing/exit-
code behaviour is separately, dedicatedly verified by
``tests/scripts/test_cli_commands.py``) and (8) each of the read-only HTTP
routes successfully retrieve the same records; (9) every checksum
(``EvidenceDocument``/``EvidenceChunk``, ``EvidenceBundle``,
``ExplanationPacket``, ``HumanReviewPacket``) is independently re-verified on
load (the same ``get``/``get_for_run``-style load path every contract test
already exercises -- a raised ``ChecksumIntegrityError`` would fail this
test); (10) the test asserts the packet's ``human_decision`` is null
throughout (no auto-transition, human authority preserved) and, in a second,
independently-persisted ``LOGISTIC_REGRESSION`` explanation carrying an
injected abstaining prediction, that abstention is explained (``should_abstain``
/``abstention_reason_codes`` preserved verbatim onto the resulting
``HumanReviewPacket``) rather than silently overridden.
"""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi.testclient import TestClient

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_retrieval import build_in_memory_retrieval_repository_bundle
from app.adapters.memory_training import build_in_memory_training_repository_bundle
from app.adapters.postgres.retrieval_mappers import (
    recompute_content_checksum,
    recompute_explanation_checksum,
)
from app.api.app import create_app
from app.clock import FixedClock
from app.explanation.packet import assemble_logistic_packet
from app.retrieval.lexical import LexicalRetriever
from app.schemas.analyst import AnalystCompositionAvailability
from app.schemas.enums import RetrievalRelevanceLabel
from app.schemas.explanation import LogisticExplanation, LogisticFeatureContributionValue
from app.schemas.provenance import Provenance
from app.schemas.retrieval_evaluation import RetrievalGroundTruthLabel
from app.services.commands import (
    BuildHumanReviewPacketCommand,
    CreateEvidenceBundleForScenarioCommand,
    ExplainDeterministicAssessmentCommand,
    RegisterEvidenceCorpusCommand,
    RunRetrievalBenchmarkCommand,
)
from app.services.evidence_corpus import ListEvidenceDocuments, RegisterEvidenceCorpus
from app.services.explanation import ExplainDeterministicAssessment, GetExplanationPacket
from app.services.retrieval import (
    CreateEvidenceBundleForScenario,
    GetEvidenceBundle,
    RetrieveEvidenceForScenario,
)
from app.services.retrieval_evaluation import GetRetrievalEvaluationResult, RunRetrievalBenchmark
from app.services.review_packet import BuildHumanReviewPacket, GetHumanReviewPacket
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.fixtures.explanation.rules_explanation_fixtures import (
    build_adversarial_affiliation_assessment,
)
from tests.unit.evaluation.factories import make_manifest
from tests.unit.schemas.factories import (
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_retrieval_configuration,
)

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)
_SEED = 29
_SCENARIO_COUNT = 3


async def test_phase_5a_end_to_end_synthetic_workflow() -> None:
    main_bundle = build_in_memory_repository_bundle()
    evaluation_bundle = build_in_memory_evaluation_repository_bundle()
    training_bundle = build_in_memory_training_repository_bundle()
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    clock = FixedClock(start=START_TIME)

    # --- (1) registered synthetic dataset snapshot and scenario -----------
    manifest = make_manifest(seed=_SEED, scenario_count=_SCENARIO_COUNT)
    await evaluation_bundle.dataset_manifests.add(manifest)
    scenarios = generate_dataset(_SEED, _SCENARIO_COUNT)
    scenario = scenarios[0]
    dataset_snapshot_id = manifest.dataset_id
    scenario_id = scenario.scenario_id

    # --- (2) RegisterEvidenceCorpus persists EvidenceDocument/EvidenceChunk
    corpus_manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=dataset_snapshot_id, scenario_ids=[scenario_id]
    )
    content = f"{scenario.assessment.risk_tier.value} activity detected in the sector."
    document = make_evidence_document(
        evidence_corpus_id=corpus_manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=content,
        content_checksum=recompute_content_checksum(content),
    )
    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=corpus_manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=content,
        content_checksum=recompute_content_checksum(content),
    )
    register_corpus = RegisterEvidenceCorpus(
        retrieval_bundle.evidence_corpus_manifests,
        retrieval_bundle.evidence_documents,
        retrieval_bundle.evidence_chunks,
        main_bundle.audit,
        clock,
    )
    registered_manifest = await register_corpus.execute(
        RegisterEvidenceCorpusCommand(
            manifest=corpus_manifest, documents=[document], chunks=[chunk]
        )
    )
    assert registered_manifest.manifest_id == corpus_manifest.manifest_id

    # --- (3) CreateEvidenceBundleForScenario executes retrieval and persists
    config = make_retrieval_configuration(top_k=5)
    await retrieval_bundle.retrieval_configurations.add(config)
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
            retrieval_configuration_id=config.retrieval_configuration_id,
            dataset_snapshot_id=dataset_snapshot_id,
            scenario_id=scenario_id,
        )
    )
    assert len(evidence_bundle.items) >= 1

    # --- (4) ExplainDeterministicAssessment persists an ExplanationPacket --
    assessment = build_adversarial_affiliation_assessment()
    await main_bundle.assessments.add(assessment)
    explain_rules = ExplainDeterministicAssessment(
        main_bundle.assessments, retrieval_bundle.explanations, main_bundle.audit, clock
    )
    explanation_packet = await explain_rules.execute(
        ExplainDeterministicAssessmentCommand(
            assessment_id=assessment.assessment_id,
            retrieval_run_id=evidence_bundle.retrieval_run_id,
            evidence_bundle_id=evidence_bundle.bundle_id,
        )
    )

    # --- (5) BuildHumanReviewPacket composes and persists a HumanReviewPacket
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
    review_packet = await build_packet.execute(
        BuildHumanReviewPacketCommand(
            explanation_id=explanation_packet.explanation_id,
            evidence_bundle_id=evidence_bundle.bundle_id,
        )
    )
    # (10, part 1) human_decision is null throughout -- no auto-transition.
    assert review_packet.decision is None
    assert review_packet.reviewer_id is None
    assert review_packet.rationale is None
    assert review_packet.decided_at is None

    # --- (6) RunRetrievalBenchmark scores against hand-seeded ground truth -
    ground_truth_label = RetrievalGroundTruthLabel(
        label_id=uuid4(),
        scenario_id=scenario_id,
        evidence_chunk_id=chunk.evidence_chunk_id,
        relevance_label=RetrievalRelevanceLabel.RELEVANT,
        rationale="Fixture: this chunk is the one relevant document for this scenario.",
        provenance=Provenance(
            source_system="e2e-test-fixture",
            source_id=str(uuid4()),
            retrieved_or_ingested_at=clock.now(),
        ),
    )
    await retrieval_bundle.retrieval_ground_truth_labels.add(ground_truth_label)

    retrieve_evidence = RetrieveEvidenceForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        retriever,
        clock,
    )
    run_benchmark = RunRetrievalBenchmark(
        retrieve_evidence,
        retrieval_bundle.retrieval_ground_truth_labels,
        retrieval_bundle.retrieval_evaluation_results,
        retrieval_bundle.evidence_chunks,
        main_bundle.audit,
        clock,
    )
    benchmark_results = await run_benchmark.execute(
        RunRetrievalBenchmarkCommand(
            dataset_snapshot_id=dataset_snapshot_id,
            retrieval_configuration_id=config.retrieval_configuration_id,
            scenario_ids=[scenario_id],
        )
    )
    assert benchmark_results, "expected at least one persisted metric row"
    run_id = benchmark_results[0].run_id
    metric_names = {result.metric_name for result in benchmark_results}
    assert "recall_at_5" in metric_names
    assert "mrr" in metric_names
    # The single registered chunk is relevant and was retrieved -- a genuine,
    # computed (not fabricated) recall value.
    recall_result = next(r for r in benchmark_results if r.metric_name == "recall_at_5")
    assert recall_result.metric_value == 1.0
    assert recall_result.undefined_reason is None

    # --- (7) CLI read-only scripts' underlying services retrieve the same
    # records (see module docstring on this equivalence) -----------------
    listed_documents = await ListEvidenceDocuments(retrieval_bundle.evidence_documents).execute(
        corpus_manifest.manifest_id
    )
    assert {d.evidence_document_id for d in listed_documents} == {document.evidence_document_id}

    fetched_bundle = await GetEvidenceBundle(retrieval_bundle.evidence_bundles).execute(
        evidence_bundle.bundle_id
    )
    assert fetched_bundle.bundle_id == evidence_bundle.bundle_id

    fetched_packet, fetched_features, fetched_rules = await GetExplanationPacket(
        retrieval_bundle.explanations
    ).execute(explanation_packet.explanation_id)
    assert fetched_packet.explanation_id == explanation_packet.explanation_id
    assert not fetched_features
    assert fetched_rules

    (
        fetched_review,
        fetched_claims,
        fetched_citations,
        fetched_links,
        fetched_analyst_composition,
        fetched_analyst_availability,
    ) = await GetHumanReviewPacket(retrieval_bundle.human_review_packets).execute(
        review_packet.packet_id
    )
    assert fetched_review.packet_id == review_packet.packet_id
    assert fetched_claims
    assert fetched_analyst_composition is None
    assert fetched_analyst_availability == AnalystCompositionAvailability.NOT_GENERATED

    fetched_results = await GetRetrievalEvaluationResult(
        retrieval_bundle.retrieval_evaluation_results
    ).execute(run_id)
    assert {r.result_id for r in fetched_results} == {r.result_id for r in benchmark_results}

    # --- (8) read-only HTTP routes retrieve the same records --------------
    app = create_app(
        repositories=main_bundle,
        evaluation_repositories=evaluation_bundle,
        training_repositories=training_bundle,
        retrieval_repositories=retrieval_bundle,
    )
    client = TestClient(app)

    documents_response = client.get(
        f"/api/v1/evidence/corpora/{corpus_manifest.manifest_id}/documents"
    )
    assert documents_response.status_code == 200
    assert {row["evidence_document_id"] for row in documents_response.json()} == {
        str(document.evidence_document_id)
    }

    bundle_response = client.get(f"/api/v1/evidence-bundles/{evidence_bundle.bundle_id}")
    assert bundle_response.status_code == 200
    assert bundle_response.json()["bundle_id"] == str(evidence_bundle.bundle_id)

    explanation_response = client.get(
        f"/api/v1/explanations/{explanation_packet.explanation_id}"
    )
    assert explanation_response.status_code == 200
    assert explanation_response.json()["explanation_id"] == str(explanation_packet.explanation_id)

    review_response = client.get(f"/api/v1/review-packets/{review_packet.packet_id}")
    assert review_response.status_code == 200
    assert review_response.json()["packet_id"] == str(review_packet.packet_id)

    evaluation_response = client.get(f"/api/v1/retrieval-evaluation/runs/{run_id}/results")
    assert evaluation_response.status_code == 200
    assert {row["result_id"] for row in evaluation_response.json()} == {
        str(r.result_id) for r in benchmark_results
    }

    # --- (9) every checksum is independently re-verified on load ----------
    # A raised ChecksumIntegrityError anywhere below would fail this test --
    # success itself is the assertion (mirrors every contract test's own
    # load-boundary convention).
    reloaded_document = await retrieval_bundle.evidence_documents.get(
        document.evidence_document_id
    )
    assert reloaded_document.content_checksum == recompute_content_checksum(
        reloaded_document.content
    )
    reloaded_chunk = await retrieval_bundle.evidence_chunks.get(chunk.evidence_chunk_id)
    assert reloaded_chunk.content_checksum == recompute_content_checksum(reloaded_chunk.content)
    reloaded_bundle = await retrieval_bundle.evidence_bundles.get(evidence_bundle.bundle_id)
    assert reloaded_bundle.checksum == evidence_bundle.checksum
    reloaded_packet, _f, reloaded_rule_components = await retrieval_bundle.explanations.get(
        explanation_packet.explanation_id
    )
    assert reloaded_packet.checksum == explanation_packet.checksum
    reloaded_review, *_rest = await retrieval_bundle.human_review_packets.get(
        review_packet.packet_id
    )
    assert reloaded_review.checksum == review_packet.checksum

    # --- (10, part 2) a second, independently-persisted LOGISTIC_REGRESSION
    # explanation carrying an injected abstaining prediction: abstention is
    # explained (preserved verbatim onto the packet), never silently
    # overridden. See module docstring for why this uses a hand-constructed
    # LogisticExplanation fixture rather than a full trained-model pipeline.
    abstaining_explanation = LogisticExplanation(
        model_version="fixture-model-v1",
        feature_set_version="featureset-2026.1",
        feature_contributions=(
            LogisticFeatureContributionValue(
                feature_position=0,
                feature_name="fixture_feature",
                feature_set_version="featureset-2026.1",
                raw_value=0.4,
                preprocessed_value=0.4,
                coefficient=0.1,
                contribution=0.04,
            ),
        ),
        feature_contribution_sentences=("Fixture feature contributed a small positive signal.",),
        calibration_support_note=None,
        intercept=0.0,
        logit=0.0,
        raw_probability=0.5,
        calibrated_probability=0.5,
        threshold=0.5,
        calibration_present=True,
        uncertainty_lower=0.2,
        uncertainty_upper=0.8,
        should_abstain=True,
        abstention_reason_codes=("uncertainty_band_spans_threshold",),
        abstention_rationale="Injected fixture: uncertainty band spans the decision threshold.",
        warnings=(),
    )
    second_explanation_id = uuid4()
    second_provenance = Provenance(
        source_system="e2e-test-fixture",
        source_id=str(second_explanation_id),
        retrieved_or_ingested_at=clock.now(),
    )
    second_packet, second_features = assemble_logistic_packet(
        abstaining_explanation,
        explanation_id=second_explanation_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        model_id=uuid4(),
        training_run_id=uuid4(),
        retrieval_run_id=None,
        # Deliberately None -- sidesteps the evidence_bundle_id ownership
        # cross-check (Decision 4, point 4), which only applies when the
        # linked ExplanationPacket's own evidence_bundle_id is populated;
        # this second packet reuses the first bundle via the
        # BuildHumanReviewPacketCommand field directly instead.
        evidence_bundle_id=None,
        provenance=second_provenance,
        created_at=clock.now(),
    )
    second_checksum = recompute_explanation_checksum(second_packet, second_features, [])
    second_packet = second_packet.model_copy(update={"checksum": second_checksum})
    await retrieval_bundle.explanations.add(second_packet, second_features, [])

    second_review_packet = await build_packet.execute(
        BuildHumanReviewPacketCommand(
            explanation_id=second_explanation_id,
            evidence_bundle_id=evidence_bundle.bundle_id,
        )
    )
    assert second_review_packet.should_abstain is True
    assert second_review_packet.abstention_reason_codes == ("uncertainty_band_spans_threshold",)
    assert second_review_packet.decision is None
