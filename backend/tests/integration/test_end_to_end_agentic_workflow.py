"""End-to-end agentic-workflow integration test (ADR-0015, Phase 7, Task 7E).

Proves the real, already-merged pipeline interoperates end-to-end, in one
scenario/dataset-snapshot fixture, entirely against real service/repository
code (nothing mocked, nothing hand-built via direct Pydantic construction):

1. a synthetic scenario, generated via ``synthetic_data.generators
   .scenario_generator.generate_dataset`` from a registered
   ``DatasetManifest``;
2. ``app.scoring.rules.compute_assessment`` scores the scenario's first
   observed event (Phase 1/2 deterministic-rules scoring);
3. ``synthetic_data.generators.evidence_corpus_generator
   .generate_evidence_corpus`` generates a fictional evidence corpus for
   that same scenario;
4. ``RegisterEvidenceCorpus`` persists it;
5. ``CreateEvidenceBundleForScenario`` (using the real ``LexicalRetriever``)
   executes retrieval and persists an ``EvidenceBundle``;
6. ``ExplainDeterministicAssessment`` persists an ``ExplanationPacket``;
7. ``BuildHumanReviewPacket`` composes claims/citations/links and persists a
   ``HumanReviewPacket``;
8. ``GenerateAnalystNarrative`` (via ``AnalystAgent``, using the
   credential-free, deterministic ``DeterministicTemplateAnalystProvider``)
   generates an ``AnalystOutput`` and, transitively, runs the real
   ``GroundingVerifier``;
9. ``GetHumanReviewPacket`` performs the fail-closed composition-eligibility
   read, proving the freshly generated narrative is available for default
   composition.

Deliberately excludes the Phase 5A retrieval-ground-truth-benchmark step
(``RetrievalGroundTruthLabel``/``RunRetrievalBenchmark``) and Task 7D's
analyst-benchmark runner/metrics -- neither is in this test's scope (see
this task's own delegating instructions). No network call, no credential,
no PostgreSQL: every repository here is an in-memory adapter, and the one
analyst provider used is the permanent, credential-free deterministic
template (never ``ANALYST_PROVIDER``-configured/Anthropic-backed).
"""

from datetime import UTC, datetime
from uuid import UUID

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_analyst import build_in_memory_analyst_repository_bundle
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_retrieval import build_in_memory_retrieval_repository_bundle
from app.analyst.providers.deterministic_template import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    DeterministicTemplateAnalystProvider,
)
from app.clock import FixedClock
from app.retrieval.lexical import LexicalRetriever
from app.schemas.analyst import (
    AnalystCompositionAvailability,
    AnalystSegmentKind,
    VerificationCheckId,
    VerificationStatus,
)
from app.schemas.enums import ExplanationKind
from app.scoring.rules import compute_assessment
from app.scoring.ruleset import DEFAULT_RULESET
from app.services.analyst import (
    DEFAULT_ANALYST_PROMPT_ID,
    DEFAULT_ANALYST_PROMPT_VERSION,
    GenerateAnalystNarrative,
    default_analyst_context_budget,
    in_memory_analyst_repository_session_factory,
)
from app.services.analyst_commands import GenerateAnalystNarrativeCommand
from app.services.commands import (
    BuildHumanReviewPacketCommand,
    CreateEvidenceBundleForScenarioCommand,
    ExplainDeterministicAssessmentCommand,
    RegisterEvidenceCorpusCommand,
)
from app.services.evidence_corpus import RegisterEvidenceCorpus
from app.services.explanation import ExplainDeterministicAssessment
from app.services.retrieval import CreateEvidenceBundleForScenario
from app.services.review_packet import BuildHumanReviewPacket, GetHumanReviewPacket
from synthetic_data.generators.evidence_corpus_generator import (
    EvidenceCorpusGeneratorConfig,
    generate_evidence_corpus,
)
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.unit.evaluation.factories import make_manifest
from tests.unit.schemas.factories import make_chunking_config, make_retrieval_configuration

_FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)
_SEED = 61_000
_SCENARIO_COUNT = 3

_EXPECTED_VERIFICATION_CHECK_COUNT = 19


