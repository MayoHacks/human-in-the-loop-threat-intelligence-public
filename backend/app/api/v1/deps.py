"""Request-scoped dependency injection for the v1 API (Phase 3A/3B; ADR-0009).

Every dependency function here reads the repository bundle, ``Clock``, and
``RiskModel`` stored on ``app.state`` by ``app.api.app.create_app`` and
constructs a fresh application-service instance per request. No route
constructs a repository, a ``Clock``, or a ``RiskModel`` itself, and no
dependency here is a module-level mutable singleton.

``get_repository_bundle`` behaves differently depending on which backend
``create_app`` wired up (see that module's docstring):

- **In-memory** (``app.state.repositories`` set, ``app.state.db_session_factory``
  absent): yields that one bundle unchanged, byte-for-byte the Phase 3A
  behaviour -- the same bundle instance is reused across every request made
  against that app, exactly as before.
- **PostgreSQL** (``app.state.db_session_factory`` set): opens one
  ``PostgresUnitOfWork`` -- one real ``AsyncSession`` and one transaction --
  per HTTP request, yields its bundle to the request handler, and commits on
  a clean response or rolls back if the handler raised. No ``AsyncSession``
  is ever shared across two requests.

This two-layer structure (bundle accessor -> per-repository accessor ->
per-service accessor) is what lets the PostgreSQL backend plug in without
touching any route: only ``create_app`` and this module's bundle/
per-repository accessors know which backend is active. Every route depends
on a *service* dependency (the ``...ServiceDep`` aliases at the bottom of
this module), never on a repository dependency directly.
"""

from collections.abc import AsyncIterator
from typing import Annotated, cast

from fastapi import Depends, Request

from app.adapters.memory import InMemoryRepositoryBundle
from app.adapters.memory_analyst import InMemoryAnalystRepositoryBundle
from app.adapters.memory_evaluation import InMemoryEvaluationRepositoryBundle
from app.adapters.memory_retrieval import InMemoryRetrievalRepositoryBundle
from app.adapters.memory_training import InMemoryTrainingRepositoryBundle
from app.adapters.postgres.analyst_unit_of_work import (
    AnalystPostgresUnitOfWork,
)
from app.adapters.postgres.evaluation_unit_of_work import EvaluationPostgresUnitOfWork
from app.adapters.postgres.retrieval_unit_of_work import RetrievalPostgresUnitOfWork
from app.adapters.postgres.training_unit_of_work import TrainingPostgresUnitOfWork
from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.clock import Clock
from app.repositories.analyst_bundle import AnalystRepositoryBundle
from app.repositories.analyst_interfaces import (
    AnalystOutputRepository,
    GenerationAttemptRepository,
    VerificationResultRepository,
)
from app.repositories.artifact_store import ArtifactStore
from app.repositories.bundle import RepositoryBundle
from app.repositories.evaluation_bundle import EvaluationRepositoryBundle
from app.repositories.evaluation_interfaces import (
    BenchmarkRunRepository,
    DatasetManifestRepository,
    MetricResultRepository,
)
from app.repositories.interfaces import (
    AssessmentRepository,
    AuditRepository,
    EntityRepository,
    EvidenceRepository,
    ObservedEventRepository,
    ReviewRepository,
)
from app.repositories.retrieval_bundle import RetrievalRepositoryBundle
from app.repositories.retrieval_interfaces import (
    EvidenceBundleRepository,
    EvidenceDocumentRepository,
    ExplanationRepository,
    HumanReviewPacketRepository,
    RetrievalEvaluationRepository,
)
from app.repositories.training_bundle import TrainingRepositoryBundle
from app.repositories.training_interfaces import (
    ModelArtifactRepository,
    ModelLifecycleEventRepository,
    ModelManifestRepository,
    TrainingRunRepository,
)
from app.scoring.interfaces import RiskModel
from app.services.analyst import GetAnalystOutput, GetVerificationResult, ListGenerationAttempts
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.assessments import (
    CreateAssessmentFromEvent,
    GetAssessment,
    GetObservedEvent,
    ListAssessments,
)
from app.services.audit import GetAssessmentAuditHistory
from app.services.evaluation import GetBenchmarkRun, GetDatasetManifest, ListBenchmarkRuns
from app.services.evidence_corpus import ListEvidenceDocuments
from app.services.explanation import GetExplanationPacket
from app.services.inference import RunTrustedModelInference
from app.services.ingestion import IngestEvidenceItem, IngestObservedEvent, IngestSyntheticEntity
from app.services.retrieval import GetEvidenceBundle
from app.services.retrieval_evaluation import GetRetrievalEvaluationResult
from app.services.review_packet import GetHumanReviewPacket
from app.services.reviews import (
    CompleteAssessmentReview,
    ListAssessmentReviews,
    StartAssessmentReview,
    SubmitAssessmentForReview,
)
from app.services.training import (
    GetModelManifest,
    GetTrainingRun,
    ListModelManifests,
    ListTrainingRuns,
)

