"""Explicitly enabled, local-demonstration-only showcase bootstrap (Phase 15, 15A).

``app.bootstrap.demo`` seeds source data only, so a fresh dashboard opens
empty. This module goes further: through the same services the CLI scripts and
API use, it builds the machine side of the review pipeline for the
deterministic synthetic scenarios -- assessments submitted for review, an
evidence corpus, retrieval and an evidence bundle, a deterministic-rules
explanation, a human-review packet, and a deterministic-provider analyst
narrative with its verification result -- so the operator dashboard has
something to show.

Audit note: each assessment's own audit timeline (the dashboard's history
section) holds its ``CREATED`` and ``SUBMITTED_FOR_REVIEW`` events. The later
steps (bundle, explanation, packet, narrative, verification) are audited under
their own subject ids, as everywhere else in the system, so they are recorded
but not listed on the assessment timeline; a route that links them is a new API
surface and is out of scope for Phase 15 (ADR-0028 D4).

**No human decision is ever created here.** The seed never starts a review,
never completes one, and never writes a ``HumanReview``: a disposition may
originate only from a human acting through the review workflow
(``docs/safety-and-scope.md``). Every seeded assessment is left awaiting that
human decision; the person running the dashboard makes it with the review
form. The seed also creates no model, no training run, and no artifact, and
needs no API key (the analyst provider is the deterministic template one,
selected explicitly).

The scenarios are left at different stages on purpose, so the dashboard shows
the states it must handle: most are complete; one has no review packet yet;
one has a packet but no analyst narrative yet.

Local demonstration only. ``app.api.app.create_app`` does not import this
module, and nothing here runs during normal startup.

Usage, from the repository root (then ``npm run dev`` in ``frontend/``)::

    uv run uvicorn app.bootstrap.showcase:showcase_app_factory --factory --app-dir backend

(add ``--host 127.0.0.1 --port 8000``, the loopback address the dashboard expects).
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from uuid import UUID, uuid4

from fastapi import FastAPI

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_analyst import (
    InMemoryAnalystRepositoryBundle,
    build_in_memory_analyst_repository_bundle,
)
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_retrieval import build_in_memory_retrieval_repository_bundle
from app.adapters.memory_training import build_in_memory_training_repository_bundle
from app.analyst.providers.deterministic_template import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    DeterministicTemplateAnalystProvider,
)
from app.api.app import create_app
from app.bootstrap.demo import DEFAULT_DEMO_SEED, seed_demo_data
from app.clock import Clock, SystemClock
from app.evaluation.splitting import SplitConfig
from app.retrieval.lexical import LexicalRetriever
from app.retrieval.query import QUERY_CONSTRUCTION_VERSION
from app.schemas.evidence_corpus import ChunkingConfig
from app.schemas.provenance import Provenance
from app.schemas.retrieval import RetrievalConfiguration, RetrievalFilterSpecification
from app.scoring.rules import RuleBasedRiskModel
from app.services.analyst import (
    DEFAULT_ANALYST_PROMPT_ID,
    DEFAULT_ANALYST_PROMPT_VERSION,
    GenerateAnalystNarrative,
    default_analyst_context_budget,
    in_memory_analyst_repository_session_factory,
)
from app.services.analyst_commands import GenerateAnalystNarrativeCommand
from app.services.assessments import CreateAssessmentFromEvent
from app.services.commands import (
    BuildDatasetSnapshotCommand,
    BuildHumanReviewPacketCommand,
    CreateAssessmentFromEventCommand,
    CreateEvidenceBundleForScenarioCommand,
    ExplainDeterministicAssessmentCommand,
    RegisterEvidenceCorpusCommand,
    SubmitAssessmentForReviewCommand,
)
from app.services.evaluation import BuildDatasetSnapshot
from app.services.evidence_corpus import RegisterEvidenceCorpus
from app.services.explanation import ExplainDeterministicAssessment
from app.services.retrieval import CreateEvidenceBundleForScenario
from app.services.review_packet import BuildHumanReviewPacket
from app.services.reviews import SubmitAssessmentForReview
from synthetic_data.generators.evidence_corpus_generator import (
    EvidenceCorpusGeneratorConfig,
    generate_evidence_corpus,
)
from synthetic_data.generators.scenario_generator import generate_dataset

DEFAULT_SHOWCASE_SEED = DEFAULT_DEMO_SEED
DEFAULT_SHOWCASE_SCENARIO_COUNT = 6
_MIN_SCENARIO_COUNT = 3  # one complete, one without a packet, one without a narrative

_FEATURE_SET_VERSION = "featureset-2026.1"
_LABEL_DEFINITION_VERSION = "labeldef-2026.1"
_RETRIEVAL_CONFIGURATION_SCHEMA_VERSION = "retrieval-configuration-v1"
_SEED_ACTOR = "showcase-seed"
_SOURCE_SYSTEM = "showcase-seed"


@dataclass(frozen=True)
class ShowcaseSummary:
    """What a showcase run actually built, by pipeline stage."""

    seed: int
    scenario_count: int
    assessments_awaiting_review: int
    review_packets: int
    analyst_narratives: int
    human_reviews: int  # always 0: a decision is never seeded


async def seed_showcase_data(
    *,
    seed: int = DEFAULT_SHOWCASE_SEED,
    scenario_count: int = DEFAULT_SHOWCASE_SCENARIO_COUNT,
    clock: Clock | None = None,
) -> tuple[FastAPI, ShowcaseSummary]:
    """Builds a FastAPI app whose in-memory repositories hold the showcase data."""
    if scenario_count < _MIN_SCENARIO_COUNT:
        raise ValueError(f"scenario_count must be at least {_MIN_SCENARIO_COUNT}")
    resolved_clock = clock if clock is not None else SystemClock()

    main = build_in_memory_repository_bundle()
    evaluation = build_in_memory_evaluation_repository_bundle()
    training = build_in_memory_training_repository_bundle()
    retrieval = build_in_memory_retrieval_repository_bundle(reviews=main.reviews)
    analyst: InMemoryAnalystRepositoryBundle = build_in_memory_analyst_repository_bundle()

    await seed_demo_data(main, seed=seed, scenario_count=scenario_count)
    scenarios = generate_dataset(seed=seed, count=scenario_count)

    snapshot_service = BuildDatasetSnapshot(evaluation.dataset_manifests, resolved_clock)
    dataset_manifest, _warnings = await snapshot_service.execute(
        BuildDatasetSnapshotCommand(
            seed=seed,
            scenario_count=scenario_count,
            feature_set_version=_FEATURE_SET_VERSION,
            label_definition_version=_LABEL_DEFINITION_VERSION,
            split_config=SplitConfig(),
        )
    )
    corpus = generate_evidence_corpus(
        scenarios,
        dataset_manifest.dataset_id,
        EvidenceCorpusGeneratorConfig(
            documents_per_scenario_range=(2, 4),
            config_version="v1",
            chunking=ChunkingConfig(max_chars=400, min_chars=50, overlap_chars=20, version="v1"),
        ),
        seed=seed,
    )
    await RegisterEvidenceCorpus(
        retrieval.evidence_corpus_manifests,
        retrieval.evidence_documents,
        retrieval.evidence_chunks,
        main.audit,
        resolved_clock,
    ).execute(
        RegisterEvidenceCorpusCommand(
            manifest=corpus.manifest, documents=corpus.documents, chunks=corpus.chunks
        )
    )
    for label in corpus.ground_truth_labels:
        await retrieval.retrieval_ground_truth_labels.add(label)

    retriever = LexicalRetriever(retrieval.evidence_chunks, retrieval.evidence_documents)
    configuration_id = uuid4()
    created_at = resolved_clock.now()
    await retrieval.retrieval_configurations.add(
        RetrievalConfiguration(
            retrieval_configuration_id=configuration_id,
            schema_version=_RETRIEVAL_CONFIGURATION_SCHEMA_VERSION,
            retriever_name=retriever.retriever_name,
            retriever_version=retriever.retriever_version,
            query_construction_version=QUERY_CONSTRUCTION_VERSION,
            top_k=5,
            filter_specification=RetrievalFilterSpecification(),
            tie_break_strategy="chunk_id_ascending",
            provenance=Provenance(
                source_system=_SOURCE_SYSTEM,
                source_id=str(configuration_id),
                retrieved_or_ingested_at=created_at,
            ),
            created_at=created_at,
        )
    )

    create_assessment = CreateAssessmentFromEvent(
        main.observed_events,
        main.evidence,
        main.entities,
        main.assessments,
        main.audit,
        RuleBasedRiskModel(),
        resolved_clock,
    )
    submit = SubmitAssessmentForReview(main.assessments, main.audit, resolved_clock)
    create_bundle = CreateEvidenceBundleForScenario(
        evaluation.dataset_manifests,
        retrieval.retrieval_configurations,
        retriever,
        retrieval.retrieval_runs,
        main.audit,
        resolved_clock,
    )
    explain = ExplainDeterministicAssessment(
        main.assessments, retrieval.explanations, main.audit, resolved_clock
    )
    build_packet = BuildHumanReviewPacket(
        main.assessments,
        retrieval.explanations,
        retrieval.evidence_bundles,
        retrieval.evidence_chunks,
        main.reviews,
        retrieval.human_review_packets,
        main.audit,
        resolved_clock,
    )
    narrate = GenerateAnalystNarrative(
        human_review_packets=retrieval.human_review_packets,
        explanations=retrieval.explanations,
        evidence_bundles=retrieval.evidence_bundles,
        repository_session_factory=in_memory_analyst_repository_session_factory(analyst),
        audit=main.audit,
        clock=resolved_clock,
        id_factory=uuid4,
        provider_id=PROVIDER_ID,
        provider_adapter_version=PROVIDER_ADAPTER_VERSION,
        provider_factory=DeterministicTemplateAnalystProvider,
        context_budget=default_analyst_context_budget(),
        prompt_id=DEFAULT_ANALYST_PROMPT_ID,
        prompt_version=DEFAULT_ANALYST_PROMPT_VERSION,
    )

    packets = 0
    narratives = 0
    last = len(scenarios) - 1
    for index, scenario in enumerate(scenarios):
        created = await create_assessment.execute(
            CreateAssessmentFromEventCommand(
                source_event_id=scenario.observed_events[0].event_id, actor=_SEED_ACTOR
            )
        )
        assessment_id: UUID = created.assessment.assessment_id
        await submit.execute(
            SubmitAssessmentForReviewCommand(
                assessment_id=assessment_id, submitted_by=_SEED_ACTOR, actor_type="system"
            )
        )
        if index == last:
            continue  # submitted, but no evidence bundle or packet yet
        bundle = await create_bundle.execute(
            CreateEvidenceBundleForScenarioCommand(
                retrieval_configuration_id=configuration_id,
                dataset_snapshot_id=dataset_manifest.dataset_id,
                scenario_id=scenario.scenario_id,
            )
        )
        explanation = await explain.execute(
            ExplainDeterministicAssessmentCommand(
                assessment_id=assessment_id,
                retrieval_run_id=bundle.retrieval_run_id,
                evidence_bundle_id=bundle.bundle_id,
            )
        )
        packet = await build_packet.execute(
            BuildHumanReviewPacketCommand(
                explanation_id=explanation.explanation_id,
                evidence_bundle_id=bundle.bundle_id,
            )
        )
        packets += 1
        if index == last - 1:
            continue  # a packet, but no analyst narrative yet
        await narrate.execute(
            GenerateAnalystNarrativeCommand(human_review_packet_id=packet.packet_id)
        )
        narratives += 1

    app = create_app(
        repositories=main,
        evaluation_repositories=evaluation,
        training_repositories=training,
        retrieval_repositories=retrieval,
        analyst_repositories=analyst,
        clock=resolved_clock,
    )
    summary = ShowcaseSummary(
        seed=seed,
        scenario_count=len(scenarios),
        assessments_awaiting_review=len(scenarios),
        review_packets=packets,
        analyst_narratives=narratives,
        human_reviews=0,
    )
    return app, summary


def showcase_app_factory(
    *,
    seed: int = DEFAULT_SHOWCASE_SEED,
    scenario_count: int = DEFAULT_SHOWCASE_SCENARIO_COUNT,
) -> FastAPI:
    """Sync wrapper for ``uvicorn --factory`` (see ``demo_app_factory``: the same
    running-loop rule applies, so the seeding runs on a short-lived worker thread
    when a loop is already running)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        app, _summary = asyncio.run(seed_showcase_data(seed=seed, scenario_count=scenario_count))
        return app

    with ThreadPoolExecutor(max_workers=1) as executor:
        app, _summary = executor.submit(
            asyncio.run, seed_showcase_data(seed=seed, scenario_count=scenario_count)
        ).result()
    return app
