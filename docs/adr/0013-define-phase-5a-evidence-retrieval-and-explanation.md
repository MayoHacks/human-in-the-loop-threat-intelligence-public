# 0013. Define Phase 5A: evidence corpus, retrieval, and explanation foundation

## Status

Accepted. Tasks 5A-1 through 5A-5 (see Decision) are implemented; pending
review. This closes out Phase 5A's task list — no further Phase 5A task
remains unstarted. Each task's implementation work began only after its own
approved plan; this ADR does not itself claim production readiness,
accreditation, or operational deployment for any Phase 5A component — see
`docs/safety-and-scope.md` for the standing constraints that continue to
apply regardless of implementation completeness.

## Context

`docs/roadmap.md`'s phase table stops at Phase 4B; its "Later phases" row
is explicitly "Not yet defined" and names four items — frontend analyst
dashboard, retrieval, real provider integration, MCP exposure. Phase 4A
(ADR-0011) and Phase 4B (ADR-0012) built a full evaluation and trained-model
foundation entirely on top of the Phase 1 `Scenario`/`EventCategory` domain
model; neither introduced a retrievable evidence corpus, since Phase 4A's
features are extracted from within-scenario structure directly, not from
retrieved documents. Proceeding to build retrieval-related work without
first updating the roadmap would repeat the documented phase-numbering
failure mode already corrected twice (see `docs/roadmap.md`'s
"Phase-numbering history" section and ADR-0009).

`docs/open-questions.md` also carries a long-pending item: "Choice of
deterministic retrieval similarity method (TF-IDF vs. simple keyword
overlap) — deferred to a later retrieval phase, either is acceptable for
the mock implementation." This ADR is that later retrieval phase, so it is
the appropriate place to resolve that choice (see Decision), mirroring how
ADR-0012 resolved Phase 4B's calibration-method and artifact-format
choices before the corresponding code existed in every case.

This project's existing evidence vocabulary
(`backend/app/schemas/evidence.py`'s `EvidenceItem`, used as deterministic-
scoring input via `Assessment.evidence_ids` since Phase 2) is a small,
per-assessment, non-retrievable list. It is a distinct concept from what
this ADR defines: a larger, chunked, queryable fictional text corpus that a
future retriever ranks against a query. This ADR does not rename, replace,
or extend `EvidenceItem`.

## Decision

Define **Phase 5A — evidence corpus, retrieval, and explanation
foundation** as the next roadmap phase after 4B, and record it in
`docs/roadmap.md`'s phase table. Phase 5A is decomposed into seven tasks,
done one at a time:

- **Task 5A-1 (implemented; pending review):** the evidence-corpus domain
  model, metadata-visibility classification, deterministic chunking, and
  the sibling synthetic generator.
- **Task 5A-2A (implemented; pending review):** evidence-corpus persistence
  (documents, chunks, manifests).
- **Task 5A-2B (implemented; pending review):** retrieval-configuration,
  retrieval-run, and evidence-bundle persistence.
- **Task 5A-3 (implemented; pending review):** deterministic query
  construction, the `Retriever` protocol, the BM25-style lexical ranker, and
  evidence-bundle construction.
- **Task 5A-4A (implemented; pending review):** deterministic
  logistic-regression and rules-baseline explanations.
- **Task 5A-4B (implemented; pending review):** claims, citations, and the
  human-review packet.
- **Task 5A-5 (implemented; pending review):** retrieval evaluation, CLI,
  the bounded read-only API, and phase closeout.

Each task past 5A-1 required its own approved plan before it began; this ADR authorized Phase 5A's overall
scope and the boundaries below, not the start of any individual task on its
own.

**Task 5A-1 — evidence-corpus schemas, chunking, and generation (in
scope, implemented):**

- `EvidenceDocument`, `EvidenceChunk`, and `EvidenceCorpusManifest`
  (`backend/app/schemas/evidence_corpus.py`) — a new, separate concept from
  `EvidenceItem`, scoped to one scenario within one immutable Phase 4A
  dataset snapshot, reusing this codebase's existing
  provenance/checksum/`is_synthetic` vocabulary rather than inventing
  parallel wrapper types.
- Deterministic, pure, no-I/O, character-offset-addressed chunking
  (`backend/app/retrieval/chunking.py`) — paragraph-then-sentence-boundary
  splitting only; no tokenizer, embedding, or external dependency.