class _SequentialIdFactory:
    """Deterministic, reproducible ``id_factory`` -- returns ``UUID(int=n)``
    for an internally incrementing ``n``. Mirrors
    ``tests.unit.analyst.test_agent._SequentialIdFactory`` (inlined here
    rather than imported, to keep this file's own import surface minimal and
    self-contained; the shape/behaviour is not load-bearing)."""

    def __init__(self, start: int = 1) -> None:
        self._next = start

    def __call__(self) -> UUID:
        value = self._next
        self._next += 1
        return UUID(int=value)


async def test_end_to_end_agentic_workflow() -> None:
    main_bundle = build_in_memory_repository_bundle()
    evaluation_bundle = build_in_memory_evaluation_repository_bundle()
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    clock = FixedClock(start=_FIXED_TIME)

    # --- (1) registered synthetic dataset snapshot and scenario -----------
    manifest = make_manifest(seed=_SEED, scenario_count=_SCENARIO_COUNT)
    await evaluation_bundle.dataset_manifests.add(manifest)
    scenarios = generate_dataset(_SEED, _SCENARIO_COUNT)
    scenario = scenarios[0]
    dataset_snapshot_id = manifest.dataset_id
    scenario_id = scenario.scenario_id

    # --- (2) compute_assessment: real deterministic-rules scoring ---------
    assessment = compute_assessment(
        scenario.observed_events[0],
        scenario.evidence_items,
        scenario.entities,
        DEFAULT_RULESET,
        generated_at=_FIXED_TIME,
    )
    await main_bundle.assessments.add(assessment)
    assert assessment.risk_tier is not None
    assert 0.0 <= assessment.risk_score <= 1.0

    # --- (3) generate_evidence_corpus: real fictional evidence generation -
    # Only .manifest/.documents/.chunks are consumed below --
    # .ground_truth_labels (evaluation-only content) is never referenced
    # anywhere in this file (hard gate).
    corpus_config = EvidenceCorpusGeneratorConfig(
        documents_per_scenario_range=(2, 2),
        config_version="e2e-agentic-workflow-test-v1",
        chunking=make_chunking_config(),
    )
    corpus_result = generate_evidence_corpus(
        [scenario], dataset_snapshot_id, corpus_config, seed=_SEED
    )

    # --- (4) RegisterEvidenceCorpus persists EvidenceDocument/EvidenceChunk
    register_corpus = RegisterEvidenceCorpus(
        retrieval_bundle.evidence_corpus_manifests,
        retrieval_bundle.evidence_documents,
        retrieval_bundle.evidence_chunks,
        main_bundle.audit,
        clock,
    )
    registered_manifest = await register_corpus.execute(
        RegisterEvidenceCorpusCommand(
            manifest=corpus_result.manifest,
            documents=corpus_result.documents,
            chunks=corpus_result.chunks,
        )
    )
    assert registered_manifest.manifest_id == corpus_result.manifest.manifest_id

    # --- (5) CreateEvidenceBundleForScenario: real LexicalRetriever --------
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
            dataset_snapshot_id=dataset_snapshot_id,
            scenario_id=scenario_id,
        )
    )
    assert len(evidence_bundle.items) >= 1
    assert evidence_bundle.dataset_snapshot_id == dataset_snapshot_id
    assert evidence_bundle.scenario_id == scenario_id
    registered_chunk_ids = {chunk.evidence_chunk_id for chunk in corpus_result.chunks}
    assert all(item.evidence_chunk_id in registered_chunk_ids for item in evidence_bundle.items)

    # --- (6) ExplainDeterministicAssessment persists an ExplanationPacket -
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
    assert explanation_packet.assessment_id == assessment.assessment_id
    assert explanation_packet.explanation_kind == ExplanationKind.DETERMINISTIC_RULES
    assert explanation_packet.should_abstain is False
    assert explanation_packet.uncertainty_lower is not None
    assert explanation_packet.uncertainty_upper is not None

    # --- (7) BuildHumanReviewPacket composes claims/citations/links -------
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
    # Human authority preserved throughout -- no auto-transition.
    assert review_packet.decision is None
    assert review_packet.reviewer_id is None
    assert review_packet.rationale is None
    assert review_packet.decided_at is None
    assert review_packet.should_abstain is False

    (
        _pre_analyst_review,
        claims,
        citations,
        _pre_analyst_links,
        pre_analyst_composition,
        pre_analyst_availability,
    ) = await GetHumanReviewPacket(retrieval_bundle.human_review_packets).execute(
        review_packet.packet_id
    )
    assert claims
    assert pre_analyst_composition is None
    assert pre_analyst_availability == AnalystCompositionAvailability.NOT_GENERATED
    evidence_bundle_chunk_ids = {item.evidence_chunk_id for item in evidence_bundle.items}
    assert citations
    assert all(citation.chunk_id in evidence_bundle_chunk_ids for citation in citations)

    # --- (8) GenerateAnalystNarrative: real AnalystAgent + real, credential-
    # free DeterministicTemplateAnalystProvider + real GroundingVerifier ----
    narrative_service = GenerateAnalystNarrative(
        human_review_packets=retrieval_bundle.human_review_packets,
        explanations=retrieval_bundle.explanations,
        evidence_bundles=retrieval_bundle.evidence_bundles,
        repository_session_factory=in_memory_analyst_repository_session_factory(analyst_bundle),
        audit=main_bundle.audit,
        clock=clock,
        id_factory=_SequentialIdFactory(),
        provider_id=PROVIDER_ID,
        provider_adapter_version=PROVIDER_ADAPTER_VERSION,
        provider_factory=lambda: DeterministicTemplateAnalystProvider(),
        context_budget=default_analyst_context_budget(),
        prompt_id=DEFAULT_ANALYST_PROMPT_ID,
        prompt_version=DEFAULT_ANALYST_PROMPT_VERSION,
    )
    result = await narrative_service.execute(
        GenerateAnalystNarrativeCommand(human_review_packet_id=review_packet.packet_id)
    )

    assert result.output is not None
    assert result.verification is not None

    # --- (9) GroundingVerifier verification assertions ---------------------
    verification = result.verification
    assert len(verification.checks) == _EXPECTED_VERIFICATION_CHECK_COUNT
    assert {check.check_id for check in verification.checks} == set(VerificationCheckId)

    deterministically_checkable = [
        check for check in verification.checks if check.is_deterministically_checkable
    ]
    not_deterministically_checkable = [
        check for check in verification.checks if not check.is_deterministically_checkable
    ]
    assert all(check.passed for check in deterministically_checkable)
    assert len(not_deterministically_checkable) == 1
    assert (
        not_deterministically_checkable[0].check_id
        == VerificationCheckId.UNSUPPORTED_CLAIM_DETECTION
    )

    assert verification.overall_status == VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES

    assert result.output.should_abstain == review_packet.should_abstain
    assert result.output.uncertainty_lower == review_packet.uncertainty_lower
    assert result.output.uncertainty_upper == review_packet.uncertainty_upper

    # --- (10) citation/grounding, non-tautological -------------------------
    citation_ids = {citation.citation_id for citation in citations}
    assert len(result.output.segments) >= 1
    allowed_segment_kinds = {
        AnalystSegmentKind.SUPPORTING_SYNTHESIS,
        AnalystSegmentKind.ABSTENTION_STATEMENT,
    }
    for segment in result.output.segments:
        assert segment.segment_kind in allowed_segment_kinds
        assert set(segment.cited_citation_ids).issubset(citation_ids)

    # --- (11) fail-closed composition-eligibility read ---------------------
    (
        _post_analyst_review,
        _post_analyst_claims,
        _post_analyst_citations,
        _post_analyst_links,
        analyst_composition,
        analyst_availability,
    ) = await GetHumanReviewPacket(
        retrieval_bundle.human_review_packets,
        analyst_bundle.analyst_outputs,
        analyst_bundle.verification_results,
    ).execute(review_packet.packet_id)

    assert analyst_composition is not None
    assert analyst_availability == AnalystCompositionAvailability.AVAILABLE
    composed_output, composed_verification = analyst_composition
    assert composed_output.output_id == result.output.output_id
    assert composed_verification.verification_id == result.verification.verification_id
