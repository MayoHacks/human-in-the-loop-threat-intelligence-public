# Architecture

This document describes the backend module layout introduced in Phase 2 (the
first working vertical slice). See the [ADRs](adr/) for the reasoning behind
individual decisions, [`roadmap.md`](roadmap.md) for what each phase covers,
and [`safety-and-scope.md`](safety-and-scope.md) for the constraints every
module must respect.

## Module map

```
backend/app/
├── schemas/        Phase 1 -- frozen pydantic domain models (Assessment,
│                    HumanReview, AuditEvent, Provenance, ...)
├── scoring/         Phase 2 -- deterministic rule-based risk scoring
│   ├── interfaces.py   RiskModel Protocol (ADR-0003)
│   ├── ruleset.py       RiskRuleset: versioned, configurable weights/thresholds
│   └── rules.py          compute_assessment() pure function + RuleBasedRiskModel
├── review/          Phase 2 -- human-review state machine
│   ├── errors.py         Domain errors for invalid transitions
│   └── workflow.py       current_disposition/is_finalized/start_review/submit_review
├── audit/           Phase 2 -- append-only audit trail
│   ├── log.py             AuditLog (frozen, tuple-backed, append-only by construction)
│   └── service.py         record_event() + 7 named per-event-type wrappers
├── orchestration/   Phase 2 -- composes scoring + review + audit
│   ├── results.py         Frozen result objects returned by each pipeline step
│   └── pipeline.py        create_assessment/submit_for_review/begin_review/review_assessment
├── clock.py         Phase 3A -- Clock Protocol, SystemClock, FixedClock
├── config.py        Phase 3B -- REPOSITORY_BACKEND / DATABASE_URL env reading
├── features/        Phase 4A -- deterministic, versioned feature extraction
│   ├── feature_set.py    FeatureSetDefinition (frozen, versioned; mirrors RiskRuleset)
│   ├── registry.py       resolve_feature_set() / UnknownFeatureSetVersionError
│   └── extraction.py     FeatureVector + extract_features() (pure; leakage-denylisted)
├── labeling/        Phase 4A -- ground-truth label derivation from synthetic scenario truth
│   ├── label_set.py      LabelDefinition (frozen, versioned), SeverityClass
│   ├── registry.py       resolve_label_definition() / UnknownLabelDefinitionVersionError
│   └── labels.py          LabelResult + compute_label() (pure; never reads Assessment)
├── evaluation/      Phase 4A -- model-independent evaluation foundation (ADR-0011)
│   ├── predictor.py       PredictorInput/PredictionResult/Predictor Protocol (label-blind)
│   ├── cases.py            EvaluationCase (input + label; never passed to a Predictor)
│   ├── baseline.py          RuleBasedPredictorAdapter (wraps the existing RiskModel)
│   ├── dataset.py            DatasetManifest + build_dataset_snapshot() (checksummed)
│   ├── splitting.py           SplitConfig/SplitName + split_dataset() (temporal, leakage-safe)
│   ├── metrics.py               MetricsReport + compute_metrics() (stdlib-only; no NumPy)
│   ├── benchmark.py               BenchmarkRunner (pure; zero repository dependency)
│   └── warnings.py                 EvaluationWarning
├── training/        Phase 4B -- trained-model domain logic (ADR-0012); the only
│   │                  package permitted to import scikit-learn/numpy
│   ├── contract.py        AlgorithmId (one member: logistic_regression), TrainingConfig,
│   │                        HyperparameterGrid/Candidate, Calibration/Threshold/
│   │                        AbstentionConfig -- all frozen, registered by version
│   ├── validation_subsplit.py  SubsplitName + split_validation_subsets() (deterministic,
│   │                             partitions Phase 4A's own VALIDATION split only)
│   ├── preprocessing.py    PreprocessingSpec/FeatureStat + fit/apply_preprocessing()
│   │                         (fit on TRAIN only; extra="forbid" -- also the artifact's
│   │                         own strict validation schema, see artifact.py)
│   ├── hyperparameters.py  fit_logistic_regression()/select_hyperparameters() (grid
│   │                         search on validation_tune; no k-fold)
│   ├── calibration.py      fit_calibration()/apply_calibration() (sigmoid-only, on
│   │                         validation_calibration; documented no-calibration fallback)
│   ├── threshold.py        select_threshold() (on validation_policy; deterministic
│   │                         tie-break)
│   ├── abstention.py       evaluate_abstention() (five bounded, deterministic checks;
│   │                         union-of-reasons, never a learned OOD model)
│   ├── artifact.py         ARTIFACT_SCHEMA_NAME/VERSION, ArtifactPayload (the single
│   │                         allowlisted, extra="forbid" schema), build/serialize/
│   │                         decode/validate_artifact_payload -- stdlib json only,
│   │                         never pickle/joblib/cloudpickle
│   ├── predictor_adapter.py  TrainedModelPredictorAdapter (satisfies the unmodified
│   │                           evaluation.predictor.Predictor Protocol exactly)
│   ├── registry.py         resolve_training_config()/resolve_hyperparameter_grid()
│   └── _math.py             dot()/sigmoid() (no NumPy dependency for these)
├── repositories/    Phase 3A -- async repository Protocols (contracts only)
│   ├── interfaces.py    Six aggregate Protocols
│   ├── errors.py        RecordNotFoundError / DuplicateIdentifierError
│   ├── bundle.py        Phase 3B -- RepositoryBundle Protocol (structural seam
│   │                      shared by the in-memory and Postgres bundles)
│   ├── evaluation_interfaces.py  Phase 4A -- four evaluation-record Protocols
│   ├── evaluation_records.py     Phase 4A -- BenchmarkRunRecord/MetricResultRecord/PredictionRecord
│   ├── evaluation_bundle.py      Phase 4A -- EvaluationRepositoryBundle Protocol
│   │                      (a deliberate SIBLING to bundle.py, never merged into it -- see ADR-0011)
│   ├── artifact_store.py         Phase 4B -- ArtifactStore Protocol (write/read/discard;
│   │                               never a caller-supplied path)
│   ├── training_interfaces.py    Phase 4B -- six training/model-governance Protocols,
│   │                               including ModelManifestRepository's single atomic
│   │                               lifecycle-transition write path (ADR-0012)
│   ├── training_records.py       Phase 4B -- TrainingRunRecord/ModelManifestRecord/
│   │                               ModelLifecycleEvent/Projection/ModelCard, etc.
│   └── training_bundle.py        Phase 4B -- TrainingRepositoryBundle Protocol (sibling)
├── adapters/        Phase 3A -- in-memory implementations of those Protocols
│   ├── memory.py        InMemoryRepositoryBundle (no singleton)
│   ├── memory_evaluation.py  Phase 4A -- InMemoryEvaluationRepositoryBundle (sibling)
│   ├── memory_training.py    Phase 4B -- InMemoryTrainingRepositoryBundle (sibling;
│   │                            test/dev only)
│   ├── memory_artifact_store.py    Phase 4B -- InMemoryArtifactStore (test/dev only --
│   │                                 never wired as the default runtime store)
│   ├── filesystem_artifact_store.py  Phase 4B -- FilesystemArtifactStore (the default
│   │                                   runtime ArtifactStore; atomic writes, path
│   │                                   confinement, see ADR-0012/model-governance.md)
│   └── postgres/        Phase 3B -- PostgreSQL implementations
│       ├── mappers.py       row <-> frozen Pydantic domain model conversions
│       ├── repositories.py  six Postgres*Repository classes
│       ├── unit_of_work.py  PostgresUnitOfWork + PostgresRepositoryBundle
│       ├── errors.py        maps asyncpg/SQLAlchemy exceptions -> RepositoryError
│       ├── evaluation_mappers.py       Phase 4A -- evaluation row <-> domain conversions
│       ├── evaluation_repositories.py  Phase 4A -- four Postgres*Repository classes
│       ├── evaluation_unit_of_work.py  Phase 4A -- EvaluationPostgresUnitOfWork (sibling;
│       │                                  reuses the same session factory, no second engine)
│       ├── training_mappers.py         Phase 4B -- training row <-> domain conversions
│       ├── training_repositories.py    Phase 4B -- six Postgres*Repository classes,
│       │                                  including the atomic lifecycle-transition UPDATE
│       │                                  (translates the DB partial-unique-index
│       │                                  violation into ApprovedModelConflictError)
│       └── training_unit_of_work.py    Phase 4B -- TrainingPostgresUnitOfWork (sibling;
│                                          reuses the same session factory, no second engine)
├── db/              Phase 3B -- SQLAlchemy engine/session and table metadata
│   ├── engine.py         create_async_engine / async_sessionmaker factory
│   ├── models.py         SQLAlchemy Core Table defs (not the domain models)
│   ├── evaluation_models.py  Phase 4A -- four evaluation tables, sharing models.py's
│   │                          metadata (dataset_manifests, benchmark_runs, metric_results,
│   │                          predictions); real FKs among them, a deliberate new precedent
│   │                          over the FK-less existing six -- see that module's docstring
│   └── training_models.py    Phase 4B -- six training/model-governance tables
│                              (training_runs, model_manifests, model_artifacts,
│                              calibration_results, model_lifecycle_events,
│                              hyperparameter_trials); model_manifests carries the
│                              partial unique index enforcing the single-
│                              approved-model-per-contract invariant
├── services/        Phase 3A -- async application use cases
│   ├── commands.py      Frozen application-command inputs
│   ├── ingestion.py     Synthetic-data attestation gate + ingest use cases
│   ├── assessments.py   Create/Get/List assessments, GetObservedEvent
│   ├── reviews.py       Submit/Start/Complete review, ListReviews
│   ├── errors.py        SyntheticDataViolationError
│   ├── evaluation.py    Phase 4A -- BuildDatasetSnapshot, RunBenchmark (atomic evaluation-
│   │                      table writes + one AuditEvent), GetDatasetManifest, GetBenchmarkRun,
│   │                      ListBenchmarkRuns
│   ├── training.py      Phase 4B -- StartTrainingRun, EvaluateTrainedModel,
│   │                      MarkModelCandidate/RequestModelApproval/RejectModel/RetireModel,
│   │                      Get/ListTrainingRuns, Get/ListModelManifests (ADR-0012)
│   ├── training_commands.py  Phase 4B -- frozen command inputs for the above
│   ├── training_errors.py    Phase 4B -- service-layer typed errors (lifecycle,
│   │                           artifact-verification, inference-specific)
│   ├── artifact_loader.py    Phase 4B -- TrustedArtifactLoader (the only load path;
│   │                           checksum + schema + manifest-agreement verification,
│   │                           never a caller-supplied path)
│   └── inference.py          Phase 4B -- RunTrustedModelInference (dataset-snapshot +
│                               scenario id only; requires APPROVED_FOR_SYNTHETIC_EVALUATION;
│                               no lifecycle/assessment mutation)
├── bootstrap/       Phase 3A -- opt-in local demo seeding (never automatic)
├── api/             Phase 3A -- HTTP transport
│   ├── app.py           create_app() factory (Phase 4A: additive evaluation_repositories
│   │                      wiring, reusing the same Postgres session factory; Phase 4B:
│   │                      additive training_repositories wiring plus a third, independent
│   │                      artifact_store axis, defaulting to FilesystemArtifactStore)
│   └── v1/
│       ├── deps.py      Request-scoped dependency providers (Phase 4A: additive
│       │                  evaluation bundle/service accessors; Phase 4B: additive
│       │                  training bundle/artifact-store/inference-service accessors)
│       ├── errors.py    Domain error -> HTTP error envelope (Phase 4B: adds the
│       │                  trusted-inference/artifact-integrity error family)
│       ├── schemas/     Request/response DTOs (no domain models; Phase 4A: evaluation.py,
│       │                  GET-only, every response carries a mandatory disclosure field;
│       │                  Phase 4B: models.py/training_runs.py, GET-only, plus
│       │                  inference.py for the one bounded POST endpoint)
│       ├── mappers/     Explicit DTO <-> domain mapping (Phase 4A: evaluation.py;
│       │                  Phase 4B: models.py/training_runs.py/inference.py)
│       └── routes/      Routers (no business logic; Phase 4A: evaluation.py, GET-only --
│                          benchmark runs are triggered out-of-band, never via HTTP; Phase
│                          4B: training_runs.py, GET-only; models.py, GET-only except the
│                          one approved POST /models/{model_id}/inference route -- every
│                          other model-governance action stays CLI-only, see scripts/)
└── errors.py         Shared DomainError base

backend/scripts/       Phase 4B -- the project's first CLI (ADR-0012 Section T): bounded
                          stdlib argparse only. train_model.py/evaluate_model.py (durable,
                          FilesystemArtifactStore-backed) and every lifecycle-mutating
                          action (mark_model_candidate.py/approve_model.py/reject_model.py/
                          retire_model.py) plus read-only lookups. No script accepts a file
                          path, import string, shell command, or free-form config dict.

                          Phase 5A (ADR-0013, Task 5A-5) adds nine more scripts, sharing
                          this same _shared.py convention: generate_evidence_corpus.py,
                          run_retrieval.py, build_explanation_packet.py,
                          build_review_packet.py, run_retrieval_benchmark.py
                          (state-changing -- the first CLI entry points over the Task
                          5A-2A/5A-3/5A-4A/5A-4B services, which had none of their own
                          until this task); get_evidence_bundle.py,
                          get_explanation_packet.py, get_review_packet.py,
                          list_evidence_documents.py (read-only).
```

