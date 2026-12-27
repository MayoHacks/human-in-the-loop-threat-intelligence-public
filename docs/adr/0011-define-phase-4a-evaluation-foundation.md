# 0011. Define Phase 4A: feature engineering, dataset governance, and predictive evaluation foundation

## Status

Accepted.

## Context

`docs/roadmap.md` defines phases only through 3B. Its "Later phases" row is
explicitly "Not yet defined" and names four items — frontend analyst
dashboard, retrieval, real provider integration, MCP exposure — none of
which is an evaluation harness. The roadmap states it is "the canonical
source of truth for phase-to-scope mapping" and phase numbering has already
needed two after-the-fact corrections (2026-07-19, 2026-07-20) specifically
because "phase meaning lived only in scattered prose" (see
`docs/open-questions.md` and ADR-0009). Proceeding to build a body of work
informally labeled "Phase 4A" without first updating the roadmap would
repeat that documented failure mode.

Separately, there is a substantive ordering question. This project's
deterministic rule-based scoring (ADR-0007) is a fixed baseline; no
statistical or learned model exists yet, and none is being introduced by
this ADR. Before any such model is introduced, it is useful to have an
evaluation harness — dataset snapshots, versioned features and labels,
leakage-safe splits, a model-independent predictor contract, metrics, and a
benchmark runner — that can already benchmark the existing deterministic
baseline. This mirrors ADR-0003's interfaces-before-providers precedent:
`RiskModel` was defined and exercised against a deterministic implementation
before any real provider existed. Here, the evaluation *contract* should
exist and be exercised against the existing baseline before any predictive
model exists.

## Decision

Define **Phase 4A — feature engineering, dataset governance, and predictive
evaluation foundation** as the next roadmap phase after 3B, and record it in
`docs/roadmap.md`'s phase table.

**In scope for Phase 4A:**

- Deterministic, versioned feature extraction over synthetic scenario data
  (`backend/app/features/`).
- Label definitions derived from synthetic scenario ground truth
  (`signal_level`, `is_contradictory`, `is_incomplete`), never from the
  existing deterministic assessment's own output
  (`backend/app/labeling/`).
- Immutable, reproducible dataset snapshot manifests with checksums and full
  lineage (`backend/app/evaluation/dataset.py`).
- Leakage-safe, scenario-level, temporally-ordered dataset splitting
  (`backend/app/evaluation/splitting.py`).
- A model-independent predictor/evaluator contract, with an adapter wrapping
  the existing deterministic `RiskModel` as the first (and, for this phase,
  only) implementation (`backend/app/evaluation/{predictor,cases,baseline}.py`).
- Classification, ranking, calibration, abstention, and subgroup-evaluation
  metrics (`backend/app/evaluation/metrics.py`).
- A pure, deterministic benchmark runner and the application services and
  PostgreSQL persistence needed to record its output
  (`backend/app/evaluation/benchmark.py`, `backend/app/services/evaluation.py`,
  `backend/app/db/evaluation_models.py` and related repositories/adapters).
- A small, bounded, read-only evaluation API.

**Explicitly out of scope for Phase 4A** (deferred to later phases, each
requiring its own ADR when it happens): any trained/statistical/ML model,
LLM integration, RAG or vector databases, agentic orchestration,
reinforcement learning, external intelligence feeds, real-world data
ingestion, authentication-provider integration, frontend development,
streaming infrastructure, online learning, automated retraining, automated
model promotion, model deployment, Kubernetes or cloud infrastructure, and
any tactical recommendation or autonomous operational action.

**Data-model boundary, recorded here because it shapes what "feature
engineering" means in this phase:** the existing synthetic-data generator
(`backend/synthetic_data/generators/scenario_generator.py`) produces one
self-contained `Scenario` per case, with fresh entities per scenario and no
cross-scenario event linkage. Phase 4A therefore treats each `Scenario` as
the atomic unit of prediction and defines features from within-scenario
structure only. True longitudinal, per-entity event-history features
(rolling windows, trend/rate-of-change, cross-event sequence transitions)
and a true time-to-detection metric are not supported by the current
generator and are deferred; introducing them would require a Phase 1
generator change and its own ADR, not a Phase 4A feature.