# --- app-state accessors -----------------------------------------------


async def get_repository_bundle(request: Request) -> AsyncIterator[RepositoryBundle]:
    """Yields the repository bundle for this one request.

    If ``create_app`` wired up a PostgreSQL session factory
    (``app.state.db_session_factory``), this opens one ``PostgresUnitOfWork``
    -- one transaction -- for the lifetime of this request, committing on a
    clean response and rolling back if the request handler raised. Otherwise
    it yields ``app.state.repositories`` unchanged, exactly as Phase 3A did.
    """
    session_factory = getattr(request.app.state, "db_session_factory", None)
    if session_factory is not None:
        async with PostgresUnitOfWork(session_factory) as bundle:
            yield bundle
    else:
        yield cast(InMemoryRepositoryBundle, request.app.state.repositories)


def get_clock(request: Request) -> Clock:
    return cast(Clock, request.app.state.clock)


def get_risk_model(request: Request) -> RiskModel:
    return cast(RiskModel, request.app.state.risk_model)


def get_artifact_store(request: Request) -> ArtifactStore:
    return cast(ArtifactStore, request.app.state.artifact_store)


RepositoryBundleDep = Annotated[RepositoryBundle, Depends(get_repository_bundle)]
ClockDep = Annotated[Clock, Depends(get_clock)]
RiskModelDep = Annotated[RiskModel, Depends(get_risk_model)]
ArtifactStoreDep = Annotated[ArtifactStore, Depends(get_artifact_store)]


# --- per-repository accessors -------------------------------------------


def get_observed_event_repository(bundle: RepositoryBundleDep) -> ObservedEventRepository:
    return bundle.observed_events


def get_evidence_repository(bundle: RepositoryBundleDep) -> EvidenceRepository:
    return bundle.evidence


def get_entity_repository(bundle: RepositoryBundleDep) -> EntityRepository:
    return bundle.entities


def get_assessment_repository(bundle: RepositoryBundleDep) -> AssessmentRepository:
    return bundle.assessments


def get_review_repository(bundle: RepositoryBundleDep) -> ReviewRepository:
    return bundle.reviews


def get_audit_repository(bundle: RepositoryBundleDep) -> AuditRepository:
    return bundle.audit


ObservedEventRepositoryDep = Annotated[
    ObservedEventRepository, Depends(get_observed_event_repository)
]
EvidenceRepositoryDep = Annotated[EvidenceRepository, Depends(get_evidence_repository)]
EntityRepositoryDep = Annotated[EntityRepository, Depends(get_entity_repository)]
AssessmentRepositoryDep = Annotated[AssessmentRepository, Depends(get_assessment_repository)]
ReviewRepositoryDep = Annotated[ReviewRepository, Depends(get_review_repository)]
AuditRepositoryDep = Annotated[AuditRepository, Depends(get_audit_repository)]


# --- ingestion services ---------------------------------------------------


def get_ingest_observed_event_service(
    observed_events: ObservedEventRepositoryDep,
) -> IngestObservedEvent:
    return IngestObservedEvent(observed_events)


def get_ingest_evidence_item_service(evidence: EvidenceRepositoryDep) -> IngestEvidenceItem:
    return IngestEvidenceItem(evidence)