Phase 5A (ADR-0013) adds a sibling module set beside `evaluation/`/`training/`,
never imported by either:

```
backend/app/
├── retrieval/                Phase 5A -- pure query construction (query.py),
│   │                            normalization/tokenization (normalization.py),
│   │                            deterministic chunking (chunking.py), the Retriever
│   │                            Protocol (interfaces.py), and its sole implementation,
│   │                            the dependency-free BM25-style lexical ranker
│   │                            (lexical.py). Zero app.services imports; the only
│   │                            app.repositories imports anywhere in this package are
│   │                            lexical.py's own constructor-injected
│   │                            EvidenceChunkRepository/EvidenceDocumentRepository
│   │                            Protocol types (see that module's docstring for why),
│   │                            never any other I/O.
├── retrieval_evaluation/     Task 5A-5 -- pure retrieval-evaluation computation:
│   │                            ground_truth.py (joins ranked results against
│   │                            RetrievalGroundTruthLabel), metrics.py (Recall@K,
│   │                            Precision@K, MRR, nDCG, relevant-evidence coverage,
│   │                            contradicting-evidence recall, citation precision/
│   │                            recall, unsupported-claim count, evidence-source
│   │                            diversity, retrieval latency), benchmark.py
│   │                            (orchestration). Zero app.services/app.repositories
│   │                            imports, mirroring app.evaluation.metrics's own
│   │                            MetricValue XOR-undefined-reason convention.
├── explanation/               Task 5A-4A -- logistic_explainer.py/rules_explainer.py/
│   │                            packet.py (pure assembly; zero app.services imports).
├── claims/                    Task 5A-4B -- templates.py/citation.py/review_packet.py
│   │                            (deterministic, rule-based claim/citation construction).
├── schemas/
│   ├── evidence_corpus.py     Task 5A-1 -- EvidenceDocument/EvidenceChunk/
│   │                            EvidenceCorpusManifest (a new, separate concept from
│   │                            the Phase 2 EvidenceItem).
│   ├── retrieval_evaluation.py Task 5A-1/5A-5 -- RetrievalGroundTruthLabel
│   │                            (kept out of retrieval interfaces; Phase 14
│   │                            review F3 found field-name-only isolation:
│   │                            stance is retrievable and appears in ranked
│   │                            classifications/review packets; F4 found the
│   │                            labels do not measure retrieval quality) and
│   │                            RetrievalEvaluationResult
│   │                            (Task 5A-5's own, checksum-free domain contract).
│   ├── metadata_visibility.py Task 5A-1 -- the field-name-visibility registry and
│   │                            EVALUATION_ONLY_FIELD_NAMES denylist used by the
│   │                            five-layer evaluation-truth-isolation test.
│   ├── retrieval.py           Task 5A-2B -- RetrievalConfiguration/
│   │                            RetrievalFilterSpecification/RetrievalRun/
│   │                            RankedEvidenceItem/EvidenceBundle.
│   ├── explanation.py         Task 5A-4A -- ExplanationPacket/FeatureContribution/
│   │                            RuleExplanationComponent.
│   └── claims.py              Task 5A-4B -- AnalysisClaim/EvidenceCitation/
│                                 ClaimEvidenceLink/HumanReviewPacket.
├── repositories/
│   ├── retrieval_interfaces.py  Widened incrementally across every Phase 5A
│   │                              persistence task -- Task 5A-2A's three corpus
│   │                              Protocols, Task 5A-2B's four retrieval-run/
│   │                              bundle Protocols, Task 5A-4A's ExplanationRepository,
│   │                              Task 5A-4B's Claim/Citation/HumanReviewPacket
│   │                              Protocols, Task 5A-5's RetrievalEvaluationRepository/
│   │                              RetrievalGroundTruthRepository (the last one never
│   │                              injected into the retrieval/query-path services).
│   └── retrieval_bundle.py      RetrievalRepositoryBundle Protocol (sibling to
│                                   RepositoryBundle/EvaluationRepositoryBundle/
│                                   TrainingRepositoryBundle).
├── adapters/
│   ├── memory_retrieval.py            In-memory adapters for every Phase 5A repository.
│   └── postgres/
│       ├── retrieval_mappers.py       Row <-> domain conversions plus every Phase 5A
│       │                                checksum algorithm (recompute_content_checksum/
│       │                                recompute_bundle_checksum/
│       │                                recompute_explanation_checksum/
│       │                                recompute_human_review_packet_checksum -- Task
│       │                                5A-5's own two tables carry no checksum, Decision
│       │                                5, so no fifth recompute_* function exists).
│       ├── retrieval_repositories.py  Postgres*Repository classes for every Phase 5A table.
│       └── retrieval_unit_of_work.py  RetrievalPostgresUnitOfWork (sibling; reuses the
│                                         same session factory create_app already built).
├── db/
│   ├── evidence_corpus_models.py       Task 5A-2A -- evidence_corpus_manifests/
│   │                                      evidence_documents/evidence_chunks.
│   ├── retrieval_run_models.py         Task 5A-2B -- retrieval_configs/retrieval_runs/
│   │                                      retrieval_results/evidence_bundles.
│   ├── explanation_models.py           Task 5A-4A -- explanation_runs/
│   │                                      feature_contribution_records/
│   │                                      rule_explanation_components.
│   ├── claims_models.py                Task 5A-4B -- claims/citations/
│   │                                      claim_evidence_links/human_review_packets.
│   └── retrieval_evaluation_models.py  Task 5A-5 -- retrieval_evaluation_results/
│                                          retrieval_ground_truth_labels (checksum-free
│                                          by design, Decision 5).
├── services/
│   ├── evidence_corpus.py       RegisterEvidenceCorpus, ListEvidenceDocuments (5A-5).
│   ├── retrieval.py             RetrieveEvidenceForScenario (non-persisting query),
│   │                              CreateEvidenceBundleForScenario (state-changing
│   │                              command), GetEvidenceBundle (5A-5).
│   ├── explanation.py           ExplainTrustedPrediction, ExplainDeterministicAssessment,
│   │                              GetExplanationPacket (5A-5).
│   ├── review_packet.py         BuildHumanReviewPacket, GetHumanReviewPacket (5A-5).
│   └── retrieval_evaluation.py  Task 5A-5 -- RunRetrievalBenchmark (state-changing,
│                                   audited; calls the non-persisting
│                                   RetrieveEvidenceForScenario, never
│                                   CreateEvidenceBundleForScenario, and creates no new
│                                   retrieval_runs/evidence_bundles row of its own),
│                                   GetRetrievalEvaluationResult (read-only).
└── api/v1/routes/
    ├── evidence.py               Task 5A-5 -- GET-only, list evidence documents for a corpus.
    ├── evidence_bundles.py       Task 5A-5 -- GET-only, one bundle by id.
    ├── explanations.py           Task 5A-5 -- GET-only, one explanation packet by id.
    ├── review_packets.py         Task 5A-5 -- GET-only, one human-review packet by id.
    └── retrieval_evaluation.py   Task 5A-5 -- GET-only, results for one benchmark run.
```

Every Phase 5A HTTP route above is read-only end to end (decision W.5): no
route triggers retrieval, builds a bundle, generates an explanation, builds a
review packet, or runs a retrieval-evaluation benchmark -- those stay
CLI-only. `RetrievalGroundTruthRepository` is never constructor-injected into
`RegisterEvidenceCorpus`, `RetrieveEvidenceForScenario`, or
`CreateEvidenceBundleForScenario` -- only into `RunRetrievalBenchmark`, the
one service authorized to read retrieval-evaluation ground truth.

**Reproduction command sequence (Task 5A-5, mirrors Phase 4A/4B's own CLI
reproduction pattern):**

```bash
cd backend
python -m scripts.generate_evidence_corpus --seed 7 --scenario-count 20
# -> prints dataset_snapshot_id, manifest_id, document/chunk/ground-truth counts

python -m scripts.run_retrieval --dataset-snapshot-id <dataset_snapshot_id> \
    --scenario-id <scenario_id>
# -> prints bundle_id, retrieval_run_id, retrieval_configuration_id

python -m scripts.run_retrieval_benchmark --dataset-snapshot-id <dataset_snapshot_id> \
    --scenario-id <scenario_id> --retrieval-configuration-id <retrieval_configuration_id>
# -> prints the flattened RetrievalEvaluationResult rows for that run
```