- A deterministic sibling synthetic generator
  (`backend/synthetic_data/generators/evidence_corpus_generator.py`)
  mirroring `scenario_generator.py`'s determinism conventions (every id and
  offset derived from a single seeded `random.Random`, never wall-clock
  time or bare `uuid4()`), fixed hand-authored content templates
  (never LLM-generated narrative, consistent with ADR-0006), and a hard
  import constraint: it imports only `synthetic_data`, `app.schemas`, and
  `app.retrieval.chunking` — never `app.evaluation`, `app.repositories`, or
  `app.services` — preserving the `app -> synthetic_data` dependency
  direction and preventing an import cycle with `app.evaluation.dataset`.
- A phrase-level, case-insensitive operational-language content-safety
  backstop (`backend/app/schemas/content_safety.py`,
  `NonActionableText`/`reject_operational_language`), sharing its denylist
  with `backend/tests/security/test_theming_boundaries.py` rather than
  maintaining two differently-shaped lists.
- A hand-maintained metadata-visibility classification registry
  (`backend/app/schemas/metadata_visibility.py`,
  `MetadataVisibility.{RETRIEVABLE,FILTERABLE,EVALUATION_ONLY,
  ADMINISTRATIVE,NEVER_EXPOSED_HTTP}`) mapping every evidence-corpus field
  name to what may see it.
- Retrieval-evaluation ground truth (`RetrievalGroundTruthLabel`,
  `backend/app/schemas/retrieval_evaluation.py`) as a **wholly separate,
  structurally isolated schema**: its own module, never imported by
  `evidence_corpus.py`, never a field on `EvidenceDocument`/`EvidenceChunk`/
  `EvidenceCorpusManifest`, and never read by the retriever, query builder,
  or any retrieval/bundle/claim-construction service — only a future
  retrieval-evaluation benchmark may read it. This is a **pure schema
  only** for Task 5A-1; no repository or service exists for it yet.

**Deterministic retrieval-similarity-method decision (resolves the
`docs/open-questions.md` pending item):** the Task 5A-3 retriever will be a
**deterministic, dependency-free, in-process BM25-style lexical ranker**
(`backend/app/retrieval/lexical.py`), with fixed and documented `k1`/`b`
constants versioned as `ranking_config_version` — not TF-IDF/cosine
similarity, not simple keyword overlap, and not any embedding- or
LLM-based method. The ranker is implemented in pure Python using only the
standard library (`re`/`math`/`hashlib`), so its scoring formula stays
hand-inspectable rather than delegated to a third-party library; this
introduces **no new third-party dependency**. PostgreSQL (Tasks 5A-2A/
5A-2B) persists evidence documents, chunks, configs, runs, and results, and
may perform trusted candidate filtering (`scenario_id`,
`dataset_snapshot_id`, `source_category`, timestamp range) before ranking,
but PostgreSQL full-text ranking (`ts_rank`) is **not** the authoritative
Phase 5A ranking — the BM25 formula itself must remain inspectable and
reproducible in pure Python, independent of Postgres-version-coupled
ranking internals. The `Retriever` protocol
(`backend/app/retrieval/interfaces.py`) stays model-independent, so a
future phase could add Postgres full-text, embeddings, vector search,
neural reranking, or hybrid retrieval without changing application-service
contracts — none of those are implemented or decided now; all remain
deferred. TF-IDF/cosine similarity and simple keyword overlap were both
considered and rejected in favor of BM25's term-frequency-saturation and
inverse-document-frequency weighting, which better matches this project's
requirement for a fully inspectable, hand-pinned-fixture-verifiable ranking
formula.

**Tasks reserved for later, separately scoped plans (not authorized to
begin by this ADR alone):**

- **5A-2A — evidence-corpus persistence.** A sibling repository bundle and
  unit of work for evidence-corpus data (`EvidenceDocument`/`EvidenceChunk`/
  `EvidenceCorpusManifest`), following the Phase 4A/4B sibling-bundle
  precedent (`EvaluationRepositoryBundle`, `TrainingRepositoryBundle`), kept
  separate from `RepositoryBundle`. ORM mappings, repositories, an Alembic
  migration, unit-of-work integration, and in-memory plus PostgreSQL tests
  for exactly Task 5A-1's three schemas — no forward reference to a schema
  not yet defined.