def get_ingest_synthetic_entity_service(entities: EntityRepositoryDep) -> IngestSyntheticEntity:
    return IngestSyntheticEntity(entities)


IngestObservedEventServiceDep = Annotated[
    IngestObservedEvent, Depends(get_ingest_observed_event_service)
]
IngestEvidenceItemServiceDep = Annotated[
    IngestEvidenceItem, Depends(get_ingest_evidence_item_service)
]
IngestSyntheticEntityServiceDep = Annotated[
    IngestSyntheticEntity, Depends(get_ingest_synthetic_entity_service)
]


def get_get_observed_event_service(
    observed_events: ObservedEventRepositoryDep,
) -> GetObservedEvent:
    return GetObservedEvent(observed_events)


GetObservedEventServiceDep = Annotated[GetObservedEvent, Depends(get_get_observed_event_service)]


# --- assessment services ---------------------------------------------------


def get_create_assessment_from_event_service(
    observed_events: ObservedEventRepositoryDep,
    evidence: EvidenceRepositoryDep,
    entities: EntityRepositoryDep,
    assessments: AssessmentRepositoryDep,
    audit: AuditRepositoryDep,
    risk_model: RiskModelDep,
    clock: ClockDep,
) -> CreateAssessmentFromEvent:
    return CreateAssessmentFromEvent(
        observed_events, evidence, entities, assessments, audit, risk_model, clock
    )


def get_get_assessment_service(assessments: AssessmentRepositoryDep) -> GetAssessment:
    return GetAssessment(assessments)


def get_list_assessments_service(assessments: AssessmentRepositoryDep) -> ListAssessments:
    return ListAssessments(assessments)


CreateAssessmentFromEventServiceDep = Annotated[
    CreateAssessmentFromEvent, Depends(get_create_assessment_from_event_service)
]
GetAssessmentServiceDep = Annotated[GetAssessment, Depends(get_get_assessment_service)]
ListAssessmentsServiceDep = Annotated[ListAssessments, Depends(get_list_assessments_service)]


# --- review services ---------------------------------------------------


def get_submit_assessment_for_review_service(
    assessments: AssessmentRepositoryDep,
    audit: AuditRepositoryDep,
    clock: ClockDep,
) -> SubmitAssessmentForReview:
    return SubmitAssessmentForReview(assessments, audit, clock)


def get_start_assessment_review_service(
    assessments: AssessmentRepositoryDep,
    audit: AuditRepositoryDep,
    clock: ClockDep,
) -> StartAssessmentReview:
    return StartAssessmentReview(assessments, audit, clock)


def get_list_assessment_reviews_service(reviews: ReviewRepositoryDep) -> ListAssessmentReviews:
    return ListAssessmentReviews(reviews)


SubmitAssessmentForReviewServiceDep = Annotated[
    SubmitAssessmentForReview, Depends(get_submit_assessment_for_review_service)
]
StartAssessmentReviewServiceDep = Annotated[
    StartAssessmentReview, Depends(get_start_assessment_review_service)
]
ListAssessmentReviewsServiceDep = Annotated[
    ListAssessmentReviews, Depends(get_list_assessment_reviews_service)
]
# get_complete_assessment_review_service/CompleteAssessmentReviewServiceDep are
# defined further below, after HumanReviewPacketRepositoryDep -- this service
# needs a HumanReviewPacketRepository from the Phase 5A RetrievalRepositoryBundle
# (Task 8B, ADR-0016 D6/D7), which is not yet defined this early in the module.


# --- audit services ---------------------------------------------------


def get_assessment_audit_history_service(
    audit: AuditRepositoryDep,
) -> GetAssessmentAuditHistory:
    return GetAssessmentAuditHistory(audit)


GetAssessmentAuditHistoryServiceDep = Annotated[
    GetAssessmentAuditHistory, Depends(get_assessment_audit_history_service)
]


# --- evaluation services ---------------------------------------------------