Identical `--seed`/`--scenario-count` always regenerates the identical
scenario set and evidence corpus (Task 5A-1's determinism guarantee);
retrieval latency is the one metric explicitly excluded from this
reproducibility guarantee (best-effort, environment-dependent, plan
section K).

Phase 4A (ADR-0011) extends, without altering, the acyclic dependency direction
above: `schemas -> {scoring, review, audit, features, labeling} ->
{orchestration, evaluation} -> services -> api`. `evaluation/benchmark.py` has
zero import from `db`/`repositories`/`adapters`/`services` -- persistence of a
benchmark run is entirely `services/evaluation.py`'s responsibility, mirroring
how `orchestration/pipeline.py` stays pure while `services/assessments.py`
does the persisting. See [`evaluation.md`](evaluation.md) for the full
practitioner-facing reference.

`synthetic_data/generators/` (Phase 1) remains the only data source in this
phase -- there is no ingestion module yet. `Scenario` (the generator's output
bundle) is a source of realistic *inputs* for scoring, never the lifecycle
vehicle itself: `scenario.assessment` is the generator's own randomly-sampled
placeholder and is never fed through `review`/`audit`.

Phase 4B (ADR-0012) extends the dependency direction one step further:
`schemas -> {scoring, review, audit, features, labeling} -> {orchestration,
evaluation, training} -> services -> api`. `app/training/` sits beside
`app/evaluation/` and is never imported by it -- the only package permitted
to import `scikit-learn`/`numpy`. Persistence
(`training_interfaces.py`/`training_records.py`/`training_bundle.py`,
`memory_training.py`, `postgres/training_*.py`, `db/training_models.py`) is
a **sibling** bundle to Phase 4A's evaluation bundle, for the same reason
Phase 4A gave for its own: training/lifecycle actions are triggered
out-of-band (CLI), not per-HTTP-request, so keeping every existing bundle's
blast radius at zero matters more than sharing a bundle abstraction.
Durable artifact storage (`filesystem_artifact_store.py`) is a **third,
independent axis** from repository-backend selection -- `app.state
.artifact_store` is wired the same way regardless of whether the
in-memory or PostgreSQL repository backend is active. See
[`model-governance.md`](model-governance.md) for the full
practitioner-facing reference on training, calibration, lifecycle
governance, the artifact trust boundary, and the CLI/API surfaces.

Phase 5A (ADR-0013) extends the dependency direction with a new, parallel
retrieval branch: `schemas -> {scoring, review, audit, features, labeling}
-> retrieval -> {retrieval_evaluation, explanation, claims} ->
{orchestration, evaluation, training} -> services -> api`. `app/retrieval/`,
`app/retrieval_evaluation/`, `app/explanation/`, and `app/claims/` are all
pure, stdlib-only packages with zero `app.services` imports (each verified
by its own architecture-boundary test). `app/retrieval_evaluation/` and
`app/claims/` additionally carry zero `app.repositories` imports;
`app/retrieval/` and `app/explanation/` each carry exactly one narrow,
documented exception -- `retrieval/lexical.py`'s constructor-injected
`EvidenceChunkRepository`/`EvidenceDocumentRepository` Protocol types and
`explanation/packet.py`'s `ExplanationAggregateError` -- both verified by
their own boundary test to never widen beyond that named exception. Every
I/O-performing composition (repository reads/writes, checksum computation,
audit-event append) lives exclusively in `app/services/{evidence_corpus,
retrieval,explanation,review_packet,retrieval_evaluation}.py`, mirroring how
`orchestration/pipeline.py` stays pure while `services/assessments.py` does
the persisting. Phase 5A introduces a new, separate, retrievable fictional
evidence corpus (`EvidenceDocument`/`EvidenceChunk`/`EvidenceCorpusManifest`)
distinct from the existing Phase 2 `EvidenceItem`, together with structurally
isolated retrieval-evaluation ground truth (`RetrievalGroundTruthLabel`) that
only `RunRetrievalBenchmark` (Task 5A-5) may read -- enforced at five layers
(schema, persistence query-shape, bundle construction, claim/citation/packet
construction, and every new read-only HTTP DTO), each with its own
independently named test. Persistence
(`retrieval_interfaces.py`/`retrieval_bundle.py`, `memory_retrieval.py`,
`postgres/retrieval_*.py`, `db/{evidence_corpus,retrieval_run,explanation,
claims,retrieval_evaluation}_models.py`) is a **sibling** bundle to Phase
4A's evaluation bundle and Phase 4B's training bundle, for the same
out-of-band-trigger reason both of those phases already gave. Task 5A-5
closed out the phase: retrieval-evaluation metrics, nine CLI scripts (the
first CLI entry points for every previously CLI-less Task
5A-2A/5A-3/5A-4A/5A-4B service), and five read-only HTTP routes -- see the
module tree above for the full breakdown and the reproduction command
sequence.

## Phase 6: constrained agentic analyst and deterministic verification

Phase 6 (ADR-0014) adds exactly one LLM-backed reasoning step, gated by
exactly one deterministic verifier, over Phase 5A's already-trusted
`HumanReviewPacket`/`AnalysisClaim`/`EvidenceCitation` records:

```
backend/app/
├── analyst/                   Phase 6 -- pure/adapter modules, zero
│   │                            app.repositories imports except where noted
│   ├── interfaces.py          Task 6A -- AnalystModelProvider Protocol
│   │                            (async, provider-independent, credential-
│   │                            optional) and the AnalystGenerationRequest/
│   │                            AnalystGenerationResult DTOs
│   ├── context_builder.py     Task 6B -- pure function assembling a bounded
│   │                            AnalystGenerationRequest from an
│   │                            already-fetched HumanReviewPacket/claims/
│   │                            citations/links tuple, in ADR-0014 D10's
│   │                            fixed priority order; no repository/service
│   │                            import
│   ├── prompts.py             Task 6B -- AnalystPromptTemplate registry;
│   │                            checked-in, hand-authored templates under
│   │                            backend/app/analyst/prompts/, verified
│   │                            against a registered checksum per
│   │                            prompt_id/prompt_version
│   ├── verifier.py            Task 6C -- GroundingVerifier.verify(), a pure
│   │                            function (no I/O, no model call, no
│   │                            randomness) implementing all nineteen
│   │                            VerificationCheckId checks; see below
│   ├── entity_vocabulary.py   Task 6C -- deterministic trusted-vocabulary
│   │                            construction/matching for
│   │                            ENTITY_VOCABULARY_CONSISTENCY
│   ├── diagnostics.py         Task 6C/6E -- the sole permitted builder of
│   │                            diagnostic_excerpt/failure_detail text, from
│   │                            a fixed template registry with bounded
│   │                            substitution values -- never raw provider/
│   │                            exception content
│   ├── schema_registry.py     Task 6C -- registered, currently-supported
│   │                            AnalystOutput schema_version set
│   ├── agent.py               Task 6E -- AnalystAgent, the five-stage
│   │                            in-memory orchestration (mint attempt id +
│   │                            build context; construct/validate the
│   │                            configured provider; call it; hydrate
│   │                            AnalystOutput; run GroundingVerifier);
│   │                            performs no persistence and appends no
│   │                            audit event itself
│   ├── errors.py               Typed AnalystProviderError subtypes /
│   │                            FailureCategory-aligned exceptions
│   └── providers/
│       ├── deterministic_template.py  Task 6A -- DeterministicTemplateAnalystProvider
│       │                                (provider_id="deterministic"), the
│       │                                permanent, credential-free default;
│       │                                no network, no randomness
│       └── anthropic.py               Task 6F -- AnthropicAnalystProvider
│                                        (provider_id="anthropic"), optional;
│                                        the only module in this repository
│                                        that imports the anthropic SDK
├── schemas/
│   └── analyst.py             Task 6A -- AnalystOutput/AnalystNarrativeSegment/
│                                GenerationAttempt/VerificationResult/
│                                VerificationCheckResult and their enums
│                                (AttemptStatus, FailureCategory,
│                                VerificationCheckId, VerificationStatus)
├── repositories/
│   ├── analyst_interfaces.py  Task 6D -- GenerationAttempt/AnalystOutput/
│   │                            VerificationResult repository Protocols
│   └── analyst_bundle.py      Task 6D -- AnalystRepositoryBundle Protocol
│                                (sibling to RepositoryBundle/
│                                EvaluationRepositoryBundle/
│                                TrainingRepositoryBundle/
│                                RetrievalRepositoryBundle)
├── adapters/
│   ├── memory_analyst.py      Task 6D -- in-memory AnalystRepositoryBundle
│   └── postgres/
│       ├── analyst_mappers.py       Task 6D -- row <-> domain conversions
│       ├── analyst_repositories.py  Task 6D -- Postgres*Repository classes
│       └── analyst_unit_of_work.py  Task 6D -- AnalystPostgresUnitOfWork
│                                      (sibling; reuses the same session
│                                      factory, no second engine)
├── db/
│   └── analyst_models.py      Task 6D -- generation_attempts/analyst_outputs/
│                                analyst_narrative_segments/verification_results/
│                                verification_checks; generation_attempts/
│                                verification_results carry database-level
│                                append-only triggers (BEFORE UPDATE OR
│                                DELETE / BEFORE TRUNCATE), mirroring the
│                                audit-immutability migration pattern
│                                (ADR-0010)
├── services/
│   └── analyst.py             Task 6E -- GenerateAnalystNarrative
│                                (persists AnalystAgent's in-memory result
│                                through AnalystRepositoryBundle in one
│                                transaction, then appends audit events),
│                                GetAnalystOutput/GetVerificationResult/
│                                ListGenerationAttempts (read-only)
└── api/v1/routes/
    └── analyst.py              Task 6E -- GET-only: no route creates,
                                   updates, or deletes state; narrative
                                   generation stays CLI-only
```

`backend/scripts/generate_analyst_narrative.py` (state-changing) and
`backend/scripts/get_analyst_output.py` (read-only) are Phase 6's CLI entry
points, mirroring Phase 5A's `_shared.py` convention. `app/analyst/` sits
beside `app/explanation/`, `app/claims/`, and `app/retrieval/` as a new
sibling package family, never imported by `app.evaluation`/`app.training`/
`app.retrieval`, extending the acyclic dependency direction ADR-0009/0011/
0012/0013 already established.

### Task ownership boundaries

| Task | Owns | Does not own |
|---|---|---|
| 6A | Provider interface, generation contracts, environment configuration, `AnalystOutput`/`GenerationAttempt` schemas | Prompt content, verification logic, persistence, orchestration |
| 6B | Context/prompt construction (`context_builder.py`, `prompts.py`) | Verification, persistence, provider selection |
| 6C | Verification (`verifier.py`, `entity_vocabulary.py`, `schema_registry.py`) | Generation, persistence, human-facing composition |
| 6D | Persistence (`db/analyst_models.py`, `repositories/analyst_*.py`, `adapters/memory_analyst.py`, `adapters/postgres/analyst_*.py`) | Orchestration, verification logic, provider behavior |
| 6E | Workflow orchestration (`agent.py`, `services/analyst.py`, the API/CLI surfaces, the fail-closed composition gate in `services/review_packet.py`) | Provider internals, verification-check definitions |
| 6F | The optional Anthropic adapter (`providers/anthropic.py`) only | Core architecture — no other module imports the `anthropic` SDK, and no core domain type depends on an Anthropic-native shape |

### GroundingVerifier

`GroundingVerifier.verify(output, packet_bundle) -> VerificationResult`
(`backend/app/analyst/verifier.py`) implements exactly nineteen
machine-checkable invariants. It is:

- **deterministic and pure** — no I/O, no model call, no randomness, no
  wall-clock read;
- **inspectable** — every check has a named `check_id` and a `detail`
  string, always populated, pass or fail;
- **not an LLM verifier** — no generative model, no semantic-similarity
  scoring, no open-ended reasoning;
- free of **network access**, **filesystem I/O**, and **database I/O**
  during verification — it consumes only the already-fetched,
  already-trusted `AnalystOutput`/`HumanReviewPacket`/claims/citations/
  `EvidenceBundle` the caller passes in;
- **non-repairing** — it never modifies, truncates, or "fixes" the output
  it inspects, only classifies it;
- **not a grant of human approval** — a `PASSED`/
  `PASSED_WITH_UNVERIFIED_PROPERTIES` verification result makes an output
  *eligible* for default human-facing composition; it is never itself a
  human decision.

`GroundingVerifier` does **not** prove universal factual truth, semantic
correctness, exhaustive real-world-entity absence, or operational
validity. In particular, `ENTITY_VOCABULARY_CONSISTENCY` proves only that
capitalization-heuristic-detected candidate entity references are
consistent with the packet's own trusted vocabulary — it is not a named-
entity recognizer and does not detect novel lowercase or paraphrased
entities — and `UNSUPPORTED_CLAIM_DETECTION` is permanently marked
`is_deterministically_checkable=False`, which is why `overall_status` can
resolve to `PASSED_WITH_UNVERIFIED_PROPERTIES` but never a plain `PASSED`
under the current check set. See ADR-0014 D8 for each check's exact
mechanism and documented limitations.

### Human-facing fail-closed composition

`GetHumanReviewPacket` (`backend/app/services/review_packet.py`)
distinguishes four separate states, never collapsed into one another:

1. **No analyst artifact** — no `AnalystOutput` has been generated for this
   packet yet (`AnalystCompositionAvailability.NOT_GENERATED`).
2. **Analyst artifact exists but is not eligible for default composition**
   — an `AnalystOutput`/`VerificationResult` pair exists, but
   `VerificationResult.overall_status` is not on the default-composition
   allowlist (`AnalystCompositionAvailability.AGENT_NARRATIVE_UNAVAILABLE`).
   This is a *service-layer* gate — it never touches the underlying
   persisted rows, which remain fully retrievable, unchanged, through
   `GetAnalystOutput`/`GetVerificationResult`/`ListGenerationAttempts`.
3. **Analyst artifact is verification-eligible for default composition**
   — `overall_status` is `PASSED` or `PASSED_WITH_UNVERIFIED_PROPERTIES`
   (`AnalystCompositionAvailability.AVAILABLE`); the narrative composes
   into the default `HumanReviewPacket` view.
4. **Human approval/disposition** — the existing, unmodified Phase 2
   review workflow (`app.review.workflow`); entirely separate from, and
   never influenced by, verification eligibility.

Eligible machine output (state 3) is **not** equivalent to human-approved
output (state 4). A failed or ineligible verification (state 2) remains
persisted and auditable but is unavailable as ordinary default
`HumanReviewPacket` narrative — every caller sees
`AGENT_NARRATIVE_UNAVAILABLE`, not a silently degraded or partial
narrative.

### Optional Anthropic provider disclosure

`AnthropicAnalystProvider` (`backend/app/analyst/providers/anthropic.py`)
is opt-in only, selected via `ANALYST_PROVIDER=anthropic` — never inferred
from `ANTHROPIC_API_KEY`'s presence alone. `ANTHROPIC_API_KEY` and
`ANALYST_MODEL_ID` are required only when the Anthropic provider is
selected and a live invocation is attempted; neither has a default, and
neither is ever logged or persisted. The `anthropic` package is an
optional `pyproject.toml` extra (`[project.optional-dependencies]`), not a
core dependency, and is imported only inside that one adapter module. A
raw Anthropic SDK response, raw HTTP body, or exception text is never
persisted anywhere — only a normalized, provider-neutral
`AnalystGenerationResult`, or a bounded, template-constructed diagnostic
message (`app/analyst/diagnostics.py`), ever crosses that boundary. There
is no streaming and no persistent conversational memory in the current
implementation; every provider — deterministic or Anthropic — produces
output that must pass the same `GroundingVerifier`, and a failed
verification cannot surface as normal human-facing decision support
regardless of which provider produced it.

## Phase 7: analyst evaluation, benchmarking, and reproducibility

**Implemented.** ADR-0015 (Accepted) defines Phase 7 as a new package,
`backend/app/analyst_evaluation/`, that measures the already-built,
already-trusted Phase 6 pipeline — it introduces no new provider, no new
`GroundingVerifier` check, and no new persisted database table. Its four
modules:

- `cases.py` — deterministic, seeded synthetic evaluation cases
  (`AnalystEvaluationCase`/`AnalystEvaluationCaseSeed`), reusing existing
  Phase 1/5A synthetic generators and `app.claims.*` construction helpers;
  zero `app.services`/`app.repositories`/`app.db` imports (verified by
  `backend/tests/unit/analyst_evaluation/test_architecture_boundary.py`).
  The checked-in core case set (`CASE_SET_ID`/`CASE_SET_VERSION`) covers a
  straightforward supported-claim narrative, an abstention-required case,
  the `REQUIRED_CITATION_PRESENCE` boundary, and a sparse-evidence case.
- `metrics.py` — thirteen pure metric functions over a completed benchmark
  run's collected results: `groundedness_rate`, `unsupported_segment_rate`,
  `verifier_pass_rate`, `verifier_fail_rate`, `verifier_limitation_rate`,
  `abstention_preservation_rate`, `uncertainty_preservation_rate`, and
  `generation_latency_ms_{mean,median,p95}`/
  `token_usage_total_{mean,median,p95}`; same zero-import purity rule,
  reusing `app.evaluation.metrics.MetricValue`'s value/undefined_reason
  convention.
- `benchmark.py` — accepts an already-constructed analyst-agent-shaped
  object via a local structural `Protocol` (never importing `app.analyst`
  at all), runs one case serially at a time, and assembles a versioned
  `AnalystBenchmarkManifest` with a deterministic SHA-256 `result_hash`
  over canonical per-case fields (excludes every minted id, timestamp,
  latency, and token-usage value). Never wires repositories or a provider
  itself — `backend/scripts/run_analyst_benchmark.py` is the one
  composition-root script permitted to import
  `app.repositories`/`app.adapters.memory_*`, and the one named exception
  to the architecture-boundary test prohibiting production code from
  importing `app.analyst_evaluation`.
- `comparison.py` — a pure, provider-neutral function,
  `compare_benchmark_manifests`, over two already-built
  `AnalystBenchmarkManifest` values. Fail-closed: raises
  `IncompatibleBenchmarkComparisonError` before computing any delta if the
  two runs do not share identical case-set/seed/prompt/context-builder/
  verifier provenance, the same case-id set, and the same metric-key set.
  Produces signed per-metric deltas only — no aggregate score, no
  `winner`/`preferred_provider` field anywhere in the output.

`backend/scripts/run_analyst_benchmark.py` is the sole CLI entry point and
composition root: by default it binds
`DeterministicTemplateAnalystProvider` directly (never reading
`ANALYST_PROVIDER`) against purpose-built, evaluation-only stand-in
repositories seeded 1:1 from `build_case_set()`, so the mandatory path
stays credential-free and network-free regardless of environment state.
The optional `--compare-anthropic` flag additionally constructs the real
`AnthropicAnalystProvider` (every `anthropic`-related import confined to
this one CLI branch, verified by an AST-based test), runs the identical
case set through it, and writes a second `AnalystBenchmarkComparison`
artifact; a missing `ANTHROPIC_API_KEY`/`ANALYST_MODEL_ID` is a clean,
typed exit-1 skip that never affects the already-written deterministic
manifest. Both artifacts are written atomically (`os.replace` from a
temp file) to `backend/.artifacts/analyst_evaluation/`, a gitignored
directory — a reproducible research artifact, not a persisted operational
record; no evaluation database table, repository, migration, or
`UnitOfWork` is added.

`backend/tests/integration/test_end_to_end_agentic_workflow.py` (Task 7E)
proves the full, real (non-mocked) pipeline — synthetic scenario
generation, deterministic scoring, real `LexicalRetriever` retrieval,
explanation, claims/citations, `HumanReviewPacket` composition,
`AnalystAgent.generate()` via the deterministic provider, the real
nineteen-check `GroundingVerifier`, and the fail-closed
composition-eligibility read — interoperates end to end, with no network
call, no credential, and no PostgreSQL dependency.

**Evaluation-truth boundary.** Mirroring ADR-0013's
`RetrievalGroundTruthLabel` isolation, evaluation-only truth (a designed
scenario's intended outcome, a case-set label, a benchmark identifier)
belongs only to `app/analyst_evaluation/` and must never reach
`AnalystGenerationRequest`, the rendered prompt, `AnalystAgent`, any
`AnalystModelProvider` implementation, `ContextBuilder`, or any field
`GroundingVerifier` inspects. The evaluation package may *construct*
trusted synthetic pipeline inputs and hand them to `AnalystAgent` exactly
as any other caller would — that is the system under test, not a leak;
what must never happen is an evaluation-only *expected value* flowing the
other direction, into normal pipeline context.

See
[`adr/0015-define-phase-7-analyst-evaluation-benchmarking-and-reproducibility.md`](adr/0015-define-phase-7-analyst-evaluation-benchmarking-and-reproducibility.md)
for the full decision record.

## Phase 8: human-review provenance and authority boundary

**Tasks 8A–8F complete.** Task 8C's standalone scope was absorbed into a
combined Task 8B (schema/service/error/workflow contract widening plus
persistence, delivered together, one migration) — see ADR-0016's
"Decision" section amendment.
ADR-0016 confirms — rather than replaces — the human-authority boundary
this document already described after Phase 6/7: `app.schemas.review
.HumanReview` and `app.review.workflow`, disposing of `Assessment`, remain
the sole authoritative human-decision mechanism for every current and
future composed review artifact, including `HumanReviewPacket`, which
remains read-only with respect to it (Task 5A-4B's architecture-review
correction is unchanged). No `AnalystOutput`, `VerificationResult`,
benchmark/comparison output, or `AnalystModelProvider` implementation —
present or future — may construct a `HumanReview` or imply one.

Phase 8 authorizes exactly these additive changes, none of which alters
`ReviewStatus` semantics, the review state machine, or the
`revised_assessment` MODIFY mechanism:

- `HumanReview.reviewed_packet_id: UUID | None` — an optional provenance
  reference to the `HumanReviewPacket` a reviewer was looking at when they
  decided. Metadata only: never a decision, never a gate on review
  authority, never a mutation of the packet it references. If supplied to
  `CompleteAssessmentReview` without the packet repository injected, the
  operation fails closed rather than silently persisting an unvalidated
  reference (ADR-0016 D7).
- `GetHumanReviewPacket` widened with an optional
  `reviews: ReviewRepository | None = None` parameter and one new,
  separately-callable method, `get_current_review(assessment_id) ->
  HumanReview | None`, resolved fresh at read time from
  `ReviewRepository.list_for_assessment` — closing the gap where a
  decision made after a packet was built is invisible through the
  packet's own frozen, build-time-snapshot `decision`/`reviewer_id`/
  `rationale`/`decided_at` fields. (Corrected during Task 8B: `execute()`'s
  return stays the existing, unchanged 6-tuple — a literal seventh
  positional tuple element would break every one of its several
  fixed-arity call sites, including one integration test that asserts
  `len(result) == 6`. See ADR-0016 D8's amendment note for the full
  correction.)
- `backend/scripts/complete_review.py` — the first CLI entry point for the
  Phase 2 review-write path, which has been HTTP-only since Phase 3A.
- `POST /assessments/{id}/reviews`'s existing request/response DTOs
  widened with the new optional field. **No new mutating HTTP route is
  authorized** — this is legacy-surface compatibility for an endpoint that
  predates the GET-only convention every HTTP surface since Phase 4B has
  followed, not a reversal of or new precedent against that convention.
- One migration (delivered as part of the combined Task 8B, not a
  separate later Task 8C): a nullable `human_reviews.reviewed_packet_id`
  column, FK to `human_review_packets.packet_id`, and an index — the
  first FK a Phase 3A/3B table has held into a later-phase table (never
  the reverse), mirroring the real-FK precedent `db/evaluation_models.py`
  already set over the original six FK-less tables.

**Analyst/verifier non-gating.** Human review authority is never gated by
analyst-narrative generation or verification state — a human may act on an
`Assessment`/`HumanReviewPacket` whether no narrative was ever generated,
generation failed, verification failed, verification returned
`PASSED_WITH_UNVERIFIED_PROPERTIES`, or a verified narrative is available.
`reviewed_packet_id` is optional metadata the human may supply, never a
prerequisite.

**Pre-existing gap, disclosed, not fixed by Phase 8:** `human_reviews`
carries no database-level uniqueness constraint preventing two concurrent
`CompleteAssessmentReview` calls from both observing a non-finalized
`Assessment` and both persisting a terminal `HumanReview` row — a
check-then-insert race that has existed since Phase 3B. Phase 8 does not
introduce, worsen, or fix it; ADR-0016 D13 records it explicitly.

See
[`adr/0016-define-phase-8-human-review-provenance-and-authority-boundary.md`](adr/0016-define-phase-8-human-review-provenance-and-authority-boundary.md)
for the full decision record.

## Phase 9: audit hardening and integrity enforcement

**Tasks 9A–9D complete.** ADR-0017 (Accepted) authorized exactly two
concrete, database-layer additions, both now implemented.

**Task 9B — `human_reviews` database-level append-only enforcement.**
`human_reviews` now carries the same trigger pair already installed on
`audit_events` (ADR-0010), `generation_attempts`/`verification_results`
(ADR-0014 D11), and `model_lifecycle_events` (ADR-0012):
`a7c3f9b1e6d4_human_reviews_immutability.py` installs one PL/pgSQL
function that unconditionally raises, invoked by a `BEFORE UPDATE OR
DELETE FOR EACH ROW` trigger and a `BEFORE TRUNCATE FOR EACH STATEMENT`
trigger. `INSERT` is entirely unaffected; `UPDATE`/`DELETE`/`TRUNCATE` are
rejected while the trigger pair remains installed. No restricted database
role, no `app/services/reviews.py`/`app/review/workflow.py`/`app/schemas/
review.py` change — this task is DB-layer-only and purely additive.

**Task 9C — terminal-review concurrency integrity.** A partial unique
index, `uq_human_reviews_one_terminal_per_assessment`
(`0cc3638bdbaa_human_reviews_terminal_uniqueness.py`), enforces at most
one **terminal** `HumanReview` row (`APPROVED`/`MODIFIED`/`REJECTED`) per
`assessment_id`. `ESCALATED` (and any hypothetical `PENDING` row) is
structurally outside the index's `WHERE` predicate and remains fully
unconstrained by it — repeated `ESCALATED` rows, and an `ESCALATED` row
followed by exactly one terminal row, remain legitimate history. This
closes the concurrent-terminal-review race ADR-0016 D13 disclosed but did
not fix.

**The DB invariant does not replace the application state machine.** The
existing, unmodified `is_finalized()`/`AssessmentAlreadyFinalizedError`
pre-check (`app/review/workflow.py`) remains the authoritative guard for
the ordinary, sequential case — it is unchanged by Task 9C. The partial
unique index is a database-layer, concurrency-only, last-line-of-defense
mechanism for the actual race window that pre-check cannot close on its
own; it does not encode, redesign, or replace the review workflow state
machine. In particular, the index's silence on `ESCALATED` rows makes a
terminal→`ESCALATED` transition legal at the database layer only in the
narrow sense that no unique-index violation would fire for such a row —
it remains illegal at the application layer, unchanged, exactly as it was
before Task 9C.

A conflicting concurrent insert is caught in `PostgresReviewRepository.add`
via constraint-aware translation and raised as
`TerminalReviewConflictError` (`app/repositories/errors.py`), propagated
unchanged through `CompleteAssessmentReview.execute` (never modified by
this task) to a 409 `terminal_review_conflict` API handler
(`app/api/v1/errors.py`) and CLI error-code mapping
(`backend/scripts/_shared.py`), reusing the existing bounded-error-mapping
convention already established for `AssessmentAlreadyFinalizedError` — no
new route and no new CLI flag.

Neither Task 9B nor Task 9C is, or is described as, cryptographic
immutability, tamper-proofing, or non-repudiation; neither authenticates
`reviewer_id`/`actor`, which remain caller-supplied, unauthenticated
strings; and neither defends against a privileged database operator who
first drops or disables the enforcing trigger or index before mutating.
See
[`adr/0017-define-phase-9-audit-hardening-and-integrity-enforcement.md`](adr/0017-define-phase-9-audit-hardening-and-integrity-enforcement.md)
for the full decision record, including the bounded threat model and the
rejection of cryptographic hash-chaining/signatures.

## Phase 10: operator dashboard

**Task 10A (architecture/ADR/trust-boundary decisions) is merged; Task
10B (frontend scaffold, read-only shell, and the CORS implementation
below) is merged; Task 10C (assessment queue and detail views) is
merged; Task 10D (the assessment → review-packet discovery backend
bridge, Task 10D.1, and its own frontend UI composition) is merged to
`main` via PR #16; Task 10E.1–10E.2 (the ADR-0018 mutation-trust-boundary
re-confirmation and CORS methods widening described further below),
Task 10E.3–10E.4 (the approved-mutation frontend API helper and its
architecture-boundary test, described further below), Task 10E.5 (the
`HumanReviewActionForm` two-phase edit→confirm review action surface,
wired into `AssessmentDetailPage`'s Human Review section, described
further below), and Task 10E.6 (real dispatch, duplicate-submission
prevention, bounded 409/422/network/5xx handling, and the authoritative
post-submit refresh, described further below) are all implemented and
merged to `main` via PR #17; Task 10E is merged to `main` via PR #17,
post-merge verified, and closed; Task 10F (accessibility, integration,
and closeout — 10F.1–10F.3) is merged to `main` via PR #18, post-merge
verified, and closed.** Phase 10 is merged to `main`, post-merge
verified, and closed.
ADR-0018 (Accepted) defines the planned architecture
below; this section summarizes it without duplicating the full decision
record.

**Task 10C implementation summary:** an assessment queue (`/`, the
existing `HomePage`, rewritten) and an assessment detail page
(`/assessments/:id`, new), composed entirely from the three existing `GET`
routes `GET /api/v1/assessments`, `GET /api/v1/assessments/{id}`, and
`GET /api/v1/assessments/{id}/reviews` -- zero backend, dependency, or
migration change. The queue table shows machine-side fields (assessment id,
risk tier, risk score, generated-at, model version) and a human-review
column fetched through the existing reviews route once per visible row, up
to 50 rows (a transitional, demo-scale approach that should be replaced by a
server-side read field at real data volumes). Sorting and filtering are
client-side, there is no pagination, and there is a manual (non-polling)
refresh control. The
detail page separates a "Machine Assessment" section (risk tier/score,
confidence, uncertainty, the deterministic rule-generated narrative --
labeled precisely as such, never as an "analyst narrative" -- and
information gaps) from a "Human Review" section sourced from the *latest*
element of the `/reviews` array. This distinction is load-bearing:
`Assessment.review_status`/`human_approved` are structurally frozen
(`Literal[ReviewStatus.PENDING]`/`Literal[False]`) on every stored record
and are never rendered anywhere in the dashboard as a live review-state
signal -- doing so would misreport every assessment as perpetually
unreviewed regardless of its actual review history. The detail page fetches
the assessment first and only fetches its reviews once that fetch succeeds,
so a nonexistent assessment id (which the reviews endpoint does not itself
404 for) never triggers a reviews request or a misleading "no review
recorded" render. `reviewer_id` is always captioned self-reported and not
authenticated. Automated accessibility checks (`jest-axe`) cover every new
loading/success/empty/not-found/error state this task introduces.

- **Frontend stack:** React + TypeScript + Vite, the first browser-based,
  untrusted-client component in this repository. Next.js is explicitly
  rejected for this scope (SSR/routing/server-actions machinery this
  project has no use for), not judged unsuitable in general.
- **Local topology:** two separate local dev servers — FastAPI (existing,
  unchanged) on `127.0.0.1:8000`, and a Vite dev server on `127.0.0.1:5173`
  — run in two terminals. No cloud deployment topology is designed by
  Phase 10.
- **Read-only-first sequence.** Tasks 10B–10D consume only existing `GET`
  routes and issue no mutating request. Browser-based `HumanReview`
  mutation is deferred to Task 10E, gated on re-confirming ADR-0018's
  trust-boundary decision still applies when that task begins — a hard
  sequencing gate, not a soft recommendation.
- **Backend remains authoritative.** The frontend may disable an
  obviously-invalid control for UX only; it never encodes or duplicates
  state-transition-legality rules. Every actual rule
  (`AssessmentAlreadyFinalizedError`, `NonMonotonicReviewTimestampError`,
  `TerminalReviewConflictError`) is re-validated server-side regardless of
  what the UI shows. `HumanReviewPacket` remains read-only and
  non-authoritative, unchanged — no machine-produced artifact, and no
  frontend code, may construct or imply a `HumanReview`.
- **No new read DTO required for the MVP.** `GET /review-packets/{id}`
  already composes packet + claims + citations + links + analyst-
  composition availability + current human review into close to an ideal
  assessment-detail read; Tasks 10B–10D compose from the existing `GET`
  surface only. A genuine, narrow read-model gap found during
  implementation requires its own stop-and-propose step, not a default
  new aggregate endpoint.
- **Task 10D.1 — assessment → review-packet discovery bridge.** Task 10D's
  own planning session found exactly the genuine, narrow gap the bullet
  above anticipates: `HumanReviewPacketRepository.get_for_assessment`
  already existed at the repository layer, but no service method or `GET`
  route exposed it, leaving no way to go from an `assessment_id` to its
  `HumanReviewPacket` (and therefore to evidence/citations/analyst
  narrative/verification, all of which hang off the packet) without
  already knowing a `packet_id` from elsewhere. Per this ADR's own
  stop-and-propose contingency, the smallest possible read-only addition
  closes it: one new `GetHumanReviewPacket.execute_for_assessment` service
  method (sharing its analyst-output/verification-result composition
  logic with the existing `execute()`, never duplicating it) and one new
  route, `GET /assessments/{assessment_id}/review-packet`, returning the
  same, unchanged `HumanReviewPacketResponse` the existing `GET
  /review-packets/{packet_id}` route already returns — no new DTO, no
  migration, no dependency, and no CORS change (still `GET`, still the
  same Task 10B origin allow-list). This bridge is read-only and remains
  as non-authoritative as the packet it returns: `HumanReviewPacket`'s own
  frozen `decision`/`reviewer_id`/`rationale`/`decided_at` snapshot fields
  are never the current-disposition source — that remains `GET
  /assessments/{id}/reviews`'s latest element, or this response's own
  separate, freshly-resolved `current_human_review` field. The bridge
  never requires a `HumanReview` to exist first and never consults
  `HumanReview.reviewed_packet_id` (a caller-supplied, retroactive record
  of what one past reviewer looked at, unsuited to general discovery —
  see `docs/api-v1.md`'s entry for this route for the full reasoning).
  Frontend consumption of this bridge (the evidence/analyst/verification/
  review-packet-composition UI it unblocks) is a separate part of Task
  10D's scope; it was implemented alongside this backend bridge (see the
  following bullet) on `phase-10-operator-dashboard`, and both were
  merged to `main` via PR #16.
- **Task 10D — frontend review-packet composition.** Implemented on
  `phase-10-operator-dashboard` and merged to `main` via PR #16. The
  assessment detail page (`frontend/src/pages/
  AssessmentDetailPage.tsx`)
  composes a bounded four-`GET` request DAG: the existing `GET
  /assessments/{id}` gate, then, only once that succeeds, three
  independent parallel requests — `GET /assessments/{id}/reviews`, `GET
  /assessments/{id}/audit-events`, and `GET /assessments/{id}/review-packet`
  (Task 10D.1's bridge). The review-packet response's own inline
  claims/citations/analyst-output/verification-result composition means no
  additional per-evidence/per-claim network fan-out is needed. Three new
  page sections consume it: "Review Packet Composition"
  (`ReviewPacketSection`, composing `EvidenceSection`/`CitationList`,
  `AnalystNarrativeSection`, and `VerificationSection`), "Provenance"
  (the existing structured `Assessment.provenance` fields plus a one-line
  packet-sourced provenance note), and "Assessment Audit History"
  (`AuditTimeline`, fed from `GET /assessments/{id}/audit-events`). Machine
  assessment, machine-generated analyst narrative, deterministic
  verification, and human review authority are kept visually and
  semantically distinct: `ReviewPacketSection` deliberately never renders
  the packet's own frozen `decision`/`reviewer_id`/`rationale`/`decided_at`
  snapshot fields or its `current_human_review` field — the current human
  disposition surface remains exclusively the existing, `/reviews`-fed
  `HumanDispositionSummary`. `AnalystNarrativeSection` renders a fixed,
  bounded message for `AnalystCompositionAvailability.NOT_GENERATED` /
  `AGENT_NARRATIVE_UNAVAILABLE` rather than reconstructing narrative
  content from other packet fields, and `VerificationSection` renders only
  "deterministic verification"/"passed"/"failed"/"overall status" language,
  never "approved," "truth," or "operationally valid." Each of the three
  secondary requests, and the sections built on them, fails independently
  — one section's own loading/error/absence state never blanks any other
  section. No migration, no CORS widening, no new dependency, and no
  authentication were introduced.
- **Task 10E.1–10E.2 — mutation-trust-boundary re-confirmation and CORS
  methods widening.** Implemented and merged to `main` via PR #17. A
  dedicated planning session re-verified, against
  actual repository state, that ADR-0018's local-only, unauthenticated
  mutation trust-boundary decision (D7/D9/D10/D20) still applies unchanged,
  and recorded that re-confirmation as a dated ADR-0018 amendment under D9
  (and a corrected D10 CSRF analysis — see the ADR for the exact wording).
  The only implementation change is `backend/app/api/app.py`'s
  `_DASHBOARD_ALLOWED_METHODS`, widened from `["GET"]` to `["GET", "POST"]`
  — exactly one verb, for the one already-existing, already-implemented
  `POST /api/v1/assessments/{assessment_id}/reviews` route. Origins,
  headers, and `allow_credentials=False` are unchanged; no new route, DTO,
  migration, or dependency was introduced; `backend/tests/api/
  test_cors_policy.py` was corrected (not merely supplemented) to reflect
  the new grant, and `backend/tests/api/test_http_review_workflow.py`
  gained a regression proving a non-preflighted, form-encoded request
  against the reviews route still fails body parsing (422
  `validation_error`) and constructs no `HumanReview`. **No frontend file
  changed** — the browser dashboard has no way to send this request yet;
  that is Task 10E.3 onward.
- **Task 10E.3–10E.4 — approved-mutation frontend API helper and
  architecture-boundary test.** Implemented and merged to `main` via PR #17. Adds
  `frontend/src/api/
  reviews.ts`'s `completeHumanReview` — the sole production frontend
  function capable of issuing a mutating HTTP request, and the only one
  ever allowed to call `POST /api/v1/assessments/{assessment_id}/reviews`
  (the same already-existing, already-implemented route Task 10E.1–10E.2's
  CORS widening covers). Its public request type structurally excludes
  `MODIFIED`/`revised_assessment` (ADR-0018 D7 remains deferred) and
  accepts only a caller-explicit `APPROVED`/`REJECTED`/`ESCALATED`
  decision — no default, no inference from risk score/tier, analyst
  output, verification status, packet content, or `Assessment.
  review_status`/`human_approved`. Replaces Task 10B's blanket
  `no-mutation-boundary.test.ts` (which forbade any mutating call at all)
  with `approved-mutation-boundary.test.ts`, which instead proves: the
  approved `POST` literal exists in exactly one production source file
  (`reviews.ts`); `PUT`/`PATCH`/`DELETE` remain absent everywhere,
  including in `reviews.ts` itself; and no production file references the
  two other, non-approved review-lifecycle routes (`.../submit`,
  `.../reviews/start`) by path — CORS itself is method/origin-based, not
  route-based, so this application-layer boundary is what actually keeps
  the frontend confined to the one approved route. **No UI component
  imports `reviews.ts` yet** — `AssessmentDetailPage.tsx` and
  `HumanDispositionSummary.tsx` are unchanged, so the browser still has no
  way to send this request from any rendered page; that is Task 10E.5
  onward (the mutation form, the confirmation/conflict flow, and wiring).
  No backend file, migration, dependency, or CORS configuration changed.
- **Task 10E.5 — `HumanReviewActionForm`, the two-phase edit→confirm
  review action surface.** Implemented and merged to `main` via PR #17. Adds
  `frontend/src/components/HumanReviewActionForm.tsx`, a
  presentation-plus-local-form-state component wired into
  `AssessmentDetailPage.tsx`'s Human Review section. It renders exactly the
  `APPROVED`/`REJECTED`/`ESCALATED` decision options (`MODIFIED`/`PENDING`
  remain absent), requires an explicit two-step confirmation (an editable
  form, then a separate confirmation screen showing the entered values
  verbatim before anything is treated as final) before ever calling back to
  its caller, and gates its own visibility on a new
  `isHumanReviewFinalized` helper in `frontend/src/api/assessments.ts` that
  mirrors `backend/app/review/workflow.py`'s `_TERMINAL_DECISIONS`/
  `is_finalized` terminal set exactly — `APPROVED`/`REJECTED`/`MODIFIED`
  finalize an assessment (the form is hidden), `ESCALATED` does not (the
  form remains visible, alongside copy stating the assessment has an
  escalated disposition but is not finalized) — rather than gating on
  `latestReview === null`. This is UX-only gating (ADR-0018 D8): the
  backend re-validates every actual transition-legality rule regardless of
  what the UI shows. It still calls no API: it does not import
  `reviews.ts`, `completeHumanReview`, or `apiFetch`, and issues no network
  request of any kind — its confirmation callback
  (`AssessmentDetailPage.tsx`'s new `handleConfirmedReview`) only records a
  local, unsaved review intent and does not update
  `HumanDispositionSummary`, audit history, or the review packet. No
  backend file, migration, dependency, or CORS configuration changed.
- **Task 10E.6 — real dispatch, duplicate-submission prevention, bounded
  409/422/network/5xx handling, and the authoritative post-submit
  refresh.** Implemented and merged to `main` via PR #17. Replaces
  `AssessmentDetailPage.tsx`'s Task 10E.5 no-op `handleConfirmedReview`
  placeholder with a real async handler that calls
  `frontend/src/api/reviews.ts`'s `completeHumanReview`. Dispatch is
  triggered exactly once per explicit "Confirm review" activation (never on
  load, decision selection, entering confirmation, or any refresh), and is
  guarded by a new fail-closed runtime check in `reviews.ts`
  (`SUPPORTED_REVIEW_DECISIONS`/`isSupportedReviewDecision`): a
  runtime-forged, unsupported decision value causes `completeHumanReview`
  to reject before `apiFetch` is ever called, closing this module's
  previously recorded defense-in-depth debt. `HumanReviewActionForm` itself
  gained a `"submitting"` phase, a synchronous in-flight ref plus disabled
  Confirm/Edit buttons (double-submit protection, layered on top of
  `AssessmentDetailPage`'s own mutation-phase check as a defense-in-depth
  backstop), an optional `submissionFeedback` prop for parent-supplied
  bounded messages, and an optional `resetKey` prop the parent uses to force
  a full reset for a new review round. A successful `completeHumanReview`
  response is never treated as authoritative UI state by itself:
  `AssessmentDetailPage` refetches `listAssessmentReviews`,
  `listAuditEvents`, and the review packet in parallel afterward, and the
  form stays unavailable until that specific reviews refresh succeeds
  (authority-gating) — a refresh failure after a successful `POST` renders
  its own bounded "accepted but could not refresh" copy rather than
  fabricating a disposition from the `POST` response. The three known 409
  conflict codes (`assessment_already_finalized`, `terminal_review_conflict`,
  `non_monotonic_review_timestamp`) trigger this same automatic
  authoritative refresh with bounded, code-specific copy and no retry of the
  mutation. `422` (and any other definite non-409/5xx 4xx) returns the form
  to its editing phase with a bounded message and previously entered values
  retained — no state changed, so no refresh is triggered. A network/timeout
  failure (no HTTP response received) and a `5xx` response are both treated
  as ambiguous outcomes — never asserted as a definite failure, since either
  no response was ever received or a definite response does not itself
  prove the mutation was not applied — and both require an explicit,
  GET-only manual "Refresh review state" action (never issuing a `POST`)
  before another submission is allowed. No automatic retry of the mutation
  exists anywhere, no optimistic state is ever rendered, and no raw backend
  error text (`ApiError.message`/`.details`) is ever rendered — only a fixed
  set of bounded copy strings. No backend file, migration, dependency, or
  CORS configuration changed.
- **Task 10F — accessibility, integration, and closeout.** Merged to
  `main` via PR #18 (regular merge commit `42a7442`); post-merge
  verified. Task 10F.1 extended `AssessmentDetailPage.tsx`'s mutation-outcome
  handling with a dedicated `"unexpected-error-ambiguous"` phase for a
  non-`ApiError` exception escaping `completeHumanReview` mid-submission,
  treated with the same never-a-definite-failure semantics as the existing
  network/5xx ambiguity phases (`role="alert"`, no automatic retry, a
  required manual GET-only "Refresh review state" action). Task 10F.2
  extracted a pure, dependency-free shared review-decision contract
  (`frontend/src/domain/reviewDecisions.ts` — `SUPPORTED_REVIEW_DECISIONS`/
  `isSupportedReviewDecision`/`ReviewDecisionValue`) out of
  `reviews.ts`/`HumanReviewActionForm.tsx`'s previously duplicated copies,
  added dedicated `terminal_review_conflict`, assessment-ID-transition-
  while-mutation-non-idle, ESCALATED-to-terminal-round-trip, composed
  queue-to-detail, Reject/Escalate payload-symmetry, double-submit-guard,
  and genuine `userEvent.tab()` keyboard-traversal coverage, and
  strengthened `approved-mutation-boundary.test.ts`'s import-boundary
  checks to cover the new shared module. Task 10F.3 closed out the
  ADR-0018 D15 axe-based accessibility requirement (a direct `jest-axe`
  assertion for `NotFoundPage`, the one independently reachable page that
  previously had none, and a direct `jest-axe` assertion added to the
  existing Task 10F.1 unexpected-error-ambiguity regression test), the
  cumulative Phase 10 integration/regression matrix, and this
  documentation closeout; it added no production frontend or backend
  source change. The mutation route remains exactly the one existing
  frontend `POST` (`completeHumanReview` → `POST /api/v1/assessments/
  {assessment_id}/reviews`); human review authority remains sourced
  exclusively from the backend's `GET /assessments/{id}/reviews`, never
  from a locally-held mutation response.
- **Mutation UI gate.** Task 10E may expose only `APPROVED`/`REJECTED`/
  `ESCALATED`; `MODIFIED` remains deferred (it requires constructing a
  complete revised `Assessment`). No automatic mutation, no automatic
  retry of a terminal decision. `ESCALATED` remains non-terminal — its
  presence as the latest `HumanReview` must never be treated as
  finalization by any future frontend logic (ADR-0018 D12;
  `app.review.workflow.is_finalized`, unchanged, remains authoritative).
- **Synthetic/non-operational boundary.** The UI must carry visible
  SYNTHETIC DATA / RESEARCH / CAPSTONE / NON-OPERATIONAL / NO REAL-WORLD
  TARGETING OR DECISION AUTHORITY labeling on the global chrome,
  assessment-detail context, and the future human-review action area, and
  must avoid any weapons-employment- or targeting-styled visual treatment.

ADR-0018 also formally activates ADR-0009's dashboard-phase
authentication-revisit trigger and resolves it, for the bounded read-only
scope of Tasks 10B–10D only — not permanently, and not for Task 10E's
mutation surface without its own re-confirmed acceptance. See
[`adr/0018-define-phase-10-dashboard-architecture-and-browser-trust-boundary.md`](adr/0018-define-phase-10-dashboard-architecture-and-browser-trust-boundary.md)
for the full decision record, including the CORS policy, the blind-
cross-origin residual-risk analysis, the XSS/untrusted-text rule, and the
full out-of-scope list.

## Phase 11: API contract hardening

**Phase 11 is merged to `main` via PR #19, post-merge verified, and
closed.** Phase 11 hardens the existing `/api/v1` contract rather than
creating a new API layer. Task 11A (`docs/api-v1.md` documentation closeout) and Task 11B
(targeted HTTP error-contract regression hardening — five new tests under
`backend/tests/api/`) are implemented, committed, and pushed. Task 11C (a
read-only frontend/backend API contract drift audit, scoped to the seven
production-consumed routes) is complete with zero file changes: zero
actionable drift, and exactly one intentional, safe narrowing — the
`HumanReview`-create frontend request
(`frontend/src/api/reviews.ts::completeHumanReview`) is deliberately
narrower than the backend's `CompleteReviewRequest`, excluding
`revised_assessment` and restricting `decision` to
`APPROVED`/`REJECTED`/`ESCALATED`, enforced by a fail-closed runtime
guard. A historical `MODIFIED` `HumanReview` remains representable on
read; it is not browser-creatable. `GET /assessments/{id}/reviews`
remains the sole live UI `HumanReview` authority, unchanged by this
phase.

Phase 11 adds no new API route, no versioning change, no authentication,
no CORS change, no deployment-posture change, no migration, and no
dependency; `HumanReview` authority and every existing trust boundary are
unchanged. Phase 11 is merged to `main` via PR #19, post-merge verified,
and formally closed. See [`roadmap.md`](roadmap.md) for the full Phase 11
task breakdown and completion criteria.

## Phase 12: observability and operational hardening

**Phase 12 is merged to `main` via PR #20, post-merge verified, and
closed.** Defined by ADR-0019 (Accepted). Tasks 12A–12E are complete.
Phase 12 introduces bounded local operational visibility — structured
application logging shared by the FastAPI app and CLI paths, an HTTP
request correlation identifier, and a `GET /ready` readiness endpoint
distinct from the existing liveness-only `GET /health` — without changing
the system's trust boundary, domain authority, deployment posture,
mutation surface, or operational scope.

**Operational observability.** Structured logs are local, single-line
JSON records written to process output
(`backend/app/observability/logging.py`), shared by the FastAPI app and
CLI execution paths (`backend/scripts/_shared.py`) via Python's
standard-library `logging` module only — no new dependency, no external
sink, no telemetry credential.

**Request correlation.** Every HTTP response carries one additive
`X-Request-ID` header (middleware in `backend/app/api/app.py`): a
caller-supplied value is reused only if it matches a strict, bounded
grammar, otherwise a fresh server-generated value replaces it. The active
value lives in a request-scoped `ContextVar`
(`backend/app/observability/context.py`), which the logging formatter
reads to add `correlation_id` to a log record only while a request is in
flight — absent otherwise.

**Liveness and readiness.** `GET /health` remains liveness-only,
unchanged. `GET /ready` (`backend/app/api/v1/routes/readiness.py`)
reports application dependency readiness only: unconditionally ready in
the in-memory backend, or one static `SELECT 1` connectivity probe
against the existing session factory in the PostgreSQL backend — never a
query against a governed domain table.

Two hard architectural constraints govern every Phase 12 module:
operational logs are mechanically separate from, and never a substitute
for, the authoritative `AuditEvent`/`audit.record_event()` domain audit
trail (ADR-0004); and a correlation identifier is operational metadata
only, never identity/authentication/authorization/provenance, and may
never become a field on `Assessment`, `HumanReview`, `AuditEvent`,
`HumanReviewPacket`, evidence, or any other domain entity. Readiness (`GET
/ready`) is likewise an infrastructure/connectivity signal only — never
business-state, `HumanReview`, assessment-correctness, database-content,
or model-approval-state validation, and never operational or mission
readiness in any sense.

Phase 12 adds no new authentication, no new mutation surface, no external
observability service or credential, no metrics platform, no distributed
tracing, no log shipping, no MCP exposure, and no production/public
deployment; `HumanReview` authority and every existing trust boundary are
unchanged. MCP exposure remains its own, separately-approved future
decision — the roadmap's "Later phases | MCP exposure | Not yet defined"
placeholder is unchanged by this phase. See [`roadmap.md`](roadmap.md) for
the full Phase 12 task breakdown and completion criteria, and
[`adr/0019-define-phase-12-observability-and-operational-hardening.md`](adr/0019-define-phase-12-observability-and-operational-hardening.md)
for the full decision record.

## Phase 13: controlled agent tool exposure (MCP adapter, read-only capability surface)

**Phase 13 is merged to `main` via PR #22, post-merge verified, and
closed.** Defined by ADR-0020 (Accepted). Tasks 13A–13E are complete.
Phase 13 adds a thin, local, stdio-only, read-only Model Context Protocol (MCP)
adapter exposing exactly six tools over the existing application-service
boundary — the one capability named in this project's own capstone
end-state ("can expose useful system capability to an operator or
controlled agent") that Phases 1–12 had not yet built, and the formal
resolution of the roadmap's long-deferred "Later phases | MCP exposure"
placeholder.

**Layering.** MCP is an external protocol adapter, never the domain
architecture; the existing application/service layer remains
authoritative:

```
existing app/services/* application services (authoritative, unchanged)
        |
        v
thin app/mcp/ adapter (server.py composition root; tools.py handlers; schemas.py)
        |
        v
local stdio MCP server (backend/scripts/run_mcp_server.py; no network listener)
        |
        v
approved local MCP client
```

`app/mcp/` occupies the same architectural position `app/api/` already
occupies relative to `app/services/` — a third thin caller of an
already-proven boundary (HTTP routes and CLI scripts being the other
two), never a fourth path into persistence. Within it, two layers are
kept distinct:

- **Composition root — `app/mcp/server.py` only.** Like
  `app.api.app`/`app.api.v1.deps` for HTTP, it builds the
  process-lifetime runtime and opens per-call units of work, so it may
  import the engine builders, adapter unit-of-work/bundle construction,
  narrow repository Protocol/type definitions, and bounded repository
  error definitions — only as needed for wiring, typing, and the bounded
  `record_not_found` mapping. It contains no business logic.
- **Tool handlers — `app/mcp/tools.py`.** Reach data only through the
  approved application services plus `app/db/readiness.py` — a small
  shared Postgres-connectivity probe extracted (unchanged in body) from
  `GET /ready`'s former private helper, so both the HTTP route and the
  `get_system_readiness` tool call one implementation. Handlers never
  import adapters, the engine module, repositories, or the composition
  root.

The composition-root exception never lets MCP handlers become a
repository or business-logic layer;
`backend/tests/unit/mcp/test_architecture_boundary.py` is the permanent
regression (ADR-0020 D3 implementation note).

**Tool surface (six tools, all read-only):** `get_system_readiness`,
`get_assessment`, `list_assessments` (`limit` default 50, minimum 1,
maximum 200 — the underlying `ListAssessments` service read remains
unbounded and truncation occurs at the adapter boundary, an accepted
limitation for this project's synthetic dataset), `get_review_packet`,
`get_human_review_disposition`, and `get_audit_history` — each reusing an
existing, already-tested `app/services/*` function, with zero new
business logic inside the adapter itself. No MCP mutation of any kind
(no review creation, approve, reject, escalate, or modify), no generic or
shell execution, no arbitrary SQL or HTTP, no remote MCP transport, no
network listener, no frontend capability, no schema change or migration,
and no model-training/fine-tuning path exists.

**Runtime lifecycle.** One long-lived local process owning its own event
loop. The memory backend holds three process-lifetime in-memory
repository bundles (base, retrieval, analyst) and no SQL engine or
session factory; the Postgres backend holds one process-lifetime
`AsyncEngine` and one process-lifetime session factory. Each tool call
opens short-lived session/unit-of-work contexts from that factory —
`get_review_packet` opens three sibling short-lived units of work, all
from the same factory — and never shares them across concurrent calls.
On shutdown the engine is disposed exactly once, then
`mcp.server.stopped` is logged (ADR-0020 D12 implementation note).

**Operational logging.** MCP reuses Phase 12's `app.observability`
module with `component="mcp"` and a fixed three-event vocabulary:
`mcp.server.started`, `mcp.server.stopped`, `mcp.tool.completed`. Each
tool call gets a fresh UUID4 `tool_call_id`, attached only to its
`mcp.tool.completed` record — operational correlation only: not
identity, not authentication, not a `reviewer_id`, not an `AuditEvent`
actor, not the HTTP `X-Request-ID`, and not returned to the caller. Logs
go to `stderr`; `stdout` carries only MCP protocol framing. MCP reads
never create an `AuditEvent`. Tool errors use four bounded codes
(`validation_error`, `record_not_found`, `unknown_tool`,
`internal_error`); startup configuration errors (invalid `LOG_LEVEL`/
`REPOSITORY_BACKEND`, missing/invalid `DATABASE_URL`) produce fixed
bounded messages with no traceback and no raw-value reflection.

**Optional dependency.** The MCP SDK (`mcp>=2.2,<3`) is an optional
`pyproject.toml` extra (also present in the `dev` dependency group), and
its import is confined to `app/mcp/server.py` and
`backend/scripts/run_mcp_server.py`. The core application, FastAPI app,
and CLIs neither require nor import it.

**Hard architectural constraints, permanent beyond Phase 13 itself:**
`HumanReview`/`app.review.workflow` remains the sole authoritative
human-decision mechanism — no MCP tool may approve, reject, escalate,
modify, or complete a review, and no tool accepts a `reviewer_id` for
creating any review action (`reviewer_id` appears in output only as
existing historical data). MCP exposes read-only views of review
history, the frozen review-packet snapshot, and the current resolved
human disposition; `Assessment.review_status`/`human_approved` remain
frozen machine fields, and `HumanDispositionSummary` remains the sole
live human-authority UI surface — MCP is not another review-authority
surface. `AuditEvent`/`audit.record_event()` remains the sole
authoritative audit trail; no MCP output exposes broader provenance than
the corresponding approved HTTP/operator surface. Phase 13 adds zero
HTTP routes — the existing 31-path OpenAPI contract, 22 registered/
documented public errors, and CORS policy are all unchanged. Phase 13
introduces no network listener and no new network or authentication
boundary; the previously defined authentication-revisit condition is not
triggered by this scope.

Residual Phase 13 testing/evidence limitations are recorded once, in
ADR-0020's "Implementation record → Residual Phase 13 limitations"
section. See [`roadmap.md`](roadmap.md) for the Phase 13 task history,
completion criteria, and known non-Phase-13 debt, and
[`adr/0020-define-phase-13-controlled-agent-tool-exposure.md`](adr/0020-define-phase-13-controlled-agent-tool-exposure.md)
for the full decision record and implementation notes.

## Design principles carried through every Phase 2 module

- **No persistence, no global state.** Every function in `scoring`,
  `review`, and `audit` is pure: it takes all the state it needs as
  arguments (the assessment, the prior review history, the ruleset) and
  returns a new value. There is no repository, no module-level cache, no
  database. Callers (currently: tests; later: an API layer) hold their own
  `AuditLog` and `list[HumanReview]`. This keeps "no production database
  integration" true by construction, per ADR-0002 and this phase's explicit
  scope, and means Phase 3A's repository layer and Phase 3B's persistence
  layer can wrap these functions without changing their logic.
- **Interfaces before providers (ADR-0003).** `orchestration` depends only
  on the `RiskModel` Protocol, never on `RuleBasedRiskModel` directly beyond
  the point where a caller chooses to construct one. A future ML/LLM-backed
  `RiskModel` implementation would be a new class behind the same interface.
- **Explicit state, explicit errors.** Nothing infers "what state is this
  assessment in" from mutable fields -- `review.workflow.current_disposition()`
  derives it from an explicitly-passed review history every time. Invalid
  transitions raise typed domain errors (`app.review.errors`, all
  subclassing `app.errors.DomainError`), never silently no-op.
- **Original records are never mutated.** `Assessment` and `HumanReview` are
  frozen. A human modification produces a *new* `Assessment`
  (`HumanReview.revised_assessment`), never an edit to the original.

## Request flow: creating and reviewing an assessment

```mermaid
sequenceDiagram
    participant Caller
    participant Scoring as scoring.rules
    participant Orchestration as orchestration.pipeline
    participant Review as review.workflow
    participant Audit as audit.service

    Caller->>Orchestration: create_assessment(event, evidence, entities, risk_model)
    Orchestration->>Scoring: risk_model.assess(...)
    Scoring-->>Orchestration: Assessment (PENDING, human_approved=False)
    Orchestration->>Audit: assessment_created_event(...)
    Audit-->>Orchestration: AuditEvent(CREATED)
    Orchestration-->>Caller: AssessmentCreationResult

    Caller->>Orchestration: submit_for_review(assessment)
    Orchestration->>Audit: submitted_for_review_event(...)
    Orchestration-->>Caller: AuditOnlyResult

    Caller->>Orchestration: begin_review(assessment, reviewer_id)
    Orchestration->>Review: start_review(...)
    Review->>Audit: review_started_event(...)
    Orchestration-->>Caller: AuditOnlyResult

    Caller->>Orchestration: review_assessment(assessment, prior_reviews, decision, ...)
    Orchestration->>Review: submit_review(...)
    Review-->>Orchestration: HumanReview (or raises a domain error)
    Orchestration->>Audit: approved_event / modified_event / rejected_event / escalated_event
    Orchestration-->>Caller: ReviewDispositionResult
```

## Phase 3A: application and API layer

Phase 3A adds the layers *above* the Phase 2 domain without changing any of
it. See [`roadmap.md`](roadmap.md) for scope and
[`api-v1.md`](api-v1.md) for the HTTP contract.

### Async boundaries

Async exists only at orchestration and I/O boundaries: FastAPI endpoints,
application-service entry points, repository Protocols, and the in-memory
adapters. **All pure domain behaviour stays synchronous** — scoring,
confidence/uncertainty calculation, validation, state transitions,
assessment construction, and audit-event construction are unchanged Phase 2
functions.

The in-memory adapters are `async def` with no actual I/O to await, and add
no artificial sleeps. They are async so that Phase 3B can introduce a real
database without changing a single call site from sync to async.

Repository calls within a use case run **sequentially, never concurrently**.
This is deliberate: it means a Phase 3B transaction or unit-of-work boundary
can wrap an existing use case without restructuring it.

### Repository protocols and adapters

`app/repositories/interfaces.py` defines six async Protocols — observed
events, evidence, entities, assessments, reviews, and audit. They follow the
interfaces-before-providers precedent ADR-0003 set for `RiskModel`.

Every Protocol method speaks only in frozen domain models and raises only
`DomainError` subclasses. No adapter-specific type (a SQLAlchemy `Session`,
a dict handle) appears in any signature — that is what lets the same
contract test suite run against both the in-memory adapter and Phase 3B's
database adapter.

Behaviour the Protocols define, and every implementation must honour:

- missing record → `RecordNotFoundError`
- duplicate identifier → `DuplicateIdentifierError`
- **explicit total ordering** on every list operation (e.g. assessments by
  `(generated_at, assessment_id)`), never insertion or adapter-native order
- **append-only audit**: `AuditRepository` exposes append and read only.
  There is deliberately no update, delete, or replace method on the
  interface (ADR-0004).
- **returned-object isolation**: domain models are frozen, but they contain
  mutable nested containers (`AuditEvent.details`, `transformation_chain`,
  id lists). The adapters deep-copy on write and read so a caller cannot
  mutate stored state through a returned object.

One deliberate exception to strict lookup semantics:
`EntityRepository.list_by_ids` **skips** unresolvable ids rather than
raising, mirroring `app.scoring.rules._resolve_entities`. An unresolvable
entity reference is a documented information gap in an otherwise valid
assessment, not an error.

### Dependency injection

`app.api.app.create_app()` is the composition root. Each call builds its own
fresh `InMemoryRepositoryBundle`, `SystemClock`, and `RuleBasedRiskModel`
unless they are supplied, and stores them on `app.state`. Two apps never
share repository state, which is what makes per-test isolation work.

`app/api/v1/deps.py` resolves repositories and constructs use cases per
request. **Routes depend on application services, never on repositories**,
and there is no module-level mutable singleton anywhere. Phase 3B replaces
the bundle at this one seam.

Time is injected the same way. Nothing below `app/clock.py` reads the wall
clock — `datetime.now()` appears exactly once in the whole backend, inside
`SystemClock.now()`. This extends ADR-0007's determinism rule into a layer
that did not exist when that ADR was written.

### Runtime and test data

**The default runtime starts empty.** `create_app()` seeds nothing, and
there is no seed endpoint — an unauthenticated administrative endpoint would
be indefensible while authentication is deferred. Every record in a running
instance arrived through the API's own ingestion endpoints.

Tests seed fresh repositories directly through deterministic fixtures, never
over HTTP.

`app/bootstrap/demo.py` provides an explicitly opt-in, local-demonstration
profile, disabled by default. It is deterministic from a supplied seed,
routes through the same ingestion use cases (so it gets no privileged write
path), and records generator name, version, seed, and generation timestamp.
It seeds *source data only* — no `Assessment`, because an assessment must be
produced by scoring through the normal lifecycle, and no `HumanReview`,
because a review may only originate from a human.

### Authentication is deferred beyond Phase 3A

Phase 3A has no authentication or authorization, per ADR-0009. The API is a
local-development interface: loopback, not to be publicly bound or
tunnelled. (Phase 10 Task 10B later added a narrow, non-wildcard CORS
allow-list scoped to the local Vite dev server origin only, for the
browser-based dashboard specifically -- see ADR-0018 D9 -- this does not
change the API's own no-authentication, local-development-only posture.)

The consequence is recorded rather than hidden: `reviewer_id` is
caller-asserted and unverified, so a review recorded through the API is not
evidence that a specific human made the decision. ADR-0009 carries this as
an accepted residual risk with a revisit trigger.

### The Phase 3B boundary

Phase 3B is implemented and merged via PR #5; no submitted GitHub review was recorded. The Phase 14 targeted review covered its persistence, transaction, and audit-immutability slices (see the review record).

It adds a PostgreSQL adapter behind the *same* six repository Protocols Phase 3A
defined, plus the migration tooling and transaction design needed to run
against it — no route or application-service code changed to add it.

New modules: `app/db/engine.py` (engine/session-factory construction) and
`app/db/models.py` (plain SQLAlchemy Core `Table` metadata for the six
aggregates — not ORM entities used as domain models); `app/adapters/postgres/`
(six `Postgres*Repository` classes, `mappers.py` for explicit row <-> frozen
Pydantic conversions, `unit_of_work.py` for `PostgresUnitOfWork` and
`PostgresRepositoryBundle`, `errors.py` for mapping asyncpg/SQLAlchemy
exceptions to `RepositoryError` subclasses); `app/repositories/bundle.py`
(the `RepositoryBundle` Protocol both bundle classes satisfy structurally);
`app/config.py` (`get_repository_backend()` / `get_database_url()`); and
`backend/alembic/` (async-template Alembic, reading `DATABASE_URL` from the
environment at command time; the migration chain is maintained under
`backend/alembic/versions/`).

**Transaction design.** One `PostgresUnitOfWork` is opened per HTTP request
(`app/api/v1/deps.py`'s `get_repository_bundle`, when `create_app` was
wired for PostgreSQL): it owns one `AsyncSession` and one transaction, wraps
it in a `PostgresRepositoryBundle` whose six repositories all share that
session, commits on a clean response, and rolls back if the request handler
raised. This is the one place `commit`/`rollback` are ever called in the
Postgres adapter stack — no `Postgres*Repository` method calls either
itself. One `PostgresUnitOfWork` instance is never shared across
concurrently-running callers.

**Explicit opt-in.** `app.config.get_repository_backend()` reads
`REPOSITORY_BACKEND` from the environment, defaulting to `"memory"` — it is
never inferred merely from `DATABASE_URL` being present, so a stray
environment variable cannot silently flip a deployment into PostgreSQL
mode. `create_app()` only builds a PostgreSQL session factory when
`session_factory` is passed explicitly, or when neither `repositories` nor
`session_factory` is passed and `REPOSITORY_BACKEND=postgres` is set (in
which case `get_database_url()` supplies the connection string, failing
loudly at app-construction time if it is missing or has the wrong URL
scheme). Every existing in-memory caller, including every test predating
Phase 3B, is unaffected — the in-memory path is unchanged bit for bit. A
lifespan hook disposes the engine only when `create_app` built it itself
(never one backing a caller-supplied `session_factory`, whose lifetime
belongs to that caller).

Properties that Phase 3A's in-memory adapter structurally could not
verify — and were recorded there as known limitations — are now verified
against real PostgreSQL:

- **Real unique constraints and result ordering** — the contract suite's
  `postgres` parametrization (`backend/tests/contract/conftest.py`) runs
  the entire existing repository-contract suite, including duplicate-key
  rejection and explicit-order list queries, against a real, migrated
  database.
- **Storage-level append-only enforcement** — trigger migrations protect
  `audit_events` (ADR-0010, `f67b4e782d5f`), `model_lifecycle_events`
  (`d692b4727a28`), `generation_attempts` and `verification_results`
  (`e5a9c2d7f104`), and `human_reviews`
  (`a7c3f9b1e6d4`). Each rejects row updates/deletes and table truncation;
  `backend/tests/db/test_audit_immutability.py` directly exercises
  `audit_events`.
- **Transaction atomicity** —
  `backend/tests/db/test_transaction_atomicity.py` confirms an exception
  raised partway through a multi-repository use case inside one
  `PostgresUnitOfWork` commits nothing, and a clean exit commits every
  write together.
- **`timestamptz` round-trip fidelity** — exercised implicitly by every
  contract-suite test that stores and re-reads a timezone-aware datetime
  field against the `postgres` parametrization.

## Phase 14 implementation notes

- **Model lifecycle audit:** `MarkModelCandidate`, `RequestModelApproval`,
  `RejectModel`, and `RetireModel` append
  `AuditAction.MODEL_LIFECYCLE_TRANSITIONED` with subject type
  `ModelManifest` in the same unit of work as the lifecycle record. Their
  CLI composition uses `open_phase5a_bundles`.
  Evidence: `backend/app/services/training.py`,
  `backend/scripts/_shared.py`, and
  `backend/tests/db/test_model_lifecycle_audit.py` (Phase 14 C5).
- **Review-packet decision check:** PostgreSQL compares the packet's decision,
  reviewer, rationale, and timestamp with the stored `HumanReview`; the
  in-memory adapter applies the same invariant in production composition roots
  where reviews are wired. Evidence:
  `backend/app/adapters/postgres/retrieval_repositories.py`,
  `backend/app/adapters/memory_retrieval.py`, and
  `backend/tests/contract/test_claims_repositories.py` (Phase 14 C6).
- **Unit-of-work startup guard:** the primary and sibling PostgreSQL
  unit-of-work classes close their session and re-raise if `begin()` fails;
  `open_phase5a_bundles` follows the same guard. Evidence:
  `backend/app/adapters/postgres/unit_of_work.py`, the sibling
  `*_unit_of_work.py` files, `backend/scripts/_shared.py`, and the C1/C7
  database tests.
- **Synthetic seed and container:** `backend/scripts/seed_demo.py` seeds
  PostgreSQL through the application services. `infra/Dockerfile` and
  `infra/docker-compose.yml` define the local API container and database
  composition; `docs/evaluation-results.md` documents its run and benchmark
  reproduction (Phase 14 C2/C4).
- **In-memory demo factory:** `demo_app_factory` supports Uvicorn's factory
  invocation by seeding on a worker thread when called inside a running event
  loop. Evidence: `backend/app/bootstrap/demo.py` and
  `backend/tests/api/test_demo_bootstrap.py` (Phase 14 C8).

## Test layout

Recorded here so directory names keep one stable meaning as later phases add
new kinds of test (see [`roadmap.md`](roadmap.md)).

| Directory | Meaning |
|---|---|
| `backend/tests/unit/` | Single-module tests, no I/O. Phase 13 adds `unit/mcp/` for unit-level MCP tests (per-tool handlers, tool-allowlist pin, SDK import isolation, the `app/mcp/` architecture boundary, `tool_call_id` tests, and a stdio subprocess smoke test) |
| `backend/tests/integration/` | **In-process composition** across domain modules (e.g. `scoring` + `review` + `audit` via `orchestration`). No database, network, or filesystem |
| `backend/tests/security/` | Safety/scope guarantees: synthetic labelling, real-data indicators, theming boundaries. Phase 13 adds MCP architecture/security regressions (`test_mcp_tool_safety.py`, `test_mcp_read_only_authority.py`, `test_mcp_adversarial_inputs.py`) |
| `backend/tests/api/` | Phase 3A — FastAPI endpoint and application-service tests |
| `backend/tests/contract/` | Phase 3A — repository-contract suite, parametrized over adapters (behaviour shared across adapters). Phase 3B adds a `postgres` parametrization to this same suite |
| `backend/tests/db/` | Phase 3B — PostgreSQL-only tests the in-memory adapter cannot exercise: Alembic migration upgrade/downgrade (`test_migrations.py`), the audit-immutability triggers (`test_audit_immutability.py`), and `PostgresUnitOfWork` transaction atomicity (`test_transaction_atomicity.py`). Phase 12/13 add readiness-probe coverage (`test_readiness.py`) and real-Postgres MCP regressions (`test_mcp_get_review_packet.py`, `test_mcp_stdio_postgres_e2e.py`). Requires Docker |
| `backend/tests/scripts/` | CLI entry-point tests, including the Phase 13 MCP entry point and its startup-sanitization coverage (`test_run_mcp_server_entry_point.py`, `test_run_mcp_server_startup_sanitization.py`) |
| `backend/tests/mcp/` | Phase 13 — MCP runtime/integration hardening: concurrency isolation, lifecycle, optional-dependency isolation, runtime error sanitization, and the six-tool stdio subprocess E2E. Not the only home of MCP tests — see the `unit/`, `security/`, `db/`, and `scripts/` rows |

Note that `integration/` means in-process composition, **not** tests
requiring external infrastructure; `backend/tests/db/`'s database
integration tests are a distinct category and do not belong there.

See [`scoring-rules.md`](scoring-rules.md) for the scoring formula,
[`review-workflow.md`](review-workflow.md) for the review state machine, and
[`audit-events.md`](audit-events.md) for the audit event catalog.