- **5A-2B — retrieval-configuration, retrieval-run, and evidence-bundle
  persistence.** `RetrievalQuery`/config and `EvidenceBundle` schemas are
  defined in this task, immediately ahead of the tables that store them
  (`retrieval_configs`, `retrieval_runs`, `retrieval_results`,
  `evidence_bundles`), so persistence can be round-trip-tested against
  synthetic fixture rows before Task 5A-3's real retriever exists —
  mirroring how Phase 4A built `benchmark_runs` persistence ahead of the
  benchmark runner. Rollback/immutability/migration/repository tests. Never
  persists `RetrievalGroundTruthLabel` (reserved for 5A-5). This is the
  persistence query-shape layer of the evaluation-truth-isolation test (see
  `backend/tests/unit/schemas/test_retrieval_evaluation_isolation.py`'s
  documented four-layer leakage test: schema/serialization done in 5A-1;
  persistence query-shape here in 5A-2B; bundle construction in 5A-3;
  API-DTO layer in 5A-5).
- **5A-3 — retriever, query builder, and bundle construction.**
  Deterministic query construction, normalization/tokenization, the
  `Retriever` protocol, and the BM25-style lexical ranker
  (`backend/app/retrieval/lexical.py` — corpus statistics,
  filtering-before-ranking, ranking and tie-breaking) reserved for
  `backend/app/retrieval/` by this ADR, plus assembly of a ranked evidence
  bundle for a query, writing into 5A-2B's already-built tables. Hand-pinned
  retrieval tests against a fixed, hand-computed BM25 fixture. Never reads
  `RetrievalGroundTruthLabel`.
- **5A-4A — explanation construction.** Deterministic logistic-regression
  and rules-baseline explanations, feature-contribution contracts, and the
  `ExplanationPacket` schema, composed from an already-loaded trained
  artifact and prediction. Focused unit tests.
- **5A-4B — claims, citations, and the human-review packet.**
  `AnalysisClaim`, `EvidenceCitation`, `ClaimEvidenceLink`, and
  `HumanReviewPacket` schemas; deterministic, rule-based construction of
  human-readable supporting/contradicting claims from a retrieved bundle and
  explanation packet (never reads `RetrievalGroundTruthLabel`, mirroring the
  no-tactical-recommendation constraint already governing
  `ASSESSMENT_NARRATIVE_TEMPLATE`); citation-integrity, contradicting-
  evidence-preservation, and persistence tests. The human-review packet is a
  read-only composition over the existing Phase 2 review workflow — it
  cannot itself submit, approve, reject, or escalate a review.
- **5A-5 — retrieval evaluation, CLI, and bounded read-only API.**
  `RetrievalGroundTruthLabel` persistence and its repository (the schema
  itself is already defined in Task 5A-1) — the one component
  authorized to read it, mirroring Phase 4A's `BenchmarkRunner` design —
  retrieval-evaluation metrics, CLI commands, and `GET`-only endpoints
  exposing retrieval/explanation/claim/review-packet/evaluation results,
  following the Phase 4A/4B read-only API precedent, plus documentation,
  full validation, and reviewer audits. API DTOs must respect
  `MetadataVisibility.NEVER_EXPOSED_HTTP` and never serialize an
  evaluation-only field.