async def get_evaluation_repository_bundle(
    request: Request,
) -> AsyncIterator[EvaluationRepositoryBundle]:
    """Yields the evaluation repository bundle for this one request.

    Mirrors ``get_repository_bundle`` exactly: if ``create_app`` wired up a
    PostgreSQL session factory (``app.state.db_session_factory``), this
    opens one ``EvaluationPostgresUnitOfWork`` -- reusing that SAME session
    factory, never a second engine or session factory -- for the lifetime
    of this request. Otherwise it yields ``app.state.evaluation_repositories``
    unchanged.
    """
    session_factory = getattr(request.app.state, "db_session_factory", None)
    if session_factory is not None:
        async with EvaluationPostgresUnitOfWork(session_factory) as bundle:
            yield bundle
    else:
        yield cast(
            InMemoryEvaluationRepositoryBundle, request.app.state.evaluation_repositories
        )


EvaluationRepositoryBundleDep = Annotated[
    EvaluationRepositoryBundle, Depends(get_evaluation_repository_bundle)
]


def get_dataset_manifest_repository(
    bundle: EvaluationRepositoryBundleDep,
) -> DatasetManifestRepository:
    return bundle.dataset_manifests


def get_benchmark_run_repository(bundle: EvaluationRepositoryBundleDep) -> BenchmarkRunRepository:
    return bundle.benchmark_runs


def get_metric_result_repository(bundle: EvaluationRepositoryBundleDep) -> MetricResultRepository:
    return bundle.metric_results


DatasetManifestRepositoryDep = Annotated[
    DatasetManifestRepository, Depends(get_dataset_manifest_repository)
]
BenchmarkRunRepositoryDep = Annotated[BenchmarkRunRepository, Depends(get_benchmark_run_repository)]
MetricResultRepositoryDep = Annotated[
    MetricResultRepository, Depends(get_metric_result_repository)
]


def get_get_dataset_manifest_service(
    dataset_manifests: DatasetManifestRepositoryDep,
) -> GetDatasetManifest:
    return GetDatasetManifest(dataset_manifests)


def get_get_benchmark_run_service(
    benchmark_runs: BenchmarkRunRepositoryDep, metric_results: MetricResultRepositoryDep
) -> GetBenchmarkRun:
    return GetBenchmarkRun(benchmark_runs, metric_results)


def get_list_benchmark_runs_service(benchmark_runs: BenchmarkRunRepositoryDep) -> ListBenchmarkRuns:
    return ListBenchmarkRuns(benchmark_runs)


GetDatasetManifestServiceDep = Annotated[
    GetDatasetManifest, Depends(get_get_dataset_manifest_service)
]
GetBenchmarkRunServiceDep = Annotated[GetBenchmarkRun, Depends(get_get_benchmark_run_service)]
ListBenchmarkRunsServiceDep = Annotated[
    ListBenchmarkRuns, Depends(get_list_benchmark_runs_service)
]


# --- training/model-governance services (Phase 4B; ADR-0012; read-only) ----


async def get_training_repository_bundle(
    request: Request,
) -> AsyncIterator[TrainingRepositoryBundle]:
    """Yields the training repository bundle for this one request.

    Mirrors ``get_evaluation_repository_bundle`` exactly: if ``create_app``
    wired up a PostgreSQL session factory (``app.state.db_session_factory``),
    this opens one ``TrainingPostgresUnitOfWork`` -- reusing that SAME
    session factory, never a second engine or session factory -- for the
    lifetime of this request. Otherwise it yields
    ``app.state.training_repositories`` unchanged. Every route that depends
    on this is read-only (``app.api.v1.routes.training_runs``/``models``),
    so the transaction this opens in the PostgreSQL branch never has
    anything to commit beyond the read itself.
    """
    session_factory = getattr(request.app.state, "db_session_factory", None)
    if session_factory is not None:
        async with TrainingPostgresUnitOfWork(session_factory) as bundle:
            yield bundle
    else:
        yield cast(InMemoryTrainingRepositoryBundle, request.app.state.training_repositories)


TrainingRepositoryBundleDep = Annotated[
    TrainingRepositoryBundle, Depends(get_training_repository_bundle)
]


def get_training_run_repository(bundle: TrainingRepositoryBundleDep) -> TrainingRunRepository:
    return bundle.training_runs


def get_model_manifest_repository(bundle: TrainingRepositoryBundleDep) -> ModelManifestRepository:
    return bundle.model_manifests