**Leakage/disclosure boundary, also recorded here:** the generator assigns
entity count, evidence count, reliability pool, corroboration status,
confidence range, and uncertainty-level pool from lookup tables keyed
directly by `signal_level` — the same field labels are derived from. This
makes most candidate features correlated with the label by construction,
which is inherent to this kind of synthetic ground-truth generation (not a
defect to eliminate — some correlation is what makes prediction possible at
all). Phase 4A denylists only the existing deterministic baseline's own
output (`risk_score`, `risk_tier`, `review_status`, `human_approved`) as
features, since using a baseline's own verdict as a future model's input
would be circular in a distinct way. All other generator-correlated
features are permitted but every dataset manifest, benchmark result, API
response, and human-readable report must carry a mandatory, non-empty
disclosure stating that reported metrics measure recovery of synthetic
generator structure, not general real-world predictive validity.

**Persistence boundary:** Phase 4A adds four new PostgreSQL tables
(`dataset_manifests`, `benchmark_runs`, `metric_results`, `predictions`)
behind a **sibling** repository bundle and unit-of-work
(`EvaluationRepositoryBundle`, `EvaluationPostgresUnitOfWork`), not an
extension of the existing `RepositoryBundle`/`PostgresRepositoryBundle`
established in Phase 3A/3B. `PostgresRepositoryBundle`
(`backend/app/adapters/postgres/unit_of_work.py`) is a frozen dataclass with
exactly two direct construction call sites; extending it in place would
break both immediately and add four unused repository objects to every
unrelated per-request unit of work opened by the existing API. A sibling
bundle keeps the existing six-repository contract's blast radius at zero,
which matters because evaluation runs are triggered out-of-band
(CLI/script), not per-HTTP-request, unlike the existing six repositories.
No ADR-0010-style database trigger is added to the four new tables; their
integrity guarantee is one-shot-insert application discipline (no
update/delete in the repository protocols) plus an `AuditEvent` recorded via
the existing `audit.record_event()` path for every benchmark run, matching
how `assessments` is audited at the application layer without a table
trigger of its own.

**API boundary:** Phase 4A's evaluation API, if any, is read-only
(`GET` only). No endpoint trains a model, accepts a model upload, executes
arbitrary code, or implies operational deployment readiness. Running a
benchmark is a local, developer-triggered operation invoked out-of-band, not
an HTTP write endpoint.

## Consequences

- `docs/roadmap.md`'s phase table gains a `Phase 4A` row (this ADR) and its
  `Later phases` row is narrowed to the remaining undefined items (frontend
  analyst dashboard, retrieval, real provider integration, MCP exposure).
- Repository, application-service, and API additions for Phase 4A follow the
  existing acyclic dependency direction established by ADR-0009
  (`schemas -> {scoring, review, audit, features, labeling} -> {orchestration,
  evaluation} -> services -> api`), extended, not replaced, by this ADR.
- Any future phase that introduces a real trainable/statistical model, or
  that wants true longitudinal event-history features, requires its own ADR
  and is not authorized by this one.
- Any future phase that wants to benchmark against real (non-synthetic)
  ingested data remains gated by `docs/safety-and-scope.md`'s existing
  real-dataset ADR requirement; nothing in Phase 4A's design (dataset
  snapshots are built directly from `generate_dataset(seed, count)`, never
  from an injectable or pluggable scenario source) creates a path around
  that gate.
- Every Phase 4A benchmark report is a synthetic-benchmark diagnostic, not a
  real-world predictive-validity claim, and must say so prominently — this
  is a permanent characteristic of any benchmark built on the current
  generator, not a Phase-4A-specific gap expected to be "fixed" later.