**Explicitly out of scope for all of Phase 5A** (deferred to later phases,
each requiring its own ADR when it happens): any LLM integration, RAG or
vector database, embedding-based or semantic retrieval, real-world data
ingestion, authentication/authorization, frontend development, any endpoint
that accepts a document upload or triggers corpus generation over HTTP (all
evidence-corpus and ground-truth data remain CLI/out-of-band generated,
matching Phase 4A/4B's evaluation/training-data precedent), and any tactical
recommendation or autonomous operational action.

**Evaluation-truth isolation boundary, recorded here because it is Phase
5A's central new risk category:** `RetrievalGroundTruthLabel` exists solely
so a future benchmark can score retrieval quality against known-relevant
chunks. Every other component this phase introduces or will introduce —
generator content, retriever, query builder, bundle construction, claim
construction, and every API response — must never read it, embed its
wording, or leak its field names. This is enforced today by: separate
schema modules with no cross-import (`evidence_corpus.py` never imports
`retrieval_evaluation.py`), a hand-maintained field-name denylist
(`EVALUATION_ONLY_FIELD_NAMES`) checked structurally against every
retrievable schema and against generated output's serialized keys, and
content templates that never mention "ground truth", "expected answer",
"supporting evidence", or "contradicting evidence" — the stance a document
was authored with lives only in `EvidentiaryStance` (retrievable metadata),
never in prose. Each later task must extend this isolation to its own
layer (persistence query-shape, bundle construction, API DTOs) rather than
relying on the schema-layer isolation alone.

**Content-safety boundary:** `EvidenceDocument.content` must pass both
`SafeText`'s existing real-data-indicator check
(`app.schemas.validators.reject_real_data_indicators`) and the new
phrase-level operational-language denylist
(`app.schemas.content_safety.reject_operational_language`). Generator
content is fixed, hand-authored template text — never free-form or
LLM-generated — consistent with ADR-0006's theming-boundary precedent; the
denylist is an automated backstop, not the primary control.

**Persistence boundary (implemented across Tasks 5A-2A, 5A-2B, 5A-4A, 5A-4B,
and 5A-5):** Phase 5A's persistence follows the Phase 4A/4B
sibling-repository-bundle precedent — a new bundle and unit of work
(`RetrievalRepositoryBundle`/`RetrievalPostgresUnitOfWork`), not an
extension of `RepositoryBundle`, `EvaluationRepositoryBundle`, or
`TrainingRepositoryBundle` — for the same reason those phases gave: corpus
generation and retrieval-evaluation runs are triggered out-of-band, not
per-HTTP-request, so a sibling bundle keeps every existing bundle's blast
radius at zero. Task 5A-5 closed the last gap in this design (Decision 5):
`retrieval_evaluation_results`/`retrieval_ground_truth_labels` are the only
two Phase 5A tables that carry no checksum column, a deliberate asymmetry
from every other Phase 5A aggregate, mirroring Phase 4A's own checksum-free
`benchmark_runs`/`metric_results` tables — their integrity failure mode is a
wrong benchmark number in a diagnostic report, never a misleading claim
reaching a human reviewer.

**API boundary (implemented by Task 5A-5):** the entire Phase 5A HTTP API is
read-only (`GET` only) — `backend/app/api/v1/routes/{evidence,
evidence_bundles,explanations,review_packets,retrieval_evaluation}.py`. No
endpoint accepts a document, triggers corpus generation, executes retrieval,
builds an explanation or review packet, runs a retrieval-evaluation
benchmark, or mutates evidence-corpus or ground-truth state in any way —
every state-changing Phase 5A operation stays CLI-only
(`backend/scripts/`), per decision W.5, which is now a closed decision, not
a deferred one. This does not imply operational deployment readiness for
any Phase 5A component.

## Consequences

- `docs/roadmap.md`'s phase table gains a `Phase 5A` row (this ADR) and its
  `Later phases` row is narrowed to drop "retrieval" (frontend analyst
  dashboard, real provider integration, and MCP exposure remain
  undefined).
- `docs/open-questions.md`'s pending retrieval-similarity-method item is
  resolved and moved to a dated Resolved entry pointing here.
- Repository, application-service, and API additions for later Phase 5A
  tasks follow the existing acyclic dependency direction established by
  ADR-0009 and extended by ADR-0011/ADR-0012
  (`schemas -> {scoring, review, audit, features, labeling} -> retrieval ->
  {orchestration, evaluation, training} -> services -> api`).
  `app/retrieval/` sits beside `app/evaluation/` and `app/training/` and is
  never imported by either.
- Any future phase or task that introduces embedding-based or LLM-based
  retrieval, a second evidence-corpus generator, real-world corpus
  ingestion, or any HTTP endpoint that mutates evidence-corpus or
  ground-truth state requires its own ADR and is not authorized by this
  one.
- Every Phase 5A retrieval result, explanation, and evaluation report is a
  synthetic-corpus diagnostic, not a real-world retrieval-effectiveness
  claim, and must say so prominently — mirroring Phase 4A/4B's mandatory-
  disclosure precedent, and a permanent characteristic of any retrieval
  benchmark built on the current generator, not a Phase-5A-specific gap
  expected to be "fixed" later.
- This ADR authorized Task 5A-1's implementation and defined the scope and
  boundaries of Tasks 5A-2A through 5A-5; each required (and received) its
  own approved plan before it starts. All seven
  Phase 5A tasks (5A-1, 5A-2A, 5A-2B, 5A-3, 5A-4A, 5A-4B, 5A-5) are now
  implemented; pending review — this ADR's Decision does not itself
  constitute that review, and does not claim production readiness,
  accreditation, or operational deployment for any Phase 5A component.