def get_model_lifecycle_event_repository(
    bundle: TrainingRepositoryBundleDep,
) -> ModelLifecycleEventRepository:
    return bundle.model_lifecycle_events


def get_model_artifact_repository(bundle: TrainingRepositoryBundleDep) -> ModelArtifactRepository:
    return bundle.model_artifacts


TrainingRunRepositoryDep = Annotated[TrainingRunRepository, Depends(get_training_run_repository)]
ModelManifestRepositoryDep = Annotated[
    ModelManifestRepository, Depends(get_model_manifest_repository)
]
ModelLifecycleEventRepositoryDep = Annotated[
    ModelLifecycleEventRepository, Depends(get_model_lifecycle_event_repository)
]
ModelArtifactRepositoryDep = Annotated[
    ModelArtifactRepository, Depends(get_model_artifact_repository)
]


def get_get_training_run_service(training_runs: TrainingRunRepositoryDep) -> GetTrainingRun:
    return GetTrainingRun(training_runs)


def get_list_training_runs_service(training_runs: TrainingRunRepositoryDep) -> ListTrainingRuns:
    return ListTrainingRuns(training_runs)


def get_get_model_manifest_service(
    model_manifests: ModelManifestRepositoryDep,
    model_lifecycle_events: ModelLifecycleEventRepositoryDep,
) -> GetModelManifest:
    return GetModelManifest(model_manifests, model_lifecycle_events)


def get_list_model_manifests_service(
    model_manifests: ModelManifestRepositoryDep,
) -> ListModelManifests:
    return ListModelManifests(model_manifests)


GetTrainingRunServiceDep = Annotated[GetTrainingRun, Depends(get_get_training_run_service)]
ListTrainingRunsServiceDep = Annotated[
    ListTrainingRuns, Depends(get_list_training_runs_service)
]
GetModelManifestServiceDep = Annotated[
    GetModelManifest, Depends(get_get_model_manifest_service)
]
ListModelManifestsServiceDep = Annotated[
    ListModelManifests, Depends(get_list_model_manifests_service)
]


# --- trusted inference (Phase 4B; ADR-0012 Task #7) -------------------------


def get_trusted_artifact_loader(
    model_manifests: ModelManifestRepositoryDep,
    model_artifacts: ModelArtifactRepositoryDep,
    training_runs: TrainingRunRepositoryDep,
    artifact_store: ArtifactStoreDep,
) -> TrustedArtifactLoader:
    return TrustedArtifactLoader(model_manifests, model_artifacts, training_runs, artifact_store)


TrustedArtifactLoaderDep = Annotated[
    TrustedArtifactLoader, Depends(get_trusted_artifact_loader)
]


def get_run_trusted_model_inference_service(
    dataset_manifests: DatasetManifestRepositoryDep,
    model_manifests: ModelManifestRepositoryDep,
    artifact_loader: TrustedArtifactLoaderDep,
    clock: ClockDep,
) -> RunTrustedModelInference:
    return RunTrustedModelInference(dataset_manifests, model_manifests, artifact_loader, clock)


RunTrustedModelInferenceServiceDep = Annotated[
    RunTrustedModelInference, Depends(get_run_trusted_model_inference_service)
]


# --- Phase 5A retrieval/evidence/explanation/review-packet/retrieval-
# evaluation read services (ADR-0013, Task 5A-5; read-only -- decision W.5) --


async def get_retrieval_repository_bundle(
    request: Request,
) -> AsyncIterator[RetrievalRepositoryBundle]:
    """Yields the Phase 5A retrieval repository bundle for this one request.

    Mirrors ``get_evaluation_repository_bundle``/``get_training_repository_bundle``
    exactly: if ``create_app`` wired up a PostgreSQL session factory
    (``app.state.db_session_factory``), this opens one
    ``RetrievalPostgresUnitOfWork`` -- reusing that SAME session factory,
    never a second engine or session factory -- for the lifetime of this
    request. Otherwise it yields ``app.state.retrieval_repositories``
    unchanged. Every route that depends on this is read-only (this task adds
    no HTTP mutation route over any Phase 5A aggregate, per decision W.5), so
    the transaction this opens in the PostgreSQL branch never has anything to
    commit beyond the read itself.
    """
    session_factory = getattr(request.app.state, "db_session_factory", None)
    if session_factory is not None:
        async with RetrievalPostgresUnitOfWork(session_factory) as bundle:
            yield bundle
    else:
        yield cast(InMemoryRetrievalRepositoryBundle, request.app.state.retrieval_repositories)


