# Roadmap

**This document is the canonical source of truth for phase-to-scope
mapping.** Where any other document's phase reference disagrees with the
table below, this document governs.

Architectural *rationale* is governed separately: the latest applicable ADR
in [`adr/`](adr/) governs why a decision was made. Earlier ADRs are
preserved as historical records and are not rewritten when a later ADR
clarifies or supersedes part of them — see each ADR's own Status section.

## Phases

| Phase | Scope | Status |
|---|---|---|
| Sprint 0 | Repository scaffold, tooling, CI, initial ADRs | Complete |
| Phase 1 | Domain models (frozen Pydantic schemas) and the deterministic synthetic-data generator | Complete |
| Phase 2 | Deterministic rule-based scoring, human-review workflow, append-only audit trail, and their in-process orchestration | Complete |
| **Phase 3A** | Application services, repository protocols, in-memory repository adapters, FastAPI interface, typed transport schemas, dependency injection, application and API tests | Implemented; merged via PR #4 on 2026-07-21 UTC. No submitted GitHub review was recorded; PR CI passed. The Phase 14 review record lists Phase 3A as out of scope: `review-phases-3a-5a.md`. |
| **Phase 3B** | PostgreSQL, SQLAlchemy, Alembic, Docker Compose, persistent repository adapters, transaction boundaries, database integration tests | Implemented; merged via PR #5 on 2026-07-23 UTC. No submitted GitHub review was recorded; PR CI passed. A Phase 14 targeted review covered the Phase 3B persistence, transaction, and audit-immutability slices; see `review-phases-3a-5a.md` for scope and findings. |
| **Phase 4A** | Deterministic versioned feature extraction, synthetic-truth label definitions, immutable dataset snapshots, leakage-safe splitting, a model-independent predictor/evaluator contract, metrics, a deterministic benchmark runner, evaluation persistence, and a bounded read-only evaluation API | Implemented; merged via PR #6 on 2026-07-25 UTC. No submitted GitHub review was recorded; PR CI passed. The Phase 14 review record lists Phase 4A as out of scope: `review-phases-3a-5a.md`. |
| **Phase 4B** | A trained logistic-regression baseline through the existing predictor contract, a dedicated validation carve-out, sigmoid calibration with a documented fallback, bounded deterministic uncertainty/abstention, a safe plain-JSON model-artifact format, model-manifest and human-gated lifecycle governance, training persistence, a durable filesystem artifact store, a trusted artifact loader, CLI training/evaluation, and a bounded read-only API plus one trusted-model inference endpoint | Implemented; merged via PR #7 on 2026-07-27 UTC. No submitted GitHub review was recorded; PR CI passed. A Phase 14 targeted review covered the Phase 4B artifact-loader and lifecycle-governance slices; see `review-phases-3a-5a.md` for scope and findings. |
| **Phase 5A** | Evidence-corpus and retrieval foundation: a new, separate evidence-corpus domain model, deterministic chunking, a synthetic evidence-corpus generator, field-name-separated retrieval-evaluation ground truth, persistence, a deterministic dependency-free BM25-style lexical retriever, explanation construction, claims/citations and the human-review packet, retrieval evaluation, CLI, and a bounded read-only API. The Phase 14 review found stance is retrievable and used in ranked-item classification and review packets (F3); labels are drawn independently of document text, so metrics against them do not measure retrieval quality (F4). | Implemented; merged via PR #8 on 2026-08-08 UTC. No submitted GitHub review was recorded; PR CI passed. A Phase 14 targeted review covered the Phase 5A evidence-boundary and review-packet slices; see `review-phases-3a-5a.md` for scope and findings. |
| **Phase 6** | Constrained agentic analyst and deterministic verification: exactly one LLM-backed narrative-synthesis step over Phase 5A's already-trusted `HumanReviewPacket`, gated by exactly one deterministic 19-check `GroundingVerifier`; a provider-neutral, credential-optional `AnalystModelProvider` interface with a permanent deterministic default and an optional Anthropic adapter; sibling persistence and audit; fail-closed human-facing composition. See task breakdown below. | **Complete.** Tasks 6A–6F implemented and merged to `main` (PR #9); post-merge verification passed 2026-08-16; accepted via ADR-0014. |
| **Phase 7** | Analyst evaluation, benchmarking, and reproducibility: `backend/app/analyst_evaluation/` — deterministic synthetic evaluation cases, thirteen metric functions over Phase 6's own produced pipeline output, a file-based (non-persisted) benchmark runner and CLI, a fully deterministic end-to-end integration test, and an optional CI-mocked-by-default deterministic-vs-Anthropic comparison. Realizes ADR-0014's carried-forward Task 6G scope. See task breakdown below. | **Complete.** Tasks 7A–7F implemented. Defined by ADR-0015 (Accepted). |
| **Phase 8** | Human-review provenance and authority boundary: formally confirms the existing Phase 2 `HumanReview`/`app.review.workflow` mechanism as the permanent human-authority boundary (no duplicate decision aggregate); adds an optional `HumanReview.reviewed_packet_id` provenance link to the `HumanReviewPacket` a reviewer was looking at; widens `GetHumanReviewPacket` to resolve the current decision fresh (closing a build-time-snapshot staleness gap); adds `backend/scripts/complete_review.py` CLI parity for the review-write path; widens the existing `POST /assessments/{id}/reviews` route with the new optional field (no new mutating route); adds one migration (nullable FK column). See task breakdown below. | **Complete.** Tasks 8A–8F implemented. Defined by ADR-0016 (Accepted). |
| **Phase 9** | Audit hardening and integrity enforcement: extends the existing, already-proven PostgreSQL append-only trigger pattern (`audit_events`/`generation_attempts`/`verification_results`/`model_lifecycle_events`) to `human_reviews`; closes the pre-existing concurrent-terminal-review race (ADR-0016 D13) via a partial unique index scoped to terminal `ReviewStatus` values only, with constraint-aware error translation and a real-PostgreSQL concurrency regression; explicitly rejects cryptographic hash-chaining/signatures as unjustified against the project's actual threat model; no new API/CLI surface, no authentication change, no provider/frontend scope. See task breakdown below. | **Complete.** Tasks 9A–9D implemented. Defined by ADR-0017 (Accepted). |
| **Phase 10** | Operator dashboard: the project's first operator-facing, browser-based frontend (React/TypeScript/Vite) over the existing, unmodified backend API. Read-only first (assessment queue/detail, evidence/analyst/verification/provenance views), then a narrowly gated `HumanReview` mutation UI (`APPROVED`/`REJECTED`/`ESCALATED` only; `MODIFIED` deferred). Formally activates and resolves, for the read-only scope, ADR-0009's dashboard-phase authentication trigger. See task breakdown below. | **10A merged (PR #13). 10B merged (PR #14). 10C merged (PR #15). 10D merged (PR #16) — Task 10D.1 (assessment → review-packet discovery backend bridge) and Task 10D's own frontend UI composition (evidence/citations, analyst narrative, deterministic verification, provenance, audit history) are both merged to `main`.** Task 10E planning is complete (all three required reviews returned PASS). **Task 10E.1–10E.2 (ADR-0018 mutation-trust-boundary re-confirmation, and the narrow CORS methods widening from `GET`-only to `GET, POST` for the one already-existing `POST /assessments/{id}/reviews` route) are implemented and merged to `main` via PR #17.** **Task 10E.3–10E.4 (the approved-mutation frontend API helper, `frontend/src/api/reviews.ts`, and its replacement architecture-boundary test) are likewise implemented and merged to `main` via PR #17.** **Task 10E.5 (the `HumanReviewActionForm` two-phase edit→confirm review action surface, wired into `AssessmentDetailPage`'s Human Review section) is implemented and merged to `main` via PR #17.** It renders exactly the `APPROVED`/`REJECTED`/`ESCALATED` decision options (`MODIFIED`/`PENDING` remain absent), requires an explicit two-step confirmation, and gates its own visibility on the backend's terminal-decision set (`APPROVED`/`REJECTED`/`MODIFIED` finalize; `ESCALATED` does not) rather than on `latestReview === null`. It still calls no API: it does not import `reviews.ts`/`completeHumanReview`, issues no network request, and its confirmation callback only records a local, unsaved review intent in `AssessmentDetailPage` — it does not update `HumanDispositionSummary`, audit history, or the review packet. **Task 10E.6 (wiring `HumanReviewActionForm`'s confirmed intent to `completeHumanReview`, with duplicate-submission prevention, bounded 409/422/network/5xx handling, and the authoritative post-submit refresh of reviews/audit/review-packet state) is implemented and merged to `main` via PR #17.** **Task 10E is merged to `main` via PR #17, post-merge verified, and closed** — browser `HumanReview` mutation (`APPROVED`/`REJECTED`/`ESCALATED` via the one approved `POST /assessments/{id}/reviews` route) is now real on `main`, with human authority preserved. **Task 10F (accessibility closeout, cumulative integration/regression verification, and Phase 10 documentation closeout — 10F.1–10F.3) is merged to `main` via PR #18 (regular merge commit `42a7442`), post-merge verified, and closed.** Task 10F implementation, closeout validation, and post-merge verification are complete. **Phase 10 is merged to `main`, post-merge verified, and closed.** Defined by ADR-0018 (Accepted). |
| **Phase 11** | API contract hardening: completes and hardens the existing versioned `/api/v1` contract already substantially built out across Phases 3A–10 — closing pre-existing API documentation gaps, adding narrowly targeted HTTP-level regression coverage only where fresh evidence proves a real gap, and auditing frontend/backend contract drift for the routes the dashboard actually consumes. Introduces no new route, no versioning change, no trust-boundary change, no browser mutation surface, no authentication, and no CORS change. See task breakdown below. | **Tasks 11A–11C complete (11A/11B committed and pushed; 11C a read-only audit with zero file changes). Phase 11 is merged to `main` via PR #19, post-merge verified, and closed.** |
| **Phase 12** | Observability and operational hardening: bounded local operational visibility — structured application logging shared by FastAPI and CLI paths, an HTTP request correlation identifier, and a `GET /ready` readiness endpoint — without changing the system's trust boundary, domain authority, deployment posture, mutation surface, or operational scope. Introduces no new authentication, no new mutation surface, no external observability service or credential, no MCP exposure, and no production/public deployment. See task breakdown below. | **Tasks 12A–12E complete. Phase 12 is merged to `main` via PR #20, post-merge verified, and closed.** |
| **Phase 13** | Controlled agent/tool exposure: a local, stdio-only MCP adapter exposing a small, six-tool, read-only capability surface over the existing application-service boundary — no `HumanReview` mutation, no remote transport, no new trust boundary. See task breakdown below. | Defined by ADR-0020 (Accepted). **Tasks 13A–13E complete. Phase 13 is merged to `main` via PR #22, post-merge verified, and closed.** |
| **Phase 14** | Release readiness and closeout: security and contribution guidance, frontend CI, a local API container and benchmark report, and documentation current through Phase 13. It adds no product capability, schema, migration, or dependency. Defined by ADR-0026 (Accepted); run under ADR-0027 (Accepted). | **Complete** (closed out 2026-10-16). See the Phase 14 section below and the closeout record. |
| **Phase 15** | Pre-publication demo and UI/UX pass: a seeded demo of assessments awaiting human review (with the evidence, narrative, verification, and audit records the detail page shows; the seed never creates a human decision), a recorded UI/UX review, the fixes it ranks, a pre-public audit, and a README and screenshots current with them. It adds no route, schema, migration, dependency, or mutation surface. Defined by ADR-0028 (Accepted 2026-10-19). | **Work items complete** (15A to 15F, 2026-10-22); closes with the user's public-or-private decision. See the Phase 15 record. |
| **Phase 16** | The first real public dataset, for defensive vulnerability prioritization: read-only ingestion of CISA KEV (CC0), EPSS, and NVD CVE records into immutable, hashed snapshots and new record types labeled as real public data. No scoring change, no migration, no dependency, no raw data committed; the EPSS and NVD gates were cleared on 2026-10-22 when the user approved the data notices. Defined by [ADR-0029](adr/0029-define-phase-16-first-real-public-dataset-vulnerability-prioritization.md) (Accepted 2026-10-21). | **Closed 2026-11-25 by the user.** 16A to 16E done: the safety amendment and data notices (approved 2026-10-22), the record types and strict parsers, the fetcher, the read-only loader and count-only summary, and the evaluation design note. The one later addition, the EPSS history archive, passed its gate 2026-11-25 (ADR-0029 amendment). Evidence in [phase-16/closeout.md](phase-16/closeout.md). Fetching real data stays the user's own step. |
| **Phase 17** | Offline evaluation of vulnerability prioritization against real outcomes: a leak-free harness that measures four public baselines (random, CVSS, EPSS as of the prediction date, the vendor's prior KEV rate) against CISA KEV additions on the Phase 16 snapshots. Research only: no scoring, assessment, dashboard, API, or model change. Defined by [ADR-0031](adr/0031-define-phase-17-offline-evaluation-against-real-outcomes.md) (accepted by the user's merge of #184, 2026-11-24), from the [design note](phase-17/design-note.md). | **Closed 2026-11-25 by the user.** 17A to 17E done (#184 to #194): the dataset builder and leak scan, the four baselines and metrics, the runner and report, the EPSS archive gate (passed 2026-11-25), the development runs and the one holdout run. Results are in [phase-17/closeout.md](phase-17/closeout.md) (leakage-rule table, exit-criteria check, review passes); the real-data reports stay local. The finding: all three non-random baselines beat the random floor on development and holdout, but their order is not stable and the data do not separate them; no result supports operational use. The holdout is used; any later evaluation needs a new one. A learned model, the whole-backlog population, and any dashboard use of these results are later ADRs. |
| **Phase 18** | Passive network asset import and a topology view (defensive, local, opt-in): import the owner's own network observations from files (Nmap XML, then a CSV asset list) into local hashed records, derive deterministic explained statuses, match to the Phase 16 public vulnerability data, and show a topology graph with an equivalent table. Sends no packet; off by default (`NETWORK_DISCOVERY_MODE`); active scanning is deferred to a later ADR. Defined by [ADR-0030](adr/0030-define-phase-18-passive-network-asset-import-and-topology.md) (Accepted 2026-11-20). | **Closed 2026-11-25 by the user.** 18A to 18H done. Sends no packet; active scanning, a pre-built KEV index, and multi-user authentication stay deferred to later ADRs. |
| **Phase 19** | A SCAN button that runs Nmap against the owner's own network (active, local, opt-in): detect and confirm the local subnet, two fixed profiles (Quick and Standard), a progress bar and Cancel, the result saved as a new import and assessed, behind four protection layers (loopback, origin, per-session token, confirmation and one scan at a time). The user installs Nmap; the application never bundles it and never elevates. Needs a pre-built vulnerability index first. Defined by [ADR-0032](adr/0032-define-phase-19-scan-button-active-nmap-scan-of-the-owners-own-network.md) (accepted by the user's merge of #197, 2026-11-26). | **Complete 2026-12-20.** Accepted 2026-11-26; every work item is merged. |

## Phase 14 — release readiness and closeout

ADR-0026 (Accepted 2026-10-15) defines Phase 14; ADR-0027 (Accepted
2026-10-15) defines its two-lane workflow. Phase 14 adds no product
capability, schema, migration, or dependency. Work items and landing status:

- **14A:** C3's targeted review merged in PR #68, recording 25 findings (F1–F25); see promoted-finding status below. X3's Phase 3A–5A status record merged in PR #74.
- **14B:** C2's synthetic PostgreSQL seed command merged in PR #67.
- **14C:** X4's documentation closeout merged in PR #81.
- **14D:** X1's security policy, contribution guide, and MIT license merged in PR #74.
- **14E:** X2's frontend CI and production dependency audit landed in PR #75, merged by the user because the workflow file is a retained class.
- **14F:** C4's API container and fixed-seed benchmark report merged in PR #73; Docker validation and local/container benchmark-hash comparison passed.
- **V2-3:** C1 (PR #66) demonstrated a defect and fixed it: `PostgresUnitOfWork.__aenter__` left its session unclosed when `begin()` raised (the new test failed on the old code). The practical impact was low because `begin()` acquires no connection. C7 (PR #70) applied the same guard to the four sibling unit-of-work classes and `open_phase5a_bundles`.
- **Promoted findings:** C7 (F11) merged in PR #70; C5 (F1) merged in PR #71; C6 (F2) merged in PR #72.
- **C8:** the `demo_app_factory` fix merged in PR #79; its README command served `/docs` and `/ready` with HTTP 200.

The accepted C5 gap is that there is no model-scoped audit read route.
Approval history is readable through `GET /api/v1/models/{model_id}/lifecycle`;
the audit route and MCP tool take an assessment id. A model-scoped audit route
is a follow-up outside this phase. Phase 14 was closed out on 2026-10-16 after
every ADR-0026 D5 exit criterion and D4 non-goal was checked against `main`; the
evidence and the accepted follow-ups are in the
closeout record.

## Phase 3A — application and API layer

Phase 3A introduces the application-service and API boundary **without any
database**. It defines the repository *contracts* and validates them against
in-memory adapters, so application behaviour and repository semantics are
testable before database infrastructure exists.

In scope:

- Application services composing the existing pure functions in
  `backend/app/{scoring,review,audit,orchestration}`.
- Repository protocols (interfaces), following the interface-before-provider
  precedent already set by `RiskModel`
  (`backend/app/scoring/interfaces.py`, ADR-0003).
- In-memory repository adapters implementing those protocols.
- A FastAPI interface, per ADR-0002's decision that backend modules are
  "composed in-process within a single FastAPI application".
- Typed transport schemas (request/response DTOs), kept distinct from the
  frozen domain models in `backend/app/schemas/`.
- Dependency injection wiring services and adapters into the API.
- Application and API tests.

Explicitly **not** in Phase 3A: any database, ORM, migration tool, container
runtime, or authentication mechanism.

## Phase 3B — persistence

Phase 3B replaces the in-memory adapters with persistent ones behind the
*same* repository protocols defined in Phase 3A, so the application and API
layers do not change when the database arrives.

In scope: PostgreSQL, SQLAlchemy, Alembic, Docker Compose, persistent
repository adapters, transaction boundaries, and database integration tests.

Phase 3B also owns the database-level audit-immutability enforcement left
open by ADR-0004.

## Why 3A precedes 3B

The Phase 2 modules are pure functions over caller-supplied state with no
persistence and no global state (see `architecture.md`). Nothing in them
requires a database to exist before a repository layer can be defined.
Defining the contracts first — and validating them against in-memory
adapters — means the persistence phase supplies a new implementation of an
already-tested interface rather than driving the interface's design.

See [`adr/0009-phase-3-split-application-layer-before-persistence.md`](adr/0009-phase-3-split-application-layer-before-persistence.md)
for the full decision record, [`api-v1.md`](api-v1.md) for the HTTP contract
Phase 3A delivered, and [`architecture.md`](architecture.md) for how the new
layers fit together.

## Phase 4A — feature engineering, dataset governance, and predictive evaluation foundation

Phase 4A builds the evaluation-first foundation for future predictive
models, before any such model exists: deterministic versioned feature
extraction, label definitions derived from synthetic scenario ground truth
(never from the existing deterministic assessment's own output), immutable
and reproducible dataset snapshots with full lineage, leakage-safe
scenario-level temporal splitting, a model-independent predictor/evaluator
contract (with the existing deterministic `RiskModel` as its first
implementation), classification/ranking/calibration/abstention/subgroup
metrics, a pure deterministic benchmark runner, the application services and
PostgreSQL persistence needed to record benchmark output, and a small
read-only evaluation API.

Phase 4A does not introduce any trained or statistical model, LLM
integration, real-world data ingestion, or autonomous operational behavior.
See [`adr/0011-define-phase-4a-evaluation-foundation.md`](adr/0011-define-phase-4a-evaluation-foundation.md)
for the full decision record, including the data-model and leakage/
disclosure boundaries that shape what "feature" means in this phase.

## Phase 4B — trained baseline models, calibration, uncertainty, and model-artifact governance

Phase 4B introduces the project's first real trained model — logistic
regression, fit through Phase 4A's existing, unmodified predictor
contract — together with probability calibration, bounded uncertainty and
abstention, and the project's first model-artifact trust boundary. It adds
a dedicated deterministic validation carve-out (`validation_tune` /
`validation_calibration` / `validation_policy`) inside Phase 4A's existing
`VALIDATION` split, sigmoid calibration with a documented no-calibration
fallback, deterministic threshold selection, bounded explainable
abstention checks, a safe plain-JSON artifact format (no pickle/joblib/
skops anywhere), a model manifest and model card, a hybrid append-only
lifecycle-event log with a human-approval gate, training persistence, and
a bounded read-only API plus exactly one trusted-model inference
endpoint.

Phase 4B does not introduce a second trainable algorithm, isotonic
calibration, automated retraining or promotion, authentication, or any
HTTP endpoint that mutates model lifecycle state. See
[`adr/0012-define-phase-4b-trained-baseline-models.md`](adr/0012-define-phase-4b-trained-baseline-models.md)
for the full decision record, including the safety-and-scope
reaffirmation and model-artifact trust boundary that govern this phase,
and [`model-governance.md`](model-governance.md) for the practical
reference on artifact-root configuration, the trusted registration/loading
sequence, and the canonical JSON artifact format.

## Phase 5A — evidence corpus, retrieval, and explanation foundation

Phase 5A introduces a new, separate, retrievable fictional evidence corpus
(`EvidenceDocument`/`EvidenceChunk`/`EvidenceCorpusManifest`), distinct
from the existing Phase 2 `EvidenceItem`, together with deterministic
chunking, a sibling synthetic generator, a metadata-visibility
classification registry, and retrieval-evaluation ground truth
(`RetrievalGroundTruthLabel`) separated from retrieval interfaces. The
Phase 14 review found that isolation is enforced on field names only: stance
is retrievable, attached to ranked items as classification, and counted in
review packets (F3). Because stance is drawn independently of document text,
precision, recall, and nDCG against these labels do not measure retrieval
quality (F4; inferred from generator code, benchmark not run). See
`review-phases-3a-5a.md`.

The implementation merged in PR #8; no submitted GitHub review was recorded. The Phase 14 targeted review covered only the 5A evidence-boundary and human-review-packet slices, as described in the status table above and `review-phases-3a-5a.md`.

It is decomposed into seven tasks, each planned separately:

- **Task 5A-1 — evidence-corpus schemas, chunking, and generation.**
  Implemented. Delivers
  `backend/app/schemas/evidence_corpus.py`,
  `backend/app/schemas/retrieval_evaluation.py`,
  `backend/app/schemas/metadata_visibility.py`,
  `backend/app/schemas/content_safety.py`,
  `backend/app/retrieval/chunking.py`, and
  `backend/synthetic_data/generators/evidence_corpus_generator.py`, plus
  their unit tests.
- **Task 5A-2A — evidence-corpus persistence.** Implemented. ORM mappings, repositories, an Alembic migration, and
  unit-of-work integration for exactly Task 5A-1's three schemas
  (documents, chunks, manifests); in-memory and PostgreSQL tests.
- **Task 5A-2B — retrieval-configuration, retrieval-run, and
  evidence-bundle persistence.** Implemented. Defines the
  `RetrievalConfiguration`/`RetrievalFilterSpecification`/`RetrievalRun`/
  `EvidenceBundle` schemas (`backend/app/schemas/retrieval.py`) and their
  tables (`retrieval_configs`, `retrieval_runs`, `retrieval_results`,
  `evidence_bundles`), round-trip-tested ahead of Task 5A-3's real
  retriever; rollback/immutability/migration/repository tests. Never
  persists `RetrievalGroundTruthLabel` (reserved for Task 5A-5) — this is
  the persistence query-shape layer of the evaluation-truth-isolation
  test, structurally separate from the corpus repository built in 5A-2A.
- **Task 5A-3 — retriever, query builder, and bundle construction.**
  Implemented. Implements the deterministic,
  dependency-free, in-process BM25-style lexical ranker decided in
  ADR-0013 (resolving the retrieval-similarity-method question previously
  tracked in `open-questions.md`; fixed `k1=1.5`/`b=0.75` textbook
  constants, versioned as `ranking_config_version`), the `Retriever`
  protocol (`backend/app/retrieval/interfaces.py`) and its sole
  implementation `LexicalRetriever` (`backend/app/retrieval/lexical.py`),
  deterministic query construction (`backend/app/retrieval/query.py`) and
  text normalization/tokenization (`backend/app/retrieval/normalization.py`),
  the widened `EvidenceChunkRepository.list_candidates` filtering-before-
  ranking method, and the two `backend/app/services/retrieval.py`
  application services — `RetrieveEvidenceForScenario` (non-persisting
  query) and `CreateEvidenceBundleForScenario` (state-changing command,
  audited) — with hand-pinned tests against a hand-computed BM25 fixture
  (`backend/tests/fixtures/retrieval/bm25_fixtures.py`).
- **Task 5A-4A — explanation construction.** Implemented.
  Deterministic logistic-regression and rules-baseline explanations
  (`backend/app/explanation/logistic_explainer.py`,
  `backend/app/explanation/rules_explainer.py`,
  `backend/app/explanation/packet.py`), the `ExplanationPacket`/
  `FeatureContribution`/`RuleExplanationComponent` schemas
  (`backend/app/schemas/explanation.py`) and their three-table persistence
  (`explanation_runs`, `feature_contribution_records`,
  `rule_explanation_components`), the `ExplainTrustedPrediction`/
  `ExplainDeterministicAssessment` application services; focused unit,
  contract, and migration tests.
- **Task 5A-4B — claims, citations, and the human-review packet.**
  Implemented. `AnalysisClaim`/`EvidenceCitation`/
  `ClaimEvidenceLink`/`HumanReviewPacket` schemas
  (`backend/app/schemas/claims.py`) and their four-table persistence
  (`claims`, `citations`, `claim_evidence_links`, `human_review_packets`);
  deterministic, rule-based construction of human-readable supporting/
  contradicting claims from a retrieved bundle and explanation packet via
  `BuildHumanReviewPacket`; never reads retrieval-evaluation ground truth;
  citation-integrity, contradicting-evidence-preservation, and persistence
  tests.
- **Task 5A-5 — retrieval evaluation, CLI, and bounded read-only API.**
  Implemented. `RetrievalEvaluationResult` schema addition
  (`backend/app/schemas/retrieval_evaluation.py`) alongside Task 5A-1's
  already-defined `RetrievalGroundTruthLabel`; the checksum-free
  `retrieval_evaluation_results`/`retrieval_ground_truth_labels` tables and
  their repositories (`RetrievalEvaluationRepository`/
  `RetrievalGroundTruthRepository` — the latter is the one component
  authorized to read retrieval-evaluation ground truth, mirroring Phase
  4A's `BenchmarkRunner` design); the pure `backend/app/retrieval_evaluation/`
  metrics package (Recall@K, Precision@K, MRR, nDCG, relevant-evidence
  coverage, contradicting-evidence recall, citation precision/recall,
  unsupported-claim count, evidence-source diversity, retrieval latency);
  `RunRetrievalBenchmark`/`GetRetrievalEvaluationResult`; nine CLI scripts
  under `backend/scripts/` (five state-changing, four read-only) that are
  the first CLI entry points over Tasks 5A-2A/5A-3/5A-4A/5A-4B's
  previously CLI-less services; five read-only HTTP route modules
  (`backend/app/api/v1/routes/{evidence,evidence_bundles,explanations,
  review_packets,retrieval_evaluation}.py`, GET only, decision W.5 — no
  bounded POST retrieval/benchmark-trigger endpoint exists); an end-to-end
  synthetic-workflow integration test; the full section-S test matrix; and
  this documentation sync.

Tasks 5A-2A through 5A-5 each require their own approved
plan before it begins; ADR-0013 defines their
scope and boundaries but does not itself authorize starting them. See
[`adr/0013-define-phase-5a-evidence-retrieval-and-explanation.md`](adr/0013-define-phase-5a-evidence-retrieval-and-explanation.md)
for the full decision record, including the evaluation-truth isolation
boundary, content-safety boundary, and the deterministic
retrieval-similarity-method decision.

## Phase 6 — constrained agentic analyst and deterministic verification

Phase 6 adds exactly one LLM-backed reasoning step, gated by exactly one
deterministic verifier, over Phase 5A's already-trusted `HumanReviewPacket`/
`AnalysisClaim`/`EvidenceCitation` records. It is decomposed into six tasks:

- **Task 6A** — provider-neutral `AnalystModelProvider` interface and
  generation contracts (`AnalystGenerationRequest`/`AnalystGenerationResult`),
  environment configuration (`ANALYST_PROVIDER`/`ANTHROPIC_API_KEY`/
  `ANALYST_MODEL_ID`/`ANALYST_PROMPT_TEMPLATE_PATH`), and the
  `AnalystOutput`/`GenerationAttempt` schema family.
- **Task 6B** — context/prompt construction. Deterministic context builder
  (`backend/app/analyst/context_builder.py`) assembling a bounded
  `AnalystGenerationRequest` in a fixed priority order, plus checked-in,
  checksum-verified prompt templates (`backend/app/analyst/prompts.py`).
- **Task 6C** — verification. `GroundingVerifier`
  (`backend/app/analyst/verifier.py`), a pure function implementing all
  nineteen `VerificationCheckId` checks.
- **Task 6D** — persistence. A sibling `AnalystRepositoryBundle`
  (`backend/app/db/analyst_models.py`, `backend/app/repositories/analyst_*.py`,
  `backend/app/adapters/memory_analyst.py`,
  `backend/app/adapters/postgres/analyst_*.py`) with database-level
  append-only enforcement on `generation_attempts`/`verification_results`.
- **Task 6E** — workflow orchestration. `AnalystAgent`
  (`backend/app/analyst/agent.py`), the five-stage in-memory pipeline
  (mint attempt id and build context, construct/validate the configured
  provider, call it, hydrate `AnalystOutput`, verify), plus
  `backend/app/services/analyst.py` (persistence, audit, the CLI/API
  surfaces) and the fail-closed default-composition gate in
  `backend/app/services/review_packet.py`.
- **Task 6F** — optional Anthropic adapter. `AnthropicAnalystProvider`
  (`backend/app/analyst/providers/anthropic.py`), selected only via
  `ANALYST_PROVIDER=anthropic`, an optional `pyproject.toml` extra (not a
  core dependency).

`DeterministicTemplateAnalystProvider` is the permanent, credential-free
default; the repository boots, tests, and demonstrates successfully with
this provider and no external credential of any kind. Narrative generation
is CLI-only (`backend/scripts/generate_analyst_narrative.py`); the API adds
only bounded `GET` routes (`backend/app/api/v1/routes/analyst.py`). See
[`adr/0014-define-phase-6-constrained-agentic-analyst-and-deterministic-verification.md`](adr/0014-define-phase-6-constrained-agentic-analyst-and-deterministic-verification.md)
for the full decision record, including the four-stage generation-attempt
lifecycle, the diagnostic-message construction contract, and the
evaluation-truth isolation boundary that governs Phase 7's design.

ADR-0014's own "Evaluation-truth isolation" section named a seventh task,
**Task 6G** — an `app/analyst_evaluation/` benchmark package — as the sole
future component permitted to read evaluation ground truth. Task 6G was
not implemented as part of Phase 6; its scope was carried forward,
redesigned, and versioned as **Phase 7** (ADR-0015). This does not mean
Phase 6 was incomplete or incorrectly merged — Phase 6's implemented 6A–6F
scope is complete and accepted; the evaluation work was always intended as
a separate, later phase.

## Phase 7 — analyst evaluation, benchmarking, and reproducibility

Phase 7 measures the already-built, already-trusted Phase 6 pipeline. It
introduces no new provider, no new verifier check, no new persisted
database table, and no new production code path — only a new package,
`backend/app/analyst_evaluation/`, and file-based (gitignored) benchmark
artifacts under `backend/.artifacts/analyst_evaluation/`. It was
decomposed into six tasks, each requiring its own approved
plan before implementation began:

- **7A — Documentation and Phase 6 ADR closeout.** Docs-only: `README.md`,
  `docs/roadmap.md`, `docs/architecture.md`, `docs/open-questions.md`,
  `docs/safety-and-scope.md`. **Complete.**
- **7B — Evaluation contracts and synthetic case set.** `AnalystEvaluationCase`,
  a deterministic case-construction helper, and the evaluation/production
  isolation boundary test. **Complete.**
- **7C — Metrics.** Thirteen pure metric functions
  (`backend/app/analyst_evaluation/metrics.py`) over a completed benchmark
  run's collected results. **Complete.**
- **7D — Benchmark runner and CLI.** `backend/app/analyst_evaluation/benchmark.py`
  and `backend/scripts/run_analyst_benchmark.py`, producing a reproducible
  `AnalystBenchmarkManifest` with a deterministic result hash. **Complete.**
- **7E — End-to-end deterministic integration test.**
  `backend/tests/integration/test_end_to_end_agentic_workflow.py`, spanning
  the full pipeline from synthetic scenario generation through the
  human-facing composition-eligibility decision. **Complete.**
- **7F — Optional deterministic-vs-Anthropic comparison.**
  `backend/app/analyst_evaluation/comparison.py` and a `--compare-anthropic`
  CLI mode on `run_analyst_benchmark.py`; mocked in CI by default, real
  calls are explicit, local, and credential-gated. **Complete.**

`GroundingVerifier` was not touched by Phase 7 — no redesign, no twentieth
check. No evaluation database tables, repositories, migrations, or
`UnitOfWork` were added; a benchmark report is a reproducible research
artifact, not authoritative operational state. This closes out ADR-0014's
carried-forward Task 6G scope in full. See
[`adr/0015-define-phase-7-analyst-evaluation-benchmarking-and-reproducibility.md`](adr/0015-define-phase-7-analyst-evaluation-benchmarking-and-reproducibility.md)
for the full decision record, including the nine approved metrics, the
deterministic-result-hash definition, and the evaluation/production
isolation boundary.

## Phase 8 — human-review provenance and authority boundary

Phase 8 does not build a new human-decision mechanism. A dedicated planning
session (2026-08-21) found that the roadmap's forward-looking "human
feedback module" intent is already substantially implemented: Phase 2's
`HumanReview`/`app.review.workflow`/`app.services.reviews`, persisted since
Phase 3B and HTTP-exposed since Phase 3A, already provides
approve/modify/reject/escalate authority over `Assessment`, and
`docs/architecture.md` already documents it as "the existing, unmodified
Phase 2 review workflow" through Phase 6 and Phase 7. ADR-0016 formally
confirms this as permanent (rejecting a second, duplicate decision
aggregate) and authorizes only the narrow, additive gap this planning
session actually found: a `HumanReview.reviewed_packet_id` provenance link
to the `HumanReviewPacket` a reviewer was looking at when deciding, a
current-decision-fresh read widening on `GetHumanReviewPacket` (closing a
staleness gap in the packet's own build-time-snapshot decision fields), one
new CLI script for the review-write path (which has never had one), one
widened existing HTTP route (no new mutating route), and one migration.

- **Task 8A — ADR + documentation contract.** `docs/adr/0016-define-phase-8-
  human-review-provenance-and-authority-boundary.md`, plus this section and
  the companion updates to `docs/architecture.md`, `docs/review-workflow.md`,
  `docs/safety-and-scope.md`, and `docs/open-questions.md`. **Complete.**
- **Task 8B — Schema, service, repository-interface, and error contract
  widening.** `HumanReview.reviewed_packet_id`; `CompleteAssessmentReview`/
  `GetHumanReviewPacket` optional-injection widening;
  `ReviewedPacketOwnershipError`. **Complete.**
- **Task 8C — Persistence.** One Alembic migration: a nullable
  `human_reviews.reviewed_packet_id` column, FK to
  `human_review_packets.packet_id`, and an index. Standalone Task 8C scope
  was absorbed into the combined Task 8B (schema/service/error/workflow
  contract widening plus persistence, delivered together, one migration) —
  see ADR-0016's "Decision" section amendment.
- **Task 8D — CLI.** `backend/scripts/complete_review.py`, CLI parity for
  the review-write path. `start_review.py`/`submit_for_review.py` are
  explicitly deferred, not required Phase 8 scope. **Complete.**
- **Task 8E — Read/API-surface widening.** Widen the existing
  `POST /assessments/{id}/reviews` request DTO and the `GET`
  review/review-packet response DTOs with the new optional field; no new
  route. **Complete.**
- **Task 8F — Tests and documentation closeout.** Unit, service,
  repository/contract, migration, CLI, API, and integration tests, plus the
  required machine-cannot-decide architecture-boundary test naming all four
  forbidden import targets (`app.review.workflow`,
  `app.orchestration.pipeline`, `app.services.reviews`, `ReviewRepository`).
  **Complete.**

Each task past 8A requires its own approved plan before it begins, exactly as ADR-0013 required for Phase 5A
and ADR-0014 for Phase 6. See
[`adr/0016-define-phase-8-human-review-provenance-and-authority-boundary.md`](adr/0016-define-phase-8-human-review-provenance-and-authority-boundary.md)
for the full decision record.

## Phase 9 — audit hardening and integrity enforcement

A dedicated planning session (2026-08-24) found that most of what "audit
hardening" could mean is already implemented, already tested, and already
documented: `AuditEvent` is frozen and append-only at both the
application-repository layer (ADR-0004) and, for four tables
(`audit_events`, `generation_attempts`, `verification_results`,
`model_lifecycle_events`), at the PostgreSQL layer via an identical,
already-proven trigger pattern; domain-mutation writes and their required
audit-event append already commit or roll back together in one database
transaction on both the HTTP and CLI paths. ADR-0017 formally records
this and authorizes only the two concrete, genuinely unaddressed gaps the
planning session found: `human_reviews` lacks the database-level
append-only trigger the four analogous tables already carry, and the
concurrent-terminal-review race ADR-0016 D13 disclosed but did not fix
remains open. ADR-0017 explicitly rejects cryptographic hash-chaining and
signature-based mechanisms as unjustified against this project's actual,
accurately-stated threat model.

- **Task 9A — ADR + threat model + scope lock.** `docs/adr/0017-define-
  phase-9-audit-hardening-and-integrity-enforcement.md`, plus this
  section. Documents current guarantees, the bounded threat model, the
  hash-chain/signature rejection, and approves Tasks 9B and 9C. No
  runtime behavior added. **Complete.**
- **Task 9B — Database-level append-only enforcement for
  `human_reviews`.** One Alembic migration extending the existing
  PL/pgSQL trigger pattern (function + `BEFORE UPDATE OR DELETE FOR EACH
  ROW` trigger + `BEFORE TRUNCATE FOR EACH STATEMENT` trigger) to
  `human_reviews`, mirroring `f67b4e782d5f_audit_immutability.py`
  exactly; Postgres tests proving INSERT still succeeds through the real
  application layer and UPDATE/DELETE/TRUNCATE are rejected. **Complete.**
- **Task 9C — Terminal-review concurrency integrity.** One Alembic
  migration adding a partial unique index over `human_reviews
  (assessment_id)` scoped to terminal `ReviewStatus` values only
  (`ESCALATED` remains unconstrained, non-terminal, and repeatable);
  constraint-aware unique-violation translation in
  `PostgresReviewRepository.add` distinguishing this new violation from
  the existing primary-key-collision case; a real-PostgreSQL,
  deterministic (non-sleep-based) concurrency regression test.
  Independent of Task 9B. **Complete.**
- **Task 9D — Integration and documentation closeout.** Synchronizes
  README, `docs/architecture.md`, `docs/safety-and-scope.md`, and
  `docs/open-questions.md` with the now-shipped 9B/9C; appends a
  one-line pointer from ADR-0016 D13 to ADR-0017 (D13's own text is not
  rewritten); full-suite regression closeout. Documentation synchronization
  and cumulative regression closeout only — delivers no new capability of
  its own. **Complete.**

Each task past 9A requires its own approved plan before it begins, exactly as ADR-0013 required for
Phase 5A, ADR-0014 for Phase 6, and ADR-0016 for Phase 8. See
[`adr/0017-define-phase-9-audit-hardening-and-integrity-enforcement.md`](adr/0017-define-phase-9-audit-hardening-and-integrity-enforcement.md)
for the full decision record.

## Phase 10 — operator dashboard

Phase 10 is the project's first operator-facing, browser-based frontend —
and the first component that runs as an untrusted browser client rather
than a trusted local process or test harness. It is decomposed into six
tasks, each requiring its own approved plan before it begins, exactly as ADR-0013 required for
Phase 5A, ADR-0014 for Phase 6, ADR-0016 for Phase 8, and ADR-0017 for
Phase 9:

- **10A — Architecture / ADR / browser trust-boundary decisions.**
  Docs-only: `docs/adr/0018-define-phase-10-dashboard-architecture-and-
  browser-trust-boundary.md`, plus this section and the companion updates
  to `docs/architecture.md`, `docs/safety-and-scope.md`,
  `docs/open-questions.md`, and `docs/api-v1.md`. Formally activates and
  resolves, for a local-only read-only dashboard, ADR-0009's
  dashboard-phase authentication-revisit trigger. No frontend code, no
  backend runtime change, no dependency, no migration. **Merged (PR #13).**
- **10B — Frontend scaffold, read-only shell, and CORS implementation.**
  New `frontend/` tree (React + TypeScript + Vite); the narrow,
  non-wildcard local-development CORS policy ADR-0018 D9 approves,
  implemented in `backend/app/api/app.py` with its own dedicated backend
  test and a full backend regression run. **Complete.**
- **10C — Assessment queue and detail views.** Read-only; composes from
  existing `GET` routes only, per ADR-0018 D17. **Complete. Merged (PR
  #15).**
- **10D — Evidence, analyst, verification, and provenance views.**
  Read-only; evidence/citations, analyst narrative (with
  `AGENT_NARRATIVE_UNAVAILABLE` handling), verification/grounding result,
  and audit/provenance timeline. **Complete. Merged (PR #16).** Planning
  found a genuine, narrow read-model gap under ADR-0018 D17's own
  stop-and-propose contingency: no `assessment_id`→`HumanReviewPacket`
  discovery path existed at the HTTP layer, despite
  `HumanReviewPacketRepository.get_for_assessment` already existing.
  **Task 10D.1 (the smallest possible read-only backend bridge closing
  that gap — one new service method, one new `GET
  /assessments/{assessment_id}/review-packet` route, no new DTO, no
  migration, no CORS change) was implemented on
  `phase-10-operator-dashboard` and merged to `main` as part of PR #16.**
  Task 10D's own UI composition (the evidence/citations/analyst
  narrative/verification/review-packet display this bridge unblocks)
  **was implemented on the same branch, alongside this backend bridge,
  and merged to `main` as part of the same PR #16.** The assessment detail page composes a
  bounded four-`GET` request DAG (the assessment gate, then in parallel
  `/reviews`,
  `/audit-events`, and `/review-packet`), with the packet's own inline
  claims/citations/analyst-output/verification-result composition meaning
  no per-evidence/per-claim network fan-out is needed. New page sections:
  "Review Packet Composition" (evidence/citations, analyst narrative with
  fail-closed `AnalystCompositionAvailability` handling, deterministic
  verification), "Provenance," and "Assessment Audit History." Human
  disposition continues to come exclusively from the existing
  `/reviews`-fed `HumanDispositionSummary` — `ReviewPacketSection` never
  renders the packet's own frozen `decision`/`reviewer_id`/`rationale`/
  `decided_at` snapshot fields or its `current_human_review` field. Each
  section fails independently; no section's absence blanks another.
- **10E — Gated `HumanReview` mutation UI.** `APPROVED`/`REJECTED`/
  `ESCALATED` only (`MODIFIED` deferred, ADR-0018 D7); begins only after
  re-confirming ADR-0018's mutation trust-boundary decision still applies.
  Full planning session complete (architecture/security/test reviewers all
  PASS). **10E.1–10E.2 implemented and merged to `main` via PR #17**: the
  ADR-0018 D9 trust-boundary re-confirmation amendment, and widening
  `backend/app/api/app.py`'s
  `_DASHBOARD_ALLOWED_METHODS` from `["GET"]` to `["GET", "POST"]` for the
  one already-existing `POST /assessments/{id}/reviews` route — zero new
  route, zero DTO/migration change, zero frontend change. **10E.3–10E.4
  implemented and merged to `main` via PR #17**: the approved-mutation frontend API helper
  (`frontend/src/api/reviews.ts`'s
  `completeHumanReview`, the sole production caller of the one approved
  `POST /assessments/{id}/reviews` route; `MODIFIED`/`revised_assessment`
  excluded from its public request type) and its test coverage, plus the
  replacement approved-mutation architecture-boundary test
  (`frontend/src/test/architecture/approved-mutation-boundary.test.ts`,
  superseding the retired `no-mutation-boundary.test.ts`). **10E.5
  (`HumanReviewActionForm`, a two-phase edit→confirm review action surface
  wired into `AssessmentDetailPage`'s Human Review section) is implemented
  and merged to `main` via PR #17.** It renders exactly the
  `APPROVED`/`REJECTED`/`ESCALATED` decision options (`MODIFIED`/`PENDING`
  remain absent), requires an explicit two-step confirmation, and gates its
  own visibility on the backend's terminal-decision set
  (`APPROVED`/`REJECTED`/`MODIFIED` finalize; `ESCALATED` does not) rather
  than on `latestReview === null`. It still calls no API: it does not
  import `reviews.ts`/`completeHumanReview`, issues no network request, and
  its confirmation callback only records a local, unsaved review intent in
  `AssessmentDetailPage` — it does not update `HumanDispositionSummary`,
  audit history, or the review packet. **10E.6 (wiring that confirmed
  intent to `completeHumanReview`, with duplicate-submission prevention,
  bounded 409/422/network/5xx handling, and the authoritative post-submit
  refresh) is implemented and merged to `main` via PR #17.** The
  wiring dispatches exactly one `POST` per explicit confirmation (never on
  load, decision selection, entering confirmation, or any refresh),
  guarded by `reviews.ts`'s fail-closed runtime decision check
  (`SUPPORTED_REVIEW_DECISIONS`/`isSupportedReviewDecision`, which rejects
  before ever calling `apiFetch` for a runtime-forged, unsupported decision
  value). A successful response is never used as authoritative UI state
  directly: `AssessmentDetailPage` refetches reviews (authority-gating —
  the form stays unavailable until this specific refresh succeeds),
  audit-events, and the review packet in parallel afterward. 409 conflicts
  (`assessment_already_finalized`, `terminal_review_conflict`,
  `non_monotonic_review_timestamp`) trigger this same automatic
  authoritative refresh with bounded, code-specific copy. 422 returns the
  form to editing with a bounded message and no state change. Network/
  timeout failures and 5xx responses are both treated as ambiguous (never
  asserted as a definite failure) and require an explicit, GET-only manual
  refresh before another submission. No automatic retry of the mutation
  exists anywhere. Task 10E is merged to `main` via PR #17, post-merge
  verified, and closed.
- **10F — Accessibility, integration, and closeout.** Axe-based automated
  accessibility checks (locked as a requirement by ADR-0018 D15), a
  frontend vitest suite, and cumulative documentation/regression closeout.
  **Task 10F.1 (bounded handling for a non-`ApiError` exception escaping
  `completeHumanReview` mid-submission, treated as the same kind of
  ambiguous, never-a-definite-failure outcome as the existing network/5xx
  ambiguity states) is implemented and committed on
  `phase-10-accessibility-integration-closeout`.** **Task 10F.2 (hardened
  Phase 10 HumanReview integration coverage: dedicated
  `terminal_review_conflict` coverage, assessment-ID-transition-while-
  mutation-non-idle coverage, an ESCALATED-to-terminal round-trip, a
  composed queue-to-detail navigation test, Reject/Escalate payload-
  symmetry coverage, a logical double-submit guard test, a genuine
  `userEvent.tab()` keyboard-traversal test, and extraction of a pure,
  shared `frontend/src/domain/reviewDecisions.ts` review-decision contract
  out of `reviews.ts`/`HumanReviewActionForm.tsx`, plus a strengthened
  architecture import-boundary test) is implemented and committed on the
  same branch.** **Task 10F.3 (accessibility closeout, cumulative
  integration/regression verification, and Phase 10 documentation
  closeout) is implemented on the same branch:** a direct `jest-axe`
  assertion was added for `NotFoundPage` (the one independently reachable
  page that previously had no direct automated accessibility coverage,
  rendered here in its realistic `AppShell`-wrapped routing context), and
  the existing Task 10F.1 unexpected-non-`ApiError`-ambiguity regression
  test was extended with a direct `jest-axe` assertion (the one mutation
  state that previously only had indirect/adjacent coverage via the
  separately-asserted network-ambiguity axe test). Every other Phase 10
  interactive component/page/state was confirmed to already carry direct
  or genuine indirect automated accessibility coverage; no redundant test
  was added merely to raise a file's test count. `docs/api-v1.md`'s error
  table gained the previously-missing `terminal_review_conflict` row
  (ADR-0017 Task 9C's pre-existing 409 behavior; Task 10F did not
  introduce this error code). No production frontend source, backend
  source, dependency, or migration changed. **Task 10F is merged to
  `main` via PR #18 (regular merge commit `42a7442`), post-merge
  verified, and closed.**

**Task 10B may not begin until ADR-0018 is accepted and Task 10A is
merged/approved through this repository's normal process** — a hard
sequencing gate, not a soft recommendation. See
[`adr/0018-define-phase-10-dashboard-architecture-and-browser-trust-boundary.md`](adr/0018-define-phase-10-dashboard-architecture-and-browser-trust-boundary.md)
for the full decision record, including the CORS/CSRF/blind-cross-origin
residual-risk analysis, the human/machine state-separation rule, and the
full out-of-scope list.

## Phase 11 — API contract hardening

**Status: Tasks 11A, 11B, and 11C are complete. Phase 11 is merged to
`main` via PR #19, post-merge verified, and closed.** A dedicated planning session (2026-09-10)
found that this repository's own, previously-informal "API layer" intent —
an earlier, external plan describing a small set of illustrative routes
(`POST /scenarios`, `GET /assessments`, `POST /feedback`, `GET /audit`) —
has already been substantially superseded by the real, richer `/api/v1`
surface Phases 3A, 4A, 4B, 5A, 6, 8, 9, and 10 actually built: 30
OpenAPI-documented routes, mechanically pinned by
`backend/tests/api/test_http_health_and_openapi.py`'s exact-path-set and
no-mutating-verb-beyond-`POST` assertion. Route by route: synthetic
ingestion is already satisfied by the existing `POST /events`/`/evidence`/
`/entities` triad (a dedicated scenario-generation-trigger endpoint remains
explicitly foreclosed by this API's own "no seed endpoint, public or
administrative" rule, [`api-v1.md`](api-v1.md)); assessment retrieval is
already satisfied and exceeded by `GET /assessments`/`GET /assessments/{id}`/
`GET /assessments/{id}/review-packet`; human feedback is superseded by the
existing, richer `HumanReview` mutation (`POST /assessments/{id}/reviews`,
Phase 3A/8/9/10E) rather than needing a generic `/feedback` alias; and audit
retrieval is already satisfied by `GET /assessments/{id}/audit-events`. The
one genuine, evidence-backed gap this planning session found is
documentation completeness, not missing capability: `docs/api-v1.md`'s own
route table documents only about half of the 30 actual OpenAPI paths, and
its error-code table documents only about half of the roughly twenty-two
actually-registered exception handlers in
`backend/app/api/v1/errors.py` — both gaps the document's own prose already
self-acknowledges. This planning session's three required reviews (architecture, security, test) each returned PASS on the
objective and task decomposition below; a fourth, roadmap-only
reconciliation pass (this section) formally records that decomposition in
the canonical roadmap so implementation may be scoped.

**Objective:** complete and harden the existing versioned `/api/v1`
contract — close current API documentation gaps, add narrowly targeted
HTTP-level regression coverage only where fresh evidence proves a real
gap, and audit the frontend/backend contract for the routes the dashboard
already consumes — without creating a new API route, duplicating an
existing route, changing API versioning, changing the trust model,
exposing a new browser mutation surface, introducing authentication,
changing CORS, exposing MCP, adding live/operational data, or changing
`HumanReview` authority.

- **11A — API contract documentation closeout.** Bring
  [`api-v1.md`](api-v1.md) into alignment with the actual current API
  surface: complete the route inventory for every route family Phases
  4A/4B/5A/6/10D.1 already added (evaluation, training-runs/models,
  evidence/evidence-bundles/explanations, review-packets-by-id,
  retrieval-evaluation, analyst outputs/verification-results/
  generation-attempts) and complete the public error-code table for every
  actually-registered exception handler, using the document's own existing
  bounded/sanitized description convention. Expected file:
  `docs/api-v1.md` only. No route creation, no backend code change, no
  schema change, no API behavior change. Completion gate:
  `docs/api-v1.md` accurately matches the current versioned API/OpenAPI
  surface. **Complete.** `docs/api-v1.md` is aligned with the current
  OpenAPI surface: all 30 OpenAPI-documented paths and all 22 registered
  public error codes are now documented, using the document's existing
  bounded/sanitized description convention. No new route, no API behavior
  change, no dependency/migration change. Committed and pushed (`8dee1d7`,
  "Complete Phase 11 API contract documentation").
- **11B — Targeted HTTP error-contract regression hardening.** Add
  HTTP-level regression tests only for error mappings that a *fresh*
  repository grep, performed at implementation time, proves currently lack
  `backend/tests/api/` coverage — never from a stale planning-time example.
  This planning session's own worked example
  (`reviewed_packet_ownership_error`) was independently re-checked and
  found to already have HTTP-level coverage
  (`backend/tests/api/test_http_review_workflow.py`); `explanation_aggregate_error`
  had zero `backend/tests/api` hits at planning time and is the
  better-evidenced candidate, but 11B's own implementation must re-verify
  this against repository state at that time rather than trusting this
  note. No blanket one-test-per-error-code mandate, and no duplicate of an
  existing test. Potential files: one new or extended
  `backend/tests/api/test_*.py` file. No production backend change unless
  11B separately discovers and reports a genuine defect (which would then
  require its own separate approval, not a silent fix). Completion gate:
  every error mapping 11B actually adds coverage for is justified by fresh
  evidence and has exactly one meaningful, non-redundant HTTP-level
  regression test. **Complete.** A fresh repository-state error-mapping
  coverage audit was performed at implementation time; five meaningful,
  non-redundant HTTP-level regression tests were added across
  `backend/tests/api/{test_http_review_workflow,test_model_inference_endpoint,
  test_phase_5a_read_routes}.py`, bringing the API test suite to 210
  passing tests. The OpenAPI path surface is unchanged (still 30 paths);
  no production backend, route, or DTO/schema change was made. Error
  mappings genuinely unreachable via HTTP, or requiring an artificially
  forced condition to trigger, were left uncovered rather than
  manufacturing a test for them. Committed and pushed (`0f65718`, "Harden
  Phase 11 HTTP error contract coverage").
- **11C — Frontend/backend API contract drift audit.** A read-only
  comparison of the frontend's hand-written TypeScript API contracts
  against the backend DTOs, scoped to the routes the dashboard actually
  consumes (assessments list, assessment detail, reviews list, `HumanReview`
  create, audit events, review packet). Expected file changes: none by
  default — this is an audit, not a fix. Any discovered drift is reported,
  not silently corrected under 11C; a genuine fix requires its own,
  separately approved follow-up. No generated client, no OpenAPI code
  generation, no new frontend dependency, no broad frontend refactor.
  Completion gate: a contract-drift report classifying every consumed
  route as MATCH, DRIFT, or INTENTIONAL DIFFERENCE. **Complete.** All 7
  production-consumed routes (the 6 planned routes plus the pre-existing
  `/health` client) were audited field-by-field against the actual backend
  DTOs. Result: zero actionable drift, and exactly one intentional, safe
  narrowing — the `HumanReview`-create frontend request is deliberately
  narrower than the backend's request contract (excludes
  `revised_assessment`, restricts `decision` to
  `APPROVED`/`REJECTED`/`ESCALATED`, enforced by a fail-closed runtime
  guard). A historical `MODIFIED` `HumanReview` remains representable on
  read; it is not browser-creatable. The `POST` mutation's response type
  is contract-accurate but, per existing Task 10E policy, is not treated
  as live UI authority — `GET /assessments/{id}/reviews` remains the sole
  live `HumanReview` disposition source. A read-only audit: zero file
  changes, so it carries no commit of its own.

**Explicitly out of scope for Phase 11**, deferred to their own,
separately-approved future work: MCP exposure (the roadmap's existing
"Later phases | MCP exposure | Not yet defined" placeholder remains
undefined and unassigned to any phase number by this section), live or
operational threat-feed integration, remote/public API deployment,
authentication/RBAC implementation, any new browser-exposed mutation
route, a scenario-generation HTTP trigger, a generic `POST /feedback`
alias, an unversioned duplicate of an existing `/api/v1` route, and any
weapons/action/autonomous-response capability.

**Authentication-revisit trigger:** Phase 11, as planned, does not trigger
ADR-0009's/ADR-0018 D20's authentication-revisit condition — it introduces
no new remote exposure, no deployment-posture change, and no new browser
mutation surface. Authentication remains deferred under the existing
local-only architecture; this section does not modify that ADR decision.

**ADR status: not required.** Phase 11 as defined here is documentation/
test/audit hardening under already-decided architecture; it introduces no
new externally-callable surface, trust boundary, versioning strategy,
data-source boundary, or deployment model, so no new ADR is warranted
merely because a phase number was assigned.

**Planned branch:** `phase-11-api-contract-hardening`, with one
independently reviewed checkpoint per task (11A, then 11B, then 11C) —
mirroring this repository's established per-task discipline.

**Completion criteria:** `docs/api-v1.md`'s route inventory matches the
actual OpenAPI surface; its public error documentation matches every
registered exception handler; every 11B-added test is fresh-evidence
justified and non-redundant;
`test_http_health_and_openapi.py`'s exact-path-set assertion remains green
with no unexpected path-count drift; the 11C frontend/backend contract
audit is delivered; full backend regression remains green; no migration
and no dependency addition are introduced anywhere in Phase 11; no
trust/safety boundary is expanded; documentation remains cross-consistent;
zero blocking reviewer findings; and Phase 11 is merged and post-merge
verified before it is marked closed, mirroring every phase from 6 onward.

## Phase 12 — Observability and operational hardening

**Status: Tasks 12A, 12B, 12C, 12D, and 12E are complete. Phase 12 is
merged to `main` via PR #20, post-merge verified, and closed.** A dedicated
planning session (2026-09-11/12) surveyed the system after Phase 11's
closure and found the strongest, lowest-risk next-layer candidate to be
operational observability — the system currently has zero structured
logging, no HTTP request-correlation identifier, and no readiness signal
distinct from the existing liveness-only `GET /health` — rather than MCP
exposure (this roadmap's own long-standing, still-undefined "Later phases
| MCP exposure" placeholder, deliberately deferred as its own future,
separately-approved trust-boundary decision) or local deployment/packaging
hardening (judged lower architectural value given this project's stated
capstone/research-prototype ceiling). This planning session's three
required reviews (architecture, security, test) each
returned PASS on the objective and task decomposition below.

**Objective:** introduce bounded operational observability for the
existing local-only system — structured application logging shared by
FastAPI and CLI execution paths, an HTTP request correlation identifier,
and a `GET /ready` readiness endpoint — while preserving the local-only
deployment posture, synthetic/research-only scope, `HumanReview`
authority, existing authentication posture, existing CORS policy,
existing API versioning, and existing mutation boundaries; without
introducing any external observability service, external credential, MCP
exposure, metrics platform, distributed tracing, or production/public
deployment.

- **12A — Roadmap reconciliation, scope lock, and architecture decision.**
  Docs-only: this section, the companion `docs/architecture.md`/
  `README.md` updates, and
  [`adr/0019-define-phase-12-observability-and-operational-hardening.md`](adr/0019-define-phase-12-observability-and-operational-hardening.md).
  Formally establishes Phase 12, locks in-scope capabilities (structured
  logging, correlation IDs, readiness endpoint) and non-goals (MCP,
  metrics/dashboards, tracing, log shipping, any new external credential,
  authentication, public/production deployment, frontend CI), and
  resolves the ADR-requirement question explicitly: **ADR REQUIRED** (see
  ADR-0019 for the full rationale). No runtime behavior change; no code,
  test, dependency, configuration, migration, or CI file touched.
  Completion gate: Phase 12 formally defined and cross-consistent across
  `docs/roadmap.md`/`docs/architecture.md`/`README.md`; zero blocking
  reviewer findings. **Complete.**
- **12B — Structured logging.** Introduce structured operational logging
  shared by the FastAPI app and CLI execution paths
  (`backend/scripts/_shared.py`'s existing convention), mechanically
  separate from the `AuditEvent`/`audit.record_event()` domain audit trail
  (ADR-0004) — logs are diagnostic/operational only and never a substitute
  for, or a competitor to, an authoritative audit record. Never logs
  `ANTHROPIC_API_KEY` or any other credential; never logs a raw provider
  response where existing policy (ADR-0014) already forbids persisting
  one. No external log sink, no log-shipping/observability-SaaS
  credential. The new module carries no import from `app.review`,
  `app.audit`, `app.scoring`, `app.orchestration`, `app.repositories`, or
  `app.services` — a pure, standalone cross-cutting concern, mirroring the
  zero-domain-dependency purity rule already enforced for
  `app/retrieval_evaluation/`, `app/explanation/`, `app/claims/`, and
  `app/retrieval/`. Expected files: a new observability module under
  `backend/app/`, wiring in `app/api/app.py` and
  `backend/scripts/_shared.py`. Tests: `backend/tests/unit/` for
  log-record field shape; `backend/tests/security/` for a negative test
  proving no credential or raw provider response is ever logged; a
  dedicated architecture-boundary test (mirroring the existing
  `test_architecture_boundary.py` precedent) statically proving the new
  module carries none of the prohibited imports above. **Complete.**
  Delivered capability: structured operational logging. Local, single-line
  JSON records (`backend/app/observability/logging.py`) shared by the
  FastAPI app and CLI execution paths via Python's standard-library
  `logging` module only (D19; no new dependency), mechanically separate
  from `AuditEvent`, with no credential or raw provider response ever
  logged (proven by `backend/tests/security/test_observability_logging_safety.py`)
  and the architecture-boundary test green. Merged to `main` via PR #20.
- **12C — Request correlation IDs.** Add one canonical HTTP
  request-correlation-identifier response header via FastAPI middleware —
  additive only, never a response-body schema change. The correlation id
  is operational metadata only: never an identity, authentication, or
  authorization signal; never `reviewer_id` or any actor field; never a
  field on `Assessment`, `HumanReview`, `AuditEvent`, `HumanReviewPacket`,
  evidence, or any other domain entity — middleware/logging may carry it
  operationally, but it must never cross into the pure domain layer. An
  inbound caller-supplied correlation-id header, if honored at all, must
  be strictly validated/sanitized against CR/LF, control characters,
  excessive length, and malformed values before being logged or echoed; an
  invalid value must be replaced with a safely generated server value
  rather than trusted. Must not widen the existing CORS policy
  (`_DASHBOARD_*` constants in `app/api/app.py`) as a side effect.
  Expected files: new middleware in `app/api/app.py`, tests in
  `backend/tests/api/`. Tests: header-present-on-every-response; a
  spoofed/malformed-header sanitization negative test; a regression
  proving no CORS-policy widening. **Complete.** Delivered capability:
  `X-Request-ID` HTTP request correlation. The canonical header is
  `X-Request-ID`; an inbound value is reused only if it matches the
  bounded grammar `^[A-Za-z0-9_-]{1,64}$`, otherwise a fresh UUID4 value
  replaces it; the active value lives in a request-scoped `ContextVar`
  (`backend/app/observability/context.py`) that the logging formatter
  reads to enrich log records only while a request is in flight. No
  response-body change, no CORS widening (regression-tested), no domain
  field. Merged to `main` via PR #20.
- **12D — Readiness endpoint.** Add `GET /ready` (or a
  repository-consistent equivalent, per ADR-0019 D10), distinct from the
  existing liveness-only `GET /health`: reports whether the application's
  required local dependency layer is usable. The in-memory backend is
  always ready with no external check; the PostgreSQL-backed configuration
  performs a minimal, pure connectivity probe that never queries
  `human_reviews`/`audit_events`, never inspects domain business state,
  never mutates data, never runs a migration, and never exposes a DSN,
  host, user, password, SQL text, raw driver error, or stack trace on
  failure — a bounded failure response only. This task explicitly owns the
  deliberate update to `backend/tests/api/test_http_health_and_openapi.py`'s
  pinned exact-path-set assertion (30 → 31) if and only if `/ready` is
  approved as a normal OpenAPI-documented route. Expected files:
  `app/api/app.py` or a new route module, `docs/api-v1.md`. Tests:
  `backend/tests/api/` for the route contract; `backend/tests/db/` for a
  deterministic, non-sleep-based Postgres-unreachable failure-path test
  with a no-internal-detail-leak assertion; a CORS-non-widening
  regression. **Complete.** Delivered capability: `GET /ready` dependency
  readiness. Memory-mode is unconditionally ready; PostgreSQL-mode runs
  exactly one static `SELECT 1` connectivity probe against the existing
  session factory, never a governed domain table, and leaks no connection
  detail on failure (`503 {"status": "not_ready"}`). The pinned OpenAPI
  exact-path-set assertion was deliberately updated 30 → 31; `docs/api-v1.md`
  was updated accordingly. Merged to `main` via PR #20.
- **12E — Phase 12 integration, documentation, and closeout.** Cumulative
  regression; documentation reconciliation across `README.md`/
  `docs/roadmap.md`/`docs/architecture.md`/`docs/api-v1.md`; an explicit
  observability/trust-boundary audit confirming no unintended
  API/body/CORS/domain drift occurred across 12B–12D; feature-branch
  closeout prior to the final Phase 12 PR. Adds no new capability of its
  own. **Complete.** The documentation reconciliation across
  `docs/roadmap.md` (this section), `docs/architecture.md`, `README.md`,
  and ADR-0019, plus cumulative Phase 12 regression (backend,
  readiness-DB, focused 12B/12C/12D, full API, ruff, mypy, Alembic, and a
  frontend cross-boundary confidence check), is complete and merged to
  `main` via PR #20, together with the rest of Phase 12.

**Explicitly out of scope for Phase 12**, deferred to their own,
separately-approved future work: MCP exposure (this roadmap's existing
"Later phases | MCP exposure | Not yet defined" placeholder remains
undefined and unassigned to any phase number by this section; MCP
introduces a new caller/trust surface and requires its own
separately-approved architecture decision before implementation, and
`HumanReview` mutation must never become MCP-callable under Phase 12), a
metrics platform (Prometheus/Grafana or equivalent), distributed tracing
(OpenTelemetry spans or equivalent), external log aggregation/shipping
(Datadog/Splunk/Elastic-ELK/any SaaS telemetry) and any new external
credential of any kind, authentication/RBAC implementation,
public/production deployment (reverse proxy, non-loopback binding,
cloud/Kubernetes hosting, multi-tenant hosting), live/operational data of
any kind (live threat feeds, streaming ingestion, external connectors, or
real-world operational/classified/CUI/targeting data), and a frontend CI
workflow (a genuine, separately-identified gap — no frontend CI exists
despite `frontend/`'s own lint/typecheck/test scripts — explicitly
recorded here as its own future engineering-hardening candidate, not
folded into Phase 12, since Phase 12 should stay bounded to runtime
observability/readiness behavior rather than becoming a general
engineering-infrastructure cleanup phase).

**Authentication-revisit trigger:** Phase 12, as scoped, does not trigger
ADR-0009's/ADR-0018 D20's authentication-revisit condition — it introduces
no remote exposure, no browser-mutation-scope widening, no `reviewer_id`/
actor field presented as authenticated, and no user/role-specific
authorization. If implementation later reveals a genuine need for any of
those, implementation must stop and the architecture decision must be
reopened before proceeding.

**ADR status: REQUIRED.** See
[`adr/0019-define-phase-12-observability-and-operational-hardening.md`](adr/0019-define-phase-12-observability-and-operational-hardening.md)
for the full decision record and rationale (in short: although Phase 12
does not change the trust boundary, it introduces one new
externally-callable HTTP read surface (`GET /ready`), cross-cutting HTTP
middleware behavior, and a new operational-logging subsystem with a
permanent domain-boundary constraint — closer in kind to Phase 7's
comparably non-trust-changing but fully-ADR'd precedent than to Phase 11's
narrower "no new externally-callable surface" documentation-only
exemption).

**Planned branch:** `phase-12-observability-and-operational-hardening`,
with one independently reviewed checkpoint per task (12A, then 12B, then
12C, then 12D, then 12E) — mirroring this repository's established
per-task discipline. One final Phase 12 PR, merged via a
regular merge commit, followed by the same post-merge
documentation-verification/closeout pattern used for Phase 11.

**Completion criteria:** structured logging active across FastAPI and
designated CLI paths with no credential/raw-provider-response logging;
`AuditEvent`/`audit.record_event()` remains authoritative and mechanically
separate from operational logs; a correlation ID is emitted for every HTTP
request, with any inbound value safely validated/sanitized and the value
never entering a pure domain model; no response-body schema drift from the
correlation-id feature; CORS policy unchanged; `GET /health` remains
liveness-only; `GET /ready` has bounded readiness semantics with a pure
Postgres connectivity probe that leaks no connection detail on failure;
the OpenAPI contract is intentionally updated for `/ready`; backend tests,
security regressions, and architecture-boundary tests all green; no
migration; no external credential; no MCP/authentication/deployment/
live-data expansion; documentation current and cross-consistent; zero
blocking reviewer findings; and Phase 12 is merged and post-merge verified
before it is marked closed, mirroring every phase from 6 onward.

## Phase 13 — Controlled agent tool exposure (MCP adapter, read-only capability surface)

**Status: Tasks 13A, 13B, 13C, 13D (13D.1, 13D.2-P0, 13D.2), and 13E are
complete. Phase 13 is merged to `main` via PR #22 (regular merge commit
`8d08a30`), post-merge verified, and closed.** Defined by ADR-0020
(Accepted). No subsequent phase is defined.

A dedicated planning round, followed by the Task 13A round, found controlled programmatic agent/tool access to be the
strongest, lowest-risk remaining architectural gap against this
capstone's own stated end-state ("can expose useful system capability to
an operator or controlled agent") — the only capability from that
description this repository had not yet built, after MCP exposure was
evaluated and deliberately deferred across six consecutive phase ADRs
(7 through 12). This planning round's three required reviews (architecture, security, test) each returned PASS across both
the phase-definition round and this Task 13A round.

**Objective:** introduce a thin, local, stdio-only Model Context
Protocol (MCP) adapter exposing exactly six read-only tools over the
existing application-service boundary, while preserving the local-only
deployment posture, synthetic/research-only scope, `HumanReview`
authority, `AuditEvent` authority, existing authentication posture,
existing CORS policy, existing API versioning, and existing mutation
boundaries; without introducing any remote/network MCP transport, any
mutation tool, any new external credential beyond the optional MCP SDK
itself, or any new HTTP route.

- **13A — Architecture/ADR lock.** Docs-only: this section, the
  companion `docs/architecture.md`/`README.md`/`docs/safety-and-scope.md`
  updates, and
  [`adr/0020-define-phase-13-controlled-agent-tool-exposure.md`](adr/0020-define-phase-13-controlled-agent-tool-exposure.md).
  Resolves the two previously-open hard architecture questions — the
  readiness service boundary (extract `app/db/readiness.py`, D4) and the
  MCP server's session-factory lifecycle (build once at server startup,
  reuse across calls, D12) — and locks the exact six-tool allowlist
  (D5) against verified, real `app/services/*` signatures. No runtime
  behavior change; no code, test, dependency, configuration, or
  migration file touched. Completion gate: Phase 13 formally defined and
  cross-consistent across `docs/roadmap.md`/`docs/architecture.md`/
  `docs/safety-and-scope.md`/`README.md`; zero blocking reviewer
  findings. **Complete.**
- **13B — MCP scaffold.** The `app/db/readiness.py` extraction; the new
  `backend/app/mcp/{__init__,server,schemas}.py` package; the
  `backend/scripts/run_mcp_server.py` entry point; the optional `mcp`
  `pyproject.toml` extra (never core, mirroring the `anthropic` SDK
  precedent). Delivers server lifecycle/session-factory wiring and the
  `get_system_readiness`/`get_assessment` tools. **Complete** (`861cec2`).
  The optional extra is `mcp>=2.2,<3`.
- **13C — Remaining read-only tools.** `list_assessments` (bounded
  `limit`, default 50, `ge=1, le=200`), `get_review_packet`,
  `get_human_review_disposition`, `get_audit_history` — each reusing an
  already-existing `app/services/*` function, zero new business logic.
  **Complete** (`dc3b728`). Accepted limitation: the underlying
  `ListAssessments` service read remains unbounded; truncation to `limit`
  occurs at the adapter boundary.
- **13D — Adversarial/security/integration hardening.** A dedicated,
  `app/mcp/`-scoped architecture-boundary test (new file, not an
  in-place extension of `test_human_authority_boundary.py`); a
  service-boundary test; an exact tool-allowlist pin; a read-only
  structural proof that no tool dispatch path can reach
  `CompleteAssessmentReview`; adversarial-input tests; bounded
  error-mapping tests; an in-process concurrency-isolation test; one or
  two true end-to-end stdio subprocess tests; a network-zero test; a
  readiness-tool parity test; a `list_assessments` bound-regression
  test. **Complete and closed**, delivered as three reviewed
  sub-checkpoints:
  - **13D.1** — architecture boundary, read-only authority, and
    adversarial/security hardening (`a436872`).
  - **13D.2-P0** — MCP startup configuration-error sanitization, a
    prerequisite to 13D.2 (`914f65b`).
  - **13D.2** — concurrency, lifecycle, session/UoW isolation,
    optional-dependency isolation, runtime error sanitization, six-tool
    stdio E2E, and real-Postgres stdio `ReviewPacket` validation
    (`7e9e025`).
- **13E — Documentation/integration closeout.** Cumulative regression,
  including the full, unchanged Phase 12 contract (31 OpenAPI paths, 22
  registered/documented public errors, CORS policy, structured logging,
  `X-Request-ID`); documentation reconciliation across `README.md`/
  `docs/roadmap.md`/`docs/architecture.md`/this ADR; feature-branch
  closeout prior to the final Phase 13 PR. Adds no new capability of its
  own. **Complete** (`844f01e`). The ADR-0020 status and implementation
  notes (D3/D11/D12/D14/D16/D19), task history, residual limitations,
  and this roadmap/`docs/architecture.md`/`README.md` reconciliation are
  complete and merged to `main` via PR #22, together with the rest of
  Phase 13.

**Residual Phase 13 limitations** (accepted, disclosed testing/evidence
limitations — not vulnerabilities) are recorded in one authoritative
place: ADR-0020's "Implementation record → Residual Phase 13
limitations" section.

**Known non-Phase-13 debt (recorded here; none is fixed by Phase 13
itself — each is, or was, a separate corrective task):**

- **Alembic logger-order issue — FIXED by the separate corrective
  PR #21.** During Phase 13 feature-branch validation the complete
  backend suite passed except
  `test_api_and_cli_component_loggers_propagate_to_root_and_are_observed_by_caplog`.
  The failure was pre-existing and order-dependent: `backend/alembic/env.py`
  called `fileConfig()` with its default `disable_existing_loggers=True`,
  which disabled the previously created `app.api` logger when
  Docker-backed migrations executed in-process. It was not caused by
  Phase 13. The separate corrective task (production change `d942eab`,
  merged to `main` via PR #21 as `56e35fb`, before Phase 13's merge) now
  calls `fileConfig(..., disable_existing_loggers=False)`, so in-process
  migrations preserve existing application loggers; its regression test
  is `backend/tests/db/test_migrations.py::test_in_process_migrations_preserve_existing_application_loggers`.
  This fix is not Phase 13 implementation.
- **Residual pytest-only Alembic root-console echo (non-blocking
  test-harness debt; not fixed by PR #21).** Alembic's `fileConfig()`
  still installs `backend/alembic.ini`'s standard plain-text root console
  handler, so during in-process pytest migrations a later application
  log event can also be echoed once as a plain-text line alongside its
  structured JSON record. This is distinct from the original
  logger-disabling bug and is not demonstrated as production runtime
  behavior: only the test suite runs Alembic in-process; the application
  and CLI do not. That plain-text formatter could render `exc_info`
  tracebacks if such a record carried one; current production
  `log_event()` call sites use no `exc_info` path.
- **Shared CLI startup sanitization.** `backend/scripts/_shared.py`
  predates Phase 13: its `configure_logging()` call runs outside its
  error boundary, so an invalid `LOG_LEVEL` can emit a traceback and the
  raw value, and its `RuntimeError` mapping may reflect an invalid
  `REPOSITORY_BACKEND` value in the message. (The MCP entry point has its
  own fixed, bounded startup handling — ADR-0020 D16 note.)
- **Inherited unit-of-work `begin()` behavior.** The historical
  `PostgresUnitOfWork.__aenter__` may not close its session if
  `session.begin()` itself raises. This is not a demonstrated resource
  leak: the zero-open-connection observation came from a one-off
  validation and is not a committed regression test.

**Validation commands** (canonical; unchanged by Phase 13):
`uv run pytest` (the complete backend suite, including `integration/`,
`db/`, and `mcp/`; Postgres-backed tests — including the real-Postgres
MCP tests under `db/` — require a reachable Docker daemon and are skipped
cleanly, not errored, when it is unavailable),
`uv run ruff check .`, `uv run mypy backend`, and
`uv run alembic -c backend/alembic.ini heads`.

**Explicitly out of scope for Phase 13**, deferred to their own,
separately-approved future work: remote/network MCP transport; any
mutation tool (including any `HumanReview` mutation); authentication/
RBAC of any kind; any new reviewer-identity semantics; generic code
execution; free-text query/search surfaces; network/port/vulnerability
scanning or exploit-execution tools; filesystem mutation; arbitrary web
retrieval; a dashboard/frontend MCP UI; live/operational/classified/CUI/
real-military data; and any database schema change or migration — each
requiring its own future ADR if ever pursued. Phase 14's scope and status are
recorded in the Phase 14 task lists.

**Authentication-revisit trigger:** Phase 13, as scoped (stdio-only,
zero mutation surface, no `reviewer_id`/actor parameter, no role model),
does not trigger ADR-0009's/ADR-0018 D20's authentication-revisit
condition. If implementation later reveals a genuine need for network
transport, mutation capability, or any authenticated-identity claim,
implementation must stop and the architecture decision must be
reopened before proceeding.

**ADR status: REQUIRED.** See
[`adr/0020-define-phase-13-controlled-agent-tool-exposure.md`](adr/0020-define-phase-13-controlled-agent-tool-exposure.md)
for the full decision record and rationale — Phase 13 introduces a new
externally-callable surface (a second protocol adapter, alongside HTTP)
and a new optional external caller class (a local MCP client process),
closer in kind to Phase 6's (ADR-0014) and Phase 10's (ADR-0018)
trust-relevant precedents than to Phase 11's narrower documentation-only
exemption.

**Planned branch:** `phase-13-controlled-agent-tool-exposure`, with one
independently reviewed checkpoint per task (13A, then 13B, then 13C,
then 13D, then 13E) — mirroring this repository's established per-task discipline. One final Phase 13 PR, merged via a regular merge
commit, followed by the same post-merge documentation-verification/
closeout pattern used for Phase 12.

**Completion criteria:** a stdio-only MCP server; the exact six-tool
allowlist, closed and pinned; zero mutation tools; no `HumanReview`
bypass (structurally proven); MCP tool handlers (`app/mcp/tools.py`)
reach data only through the approved application services plus the one
explicit `app.db.readiness` exception, with repository/adapter/engine
construction confined to the single composition root
(`app/mcp/server.py`) — structurally proven (ADR-0020 D3 implementation
note); bounded Pydantic schemas including `list_assessments`'s
`le=200` cap (regression-tested); bounded, sanitized errors;
`tool_call_id` as non-authoritative operational metadata only; the MCP
SDK as an optional dependency extra; zero HTTP route change; OpenAPI
remains 31 paths; public errors remain 22; CORS unchanged; frontend
unchanged; no migration; architecture-boundary, service-boundary,
allowlist, read-only-structural, adversarial, concurrency, stdio-E2E,
network-zero, and readiness-parity tests all green; the full Phase 12
regression green; `docs/safety-and-scope.md`'s Phase 13 addendum
present; zero blocking reviewer findings; and Phase 13 is merged and
post-merge verified before it is marked closed, mirroring every phase
from 6 onward. **Criteria status:** every criterion above is met. Phase
13 is merged to `main` via PR #22 and post-merge verified; the one
pre-existing, non-Phase-13 full-regression failure recorded under "Known
non-Phase-13 debt" above was fixed by the separate PR #21 before the
merge, and the complete backend suite passes on merged `main`.

## Phase-numbering history

Phase numbering in this project has been clarified twice. Both corrections
are recorded, not rewritten away:

- **2026-07-19** — "Phase 2" was fixed as deterministic scoring/review/audit,
  and earlier references to "Phase 2 (Postgres/ingestion)" were reworded to
  "a later persistence phase". See `open-questions.md`.
- **2026-07-20** — Phase 3 was split into 3A and 3B. Earlier references
  equating "Phase 3" with persistence now refer specifically to Phase 3B.
  See ADR-0009.

Phase numbers beyond 3B are not yet formally defined. ADR-0002 references a
"Phase 5" and a "Phase 8 MCP integration" as informal forward anchors that
predate this roadmap; they are not authoritative scope definitions, and the
3A/3B split does not renumber them.
