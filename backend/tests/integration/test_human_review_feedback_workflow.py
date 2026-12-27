"""Phase 8 Task 8F -- end-to-end human-review feedback workflow integration
test (ADR-0016).

Proves the full Phase 8 capability as one coherent, cross-layer,
non-mocked workflow through real application services and real (in-memory)
repository bundles -- the thing no existing test currently does end to end,
since Tasks 8B/8D/8E each proved their own layer in isolation (8B against
stub/in-memory repositories directly, 8D through the CLI's own service
composition, 8E through the HTTP layer's own service composition).

Reuses ``test_end_to_end_agentic_workflow.py``'s own steps 1-7 (scenario
generation -> ``compute_assessment`` -> evidence corpus generation/
registration -> ``CreateEvidenceBundleForScenario`` ->
``ExplainDeterministicAssessment`` -> ``BuildHumanReviewPacket``) as a
file-local helper (not an import from that Phase 7 test module -- test
modules import fixtures/factories, never each other's test bodies) to reach
a real, persisted ``HumanReviewPacket``. This is a new sibling file, not an
edit to that Phase 7 file, and it never imports ``app.analyst_evaluation``.

Two scenarios, each built from its own independently-seeded assessment/
packet:

- **Scenario A (non-gating)** -- completes a real human review via
  ``CompleteAssessmentReview`` while the packet's composition state is
  ``AnalystCompositionAvailability.NOT_GENERATED`` (no analyst narrative was
  ever generated), proving the human-authority path is never gated by the
  complete absence of any analyst artifact.
- **Scenario B (analyst-composed context available)** -- generates a real
  analyst narrative first (real ``AnalystAgent`` + real credential-free
  ``DeterministicTemplateAnalystProvider`` + real ``GroundingVerifier``),
  confirms ``AnalystCompositionAvailability.AVAILABLE``, then completes a
  human review with a different decision (``REJECTED``), proving provenance/
  audit/freshness behave identically regardless of composition state and
  that the human decision never mutates the analyst's own persisted output.

No mocking of ``CompleteAssessmentReview``/``review_assessment``/
``submit_review``/``ReviewRepository`` anywhere in this file -- every step
calls a real application service against a real in-memory repository
bundle. No network call, no PostgreSQL, no live credential. Every
``reviewer_id`` used here is an obviously-synthetic placeholder string, not
an authenticated identity (``docs/safety-and-scope.md``'s Phase 8 section).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.adapters.memory import InMemoryRepositoryBundle, build_in_memory_repository_bundle
from app.adapters.memory_analyst import build_in_memory_analyst_repository_bundle
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
    build_in_memory_retrieval_repository_bundle,
)
from app.analyst.providers.deterministic_template import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    DeterministicTemplateAnalystProvider,
)
from app.clock import FixedClock
from app.retrieval.lexical import LexicalRetriever
from app.schemas.analyst import AnalystCompositionAvailability
from app.schemas.assessment import Assessment
from app.schemas.claims import HumanReviewPacket
from app.schemas.enums import ExplanationKind, ReviewStatus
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
    CompleteAssessmentReviewCommand,
    CreateEvidenceBundleForScenarioCommand,
    ExplainDeterministicAssessmentCommand,
    RegisterEvidenceCorpusCommand,
)
from app.services.evidence_corpus import RegisterEvidenceCorpus
from app.services.explanation import ExplainDeterministicAssessment
from app.services.retrieval import CreateEvidenceBundleForScenario
from app.services.review_packet import BuildHumanReviewPacket, GetHumanReviewPacket
from app.services.reviews import CompleteAssessmentReview
from synthetic_data.generators.evidence_corpus_generator import (
    EvidenceCorpusGeneratorConfig,
    generate_evidence_corpus,
)
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.unit.evaluation.factories import make_manifest
from tests.unit.schemas.factories import make_chunking_config, make_retrieval_configuration

_FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)
_SCENARIO_COUNT = 1


class _SequentialIdFactory:
    """Deterministic, reproducible ``id_factory`` -- returns ``UUID(int=n)``
    for an internally incrementing ``n``. Inlined here rather than imported
    (mirrors ``test_end_to_end_agentic_workflow.py``'s own identical, also
    locally-inlined helper); the shape/behaviour is not load-bearing."""

    def __init__(self, start: int = 1) -> None:
        self._next = start

    def __call__(self) -> UUID:
        value = self._next
        self._next += 1
        return UUID(int=value)


@dataclass
class _PacketFixture:
    """Everything one call to ``_build_human_review_packet`` produces:
    the in-memory repository bundles a later step (analyst narrative
    generation, human-review completion) needs to keep operating against
    the same persisted state, plus the resulting ``Assessment``/
    ``HumanReviewPacket`` themselves."""

    main_bundle: InMemoryRepositoryBundle
    retrieval_bundle: InMemoryRetrievalRepositoryBundle
    clock: FixedClock
    assessment: Assessment
    packet: HumanReviewPacket


async def _build_human_review_packet(seed: int) -> _PacketFixture:
    """Mirrors ``test_end_to_end_agentic_workflow.py``'s own steps 1-7
    (scenario generation -> ``compute_assessment`` -> evidence corpus
    generation/registration -> ``CreateEvidenceBundleForScenario`` ->
    ``ExplainDeterministicAssessment`` -> ``BuildHumanReviewPacket``),
    reusable for two independently-seeded assessments/packets. Zero analyst
    involvement happens here -- callers that need analyst composition run
    ``GenerateAnalystNarrative`` themselves afterward, against the returned
    bundles."""
    main_bundle = build_in_memory_repository_bundle()
    evaluation_bundle = build_in_memory_evaluation_repository_bundle()
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    clock = FixedClock(start=_FIXED_TIME)

    # --- (1) registered synthetic dataset snapshot and scenario -----------
    manifest = make_manifest(seed=seed, scenario_count=_SCENARIO_COUNT)
    await evaluation_bundle.dataset_manifests.add(manifest)
    scenarios = generate_dataset(seed, _SCENARIO_COUNT)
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

    # --- (3) generate_evidence_corpus: real fictional evidence generation -
    corpus_config = EvidenceCorpusGeneratorConfig(
        documents_per_scenario_range=(2, 2),
        config_version="human-review-feedback-workflow-test-v1",
        chunking=make_chunking_config(),
    )
    corpus_result = generate_evidence_corpus(
        [scenario], dataset_snapshot_id, corpus_config, seed=seed
    )

    # --- (4) RegisterEvidenceCorpus persists EvidenceDocument/EvidenceChunk
    register_corpus = RegisterEvidenceCorpus(
        retrieval_bundle.evidence_corpus_manifests,
        retrieval_bundle.evidence_documents,
        retrieval_bundle.evidence_chunks,
        main_bundle.audit,
        clock,
    )
    await register_corpus.execute(
        RegisterEvidenceCorpusCommand(
            manifest=corpus_result.manifest,
            documents=corpus_result.documents,
            chunks=corpus_result.chunks,
        )
    )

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
    assert explanation_packet.explanation_kind == ExplanationKind.DETERMINISTIC_RULES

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
    packet = await build_packet.execute(
        BuildHumanReviewPacketCommand(
            explanation_id=explanation_packet.explanation_id,
            evidence_bundle_id=evidence_bundle.bundle_id,
        )
    )

    return _PacketFixture(
        main_bundle=main_bundle,
        retrieval_bundle=retrieval_bundle,
        clock=clock,
        assessment=assessment,
        packet=packet,
    )


async def test_human_review_completes_with_no_analyst_composition_available() -> None:
    """Scenario A -- the primary Phase 8 assertion, no analyst step at all.

    A human review completes successfully against a packet whose
    composition state is the weakest possible (``NOT_GENERATED``), proving
    the human-authority path is never gated by the complete absence of any
    analyst artifact (ADR-0016 D14)."""
    fixture = await _build_human_review_packet(seed=810_001)

    # --- step 1: confirm NOT_GENERATED before any review exists -----------
    (
        _pre_review_packet,
        claims,
        _citations,
        _links,
        pre_review_composition,
        pre_review_availability,
    ) = await GetHumanReviewPacket(fixture.retrieval_bundle.human_review_packets).execute(
        fixture.packet.packet_id
    )
    assert claims
    assert pre_review_composition is None
    assert pre_review_availability == AnalystCompositionAvailability.NOT_GENERATED

    # --- step 2: complete a real human review, no analyst artifact exists --
    fixture.clock.advance(timedelta(hours=1))
    complete_review = CompleteAssessmentReview(
        fixture.main_bundle.assessments,
        fixture.main_bundle.reviews,
        fixture.main_bundle.audit,
        fixture.clock,
        fixture.retrieval_bundle.human_review_packets,
    )
    result = await complete_review.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=fixture.assessment.assessment_id,
            reviewer_id="synthetic-reviewer-01",
            decision=ReviewStatus.APPROVED,
            rationale="Approved after weighing the composed packet against the evidence.",
            reviewed_packet_id=fixture.packet.packet_id,
        )
    )

    # --- step 3: provenance, from both the in-call result and a fresh,
    # independent re-read of the persisted HumanReview -----------------
    assert result.review.reviewed_packet_id == fixture.packet.packet_id
    stored_reviews = await fixture.main_bundle.reviews.list_for_assessment(
        fixture.assessment.assessment_id
    )
    assert len(stored_reviews) == 1
    assert stored_reviews[0].reviewed_packet_id == fixture.packet.packet_id

    # --- step 4: exactly one new audit event for this assessment ----------
    audit_events = await fixture.main_bundle.audit.list_for_subject(
        fixture.assessment.assessment_id
    )
    assert len(audit_events) == 1
    assert audit_events[0].details["reviewed_packet_id"] == str(fixture.packet.packet_id)

    # --- step 5: fresh-current-review read, through GetHumanReviewPacket --
    current_review = await GetHumanReviewPacket(
        fixture.retrieval_bundle.human_review_packets,
        reviews=fixture.main_bundle.reviews,
    ).get_current_review(fixture.assessment.assessment_id)
    assert current_review is not None
    assert current_review.review_id == result.review.review_id
    assert current_review.decision == ReviewStatus.APPROVED

    # --- step 6: the packet's own frozen, build-time-snapshot fields stay
    # None -- they were populated before any review existed ----------------
    assert fixture.packet.decision is None
    assert fixture.packet.reviewer_id is None
    assert fixture.packet.rationale is None
    assert fixture.packet.decided_at is None

    # --- step 7: the original Assessment record is unaffected --------------
    refetched_assessment = await fixture.main_bundle.assessments.get(
        fixture.assessment.assessment_id
    )
    assert refetched_assessment.risk_tier == fixture.assessment.risk_tier
    assert refetched_assessment.risk_score == fixture.assessment.risk_score


async def test_human_review_completes_with_analyst_composition_available() -> None:
    """Scenario B -- analyst-composed context available.

    Proves provenance/audit/freshness behave identically regardless of
    composition state, and that a human decision never mutates the
    analyst's own already-persisted output/verification (machine-support
    state is not human approval)."""
    fixture = await _build_human_review_packet(seed=810_002)
    analyst_bundle = build_in_memory_analyst_repository_bundle()

    # --- step 8: generate a real analyst narrative first --------------------
    narrative_service = GenerateAnalystNarrative(
        human_review_packets=fixture.retrieval_bundle.human_review_packets,
        explanations=fixture.retrieval_bundle.explanations,
        evidence_bundles=fixture.retrieval_bundle.evidence_bundles,
        repository_session_factory=in_memory_analyst_repository_session_factory(analyst_bundle),
        audit=fixture.main_bundle.audit,
        clock=fixture.clock,
        id_factory=_SequentialIdFactory(),
        provider_id=PROVIDER_ID,
        provider_adapter_version=PROVIDER_ADAPTER_VERSION,
        provider_factory=lambda: DeterministicTemplateAnalystProvider(),
        context_budget=default_analyst_context_budget(),
        prompt_id=DEFAULT_ANALYST_PROMPT_ID,
        prompt_version=DEFAULT_ANALYST_PROMPT_VERSION,
    )
    narrative_result = await narrative_service.execute(
        GenerateAnalystNarrativeCommand(human_review_packet_id=fixture.packet.packet_id)
    )
    assert narrative_result.output is not None
    assert narrative_result.verification is not None

    (
        _pre_review_packet,
        _pre_review_claims,
        _pre_review_citations,
        _pre_review_links,
        pre_review_composition,
        pre_review_availability,
    ) = await GetHumanReviewPacket(
        fixture.retrieval_bundle.human_review_packets,
        analyst_bundle.analyst_outputs,
        analyst_bundle.verification_results,
    ).execute(fixture.packet.packet_id)
    assert pre_review_availability == AnalystCompositionAvailability.AVAILABLE
    assert pre_review_composition is not None
    pre_review_output, pre_review_verification = pre_review_composition

    # --- step 9: complete a human review, decision REJECTED this time -----
    fixture.clock.advance(timedelta(hours=1))
    complete_review = CompleteAssessmentReview(
        fixture.main_bundle.assessments,
        fixture.main_bundle.reviews,
        fixture.main_bundle.audit,
        fixture.clock,
        fixture.retrieval_bundle.human_review_packets,
    )
    result = await complete_review.execute(
        CompleteAssessmentReviewCommand(
            assessment_id=fixture.assessment.assessment_id,
            reviewer_id="synthetic-reviewer-02",
            decision=ReviewStatus.REJECTED,
            rationale="Rejected after weighing the composed analyst narrative against evidence.",
            reviewed_packet_id=fixture.packet.packet_id,
        )
    )

    # --- step 10: provenance, audit-once, fresh-current-review -------------
    assert result.review.reviewed_packet_id == fixture.packet.packet_id
    stored_reviews = await fixture.main_bundle.reviews.list_for_assessment(
        fixture.assessment.assessment_id
    )
    assert len(stored_reviews) == 1
    assert stored_reviews[0].reviewed_packet_id == fixture.packet.packet_id

    audit_events = await fixture.main_bundle.audit.list_for_subject(
        fixture.assessment.assessment_id
    )
    assert len(audit_events) == 1
    assert audit_events[0].details["reviewed_packet_id"] == str(fixture.packet.packet_id)

    current_review = await GetHumanReviewPacket(
        fixture.retrieval_bundle.human_review_packets,
        reviews=fixture.main_bundle.reviews,
    ).get_current_review(fixture.assessment.assessment_id)
    assert current_review is not None
    assert current_review.review_id == result.review.review_id
    assert current_review.decision == ReviewStatus.REJECTED

    # --- step 11: the analyst's own persisted output/verification are
    # unaffected by the human decision --------------------------------------
    (
        _post_review_packet,
        _post_review_claims,
        _post_review_citations,
        _post_review_links,
        post_review_composition,
        post_review_availability,
    ) = await GetHumanReviewPacket(
        fixture.retrieval_bundle.human_review_packets,
        analyst_bundle.analyst_outputs,
        analyst_bundle.verification_results,
    ).execute(fixture.packet.packet_id)
    assert post_review_availability == AnalystCompositionAvailability.AVAILABLE
    assert post_review_composition is not None
    post_review_output, post_review_verification = post_review_composition
    assert post_review_output.output_id == pre_review_output.output_id
    assert post_review_verification.overall_status == pre_review_verification.overall_status