RetrievalRepositoryBundleDep = Annotated[
    RetrievalRepositoryBundle, Depends(get_retrieval_repository_bundle)
]


def get_evidence_document_repository(
    bundle: RetrievalRepositoryBundleDep,
) -> EvidenceDocumentRepository:
    return bundle.evidence_documents


def get_evidence_bundle_repository(
    bundle: RetrievalRepositoryBundleDep,
) -> EvidenceBundleRepository:
    return bundle.evidence_bundles


def get_explanation_repository(bundle: RetrievalRepositoryBundleDep) -> ExplanationRepository:
    return bundle.explanations


def get_human_review_packet_repository(
    bundle: RetrievalRepositoryBundleDep,
) -> HumanReviewPacketRepository:
    return bundle.human_review_packets


def get_retrieval_evaluation_repository(
    bundle: RetrievalRepositoryBundleDep,
) -> RetrievalEvaluationRepository:
    return bundle.retrieval_evaluation_results


EvidenceDocumentRepositoryDep = Annotated[
    EvidenceDocumentRepository, Depends(get_evidence_document_repository)
]
EvidenceBundleRepositoryDep = Annotated[
    EvidenceBundleRepository, Depends(get_evidence_bundle_repository)
]
ExplanationRepositoryDep = Annotated[ExplanationRepository, Depends(get_explanation_repository)]
HumanReviewPacketRepositoryDep = Annotated[
    HumanReviewPacketRepository, Depends(get_human_review_packet_repository)
]
RetrievalEvaluationRepositoryDep = Annotated[
    RetrievalEvaluationRepository, Depends(get_retrieval_evaluation_repository)
]


def get_complete_assessment_review_service(
    assessments: AssessmentRepositoryDep,
    reviews: ReviewRepositoryDep,
    audit: AuditRepositoryDep,
    clock: ClockDep,
    human_review_packets: HumanReviewPacketRepositoryDep,
) -> CompleteAssessmentReview:
    """Defined here, not with the other review services above, because it
    needs a ``HumanReviewPacketRepository`` from the Phase 5A
    ``RetrievalRepositoryBundle`` (Task 8B, ADR-0016 D6/D7/D10) -- the same
    cross-bundle composition pattern ``get_get_human_review_packet_service``
    below already uses. Only ever reads through ``human_review_packets``
    (never writes), so no cross-bundle atomicity is required."""
    return CompleteAssessmentReview(assessments, reviews, audit, clock, human_review_packets)


CompleteAssessmentReviewServiceDep = Annotated[
    CompleteAssessmentReview, Depends(get_complete_assessment_review_service)
]


# --- Phase 6 analyst read services (ADR-0014, Task 6E; read-only --
# D-API-CLI boundary: no route in this application ever triggers narrative
# generation or mutates AnalystRepositoryBundle state) ---------------------


async def get_analyst_repository_bundle(
    request: Request,
) -> AsyncIterator[AnalystRepositoryBundle]:
    """Yields the Task 6D analyst repository bundle for this one request.

    Mirrors ``get_retrieval_repository_bundle`` exactly: if ``create_app``
    wired up a PostgreSQL session factory (``app.state.db_session_factory``),
    this opens one ``AnalystPostgresUnitOfWork`` -- reusing that SAME session
    factory, never a second engine or session factory -- for the lifetime of
    this request. Otherwise it yields ``app.state.analyst_repositories``
    unchanged. Every route that depends on this is read-only -- no HTTP
    route in this application ever generates a narrative or mutates
    ``AnalystRepositoryBundle`` state, so the transaction this opens in the
    PostgreSQL branch never has anything to commit beyond the read itself.
    """
    session_factory = getattr(request.app.state, "db_session_factory", None)
    if session_factory is not None:
        async with AnalystPostgresUnitOfWork(session_factory) as bundle:
            yield bundle
    else:
        yield cast(InMemoryAnalystRepositoryBundle, request.app.state.analyst_repositories)


AnalystRepositoryBundleDep = Annotated[
    AnalystRepositoryBundle, Depends(get_analyst_repository_bundle)
]


def get_analyst_output_repository(bundle: AnalystRepositoryBundleDep) -> AnalystOutputRepository:
    return bundle.analyst_outputs


def get_verification_result_repository(
    bundle: AnalystRepositoryBundleDep,
) -> VerificationResultRepository:
    return bundle.verification_results


def get_generation_attempt_repository(
    bundle: AnalystRepositoryBundleDep,
) -> GenerationAttemptRepository:
    return bundle.generation_attempts


AnalystOutputRepositoryDep = Annotated[
    AnalystOutputRepository, Depends(get_analyst_output_repository)
]
VerificationResultRepositoryDep = Annotated[
    VerificationResultRepository, Depends(get_verification_result_repository)
]
GenerationAttemptRepositoryDep = Annotated[
    GenerationAttemptRepository, Depends(get_generation_attempt_repository)
]


def get_get_analyst_output_service(analyst_outputs: AnalystOutputRepositoryDep) -> GetAnalystOutput:
    return GetAnalystOutput(analyst_outputs)


def get_get_verification_result_service(
    verification_results: VerificationResultRepositoryDep,
) -> GetVerificationResult:
    return GetVerificationResult(verification_results)


def get_list_generation_attempts_service(
    generation_attempts: GenerationAttemptRepositoryDep,
) -> ListGenerationAttempts:
    return ListGenerationAttempts(generation_attempts)


GetAnalystOutputServiceDep = Annotated[
    GetAnalystOutput, Depends(get_get_analyst_output_service)
]
GetVerificationResultServiceDep = Annotated[
    GetVerificationResult, Depends(get_get_verification_result_service)
]
ListGenerationAttemptsServiceDep = Annotated[
    ListGenerationAttempts, Depends(get_list_generation_attempts_service)
]


def get_list_evidence_documents_service(
    evidence_documents: EvidenceDocumentRepositoryDep,
) -> ListEvidenceDocuments:
    return ListEvidenceDocuments(evidence_documents)


def get_get_evidence_bundle_service(
    evidence_bundles: EvidenceBundleRepositoryDep,
) -> GetEvidenceBundle:
    return GetEvidenceBundle(evidence_bundles)


def get_get_explanation_packet_service(
    explanations: ExplanationRepositoryDep,
) -> GetExplanationPacket:
    return GetExplanationPacket(explanations)


def get_get_human_review_packet_service(
    human_review_packets: HumanReviewPacketRepositoryDep,
    analyst_outputs: AnalystOutputRepositoryDep,
    verification_results: VerificationResultRepositoryDep,
    reviews: ReviewRepositoryDep,
) -> GetHumanReviewPacket:
    return GetHumanReviewPacket(
        human_review_packets, analyst_outputs, verification_results, reviews
    )


def get_get_retrieval_evaluation_result_service(
    retrieval_evaluation_results: RetrievalEvaluationRepositoryDep,
) -> GetRetrievalEvaluationResult:
    return GetRetrievalEvaluationResult(retrieval_evaluation_results)


ListEvidenceDocumentsServiceDep = Annotated[
    ListEvidenceDocuments, Depends(get_list_evidence_documents_service)
]
GetEvidenceBundleServiceDep = Annotated[
    GetEvidenceBundle, Depends(get_get_evidence_bundle_service)
]
GetExplanationPacketServiceDep = Annotated[
    GetExplanationPacket, Depends(get_get_explanation_packet_service)
]
GetHumanReviewPacketServiceDep = Annotated[
    GetHumanReviewPacket, Depends(get_get_human_review_packet_service)
]
GetRetrievalEvaluationResultServiceDep = Annotated[
    GetRetrievalEvaluationResult, Depends(get_get_retrieval_evaluation_result_service)
]
