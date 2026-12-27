# 0012. Define Phase 4B: trained baseline models, calibration, uncertainty, and model-artifact governance

## Status

Accepted.

## Context

Phase 4A (ADR-0011, accepted) built an evaluation-first foundation —
deterministic versioned features, synthetic-truth labels, immutable dataset
snapshots, leakage-safe temporal splitting, a model-independent
`Predictor` contract, metrics (including calibration and abstention
primitives), a benchmark runner, and read-only evaluation persistence —
explicitly *before* any trained model existed. ADR-0011's own Consequences
section states: "Any future phase that introduces a real
trainable/statistical model... requires its own ADR and is not authorized
by this one."

`docs/roadmap.md`'s phase table stops at Phase 4A; its "Later phases" row
is explicitly "Not yet defined" and names only frontend analyst dashboard,
retrieval, real provider integration, and MCP exposure — none of which is
this work. Proceeding without first updating the roadmap would repeat the
documented phase-numbering failure mode already corrected twice (see
`docs/roadmap.md`'s "Phase-numbering history" section and ADR-0009).

This ADR authorizes introducing the project's first real trained model —
logistic regression, fit through the existing, unmodified `Predictor`
contract — together with probability calibration, bounded uncertainty and
abstention, and the project's first genuine model-artifact trust boundary
(loading a serialized model is a new code-execution risk surface nothing
in Phases 1–4A had to handle).

## Decision

Define **Phase 4B — trained baseline models, calibration, uncertainty, and
model-artifact governance** as the next roadmap phase after 4A, and record
it in `docs/roadmap.md`'s phase table.

**In scope for Phase 4B:**

- A trained logistic-regression model as the only new algorithm this
  phase, fit through the existing, unmodified
  `app.evaluation.predictor.Predictor` contract
  (`backend/app/training/`). The training contract is deliberately
  extensible (an `AlgorithmId` registry) so a second, nonlinear comparison
  model can be added in a later, separately approved phase without
  redesigning the contract — but no such model is introduced here.
- A model-independent training contract (dataset input, hyperparameter
  grid, preprocessing spec, calibration/threshold/abstention
  configuration) mirroring Phase 4A's dataset/predictor contract style.
- A dedicated, deterministic three-way validation carve-out
  (`validation_tune` / `validation_calibration` / `validation_policy`)
  applied only to scenarios Phase 4A already assigned to `VALIDATION`,
  never touching `TEST` or `HOLDOUT`.
- Deterministic preprocessing (centering/scaling/imputation/OOD bounds)
  fit on `TRAIN` only and shared between training and inference.
- Bounded grid-search hyperparameter selection on `validation_tune`.
- Sigmoid (Platt) probability calibration fit on `validation_calibration`
  only, with a defined minimum-sample gate and an explicit, documented
  no-calibration fallback when the gate fails. Isotonic calibration is
  explicitly deferred to a later, separately approved decision.
- Deterministic threshold selection on `validation_policy` only.
- Bounded, deterministic, explainable uncertainty/abstention checks
  (threshold-margin, calibration-bin support, missingness, bounded IQR-based
  out-of-distribution, schema check), routing through the existing
  `PredictionOutcome.ABSTAIN` — no learned anomaly/OOD model.
- A plain-JSON model-artifact format for logistic regression only (no
  pickle, joblib, or skops, anywhere), with path confinement, atomic
  writes, and mandatory checksum and manifest-agreement verification
  before every load.
- A model manifest, model card, and a hybrid model-lifecycle design: an
  append-only lifecycle-event log as the authoritative record, with a
  mutable `current_status`/`state_version` projection maintained only
  atomically with each appended event, gated by mandatory human approval
  before a model may reach `APPROVED_FOR_SYNTHETIC_EVALUATION` or
  `REJECTED`.
- A separate, explicit human-authorized gate
  (`model_holdout_authorizations`) before any evaluation may read the
  `HOLDOUT` split.
- Evaluation and baseline comparison reusing the existing, unmodified
  `BenchmarkRunner` and `metrics.py` — no new metrics math.
- PostgreSQL persistence for training runs, model manifests, artifacts,
  calibration results, lifecycle events, and holdout authorizations,
  behind a new **sibling** repository bundle
  (`TrainingRepositoryBundle`/`TrainingPostgresUnitOfWork`), following the
  Phase 4A `EvaluationRepositoryBundle` precedent.
- A small set of read-only `GET` endpoints for training runs and models,
  plus exactly one bounded, trusted-model inference endpoint
  (`POST /api/v1/models/{model_id}/inference`) that accepts only a
  pre-existing, registered dataset-snapshot id plus a scenario id within
  it (never a raw `observed_event_id`, which cannot be reconstructed into
  the `Scenario` shape `extract_features` requires -- Phase 3A never
  ingests `SourceRecord`s; see Task #7's decision and
  `docs/model-governance.md`), serves only models with `current_status ==
  APPROVED_FOR_SYNTHETIC_EVALUATION`, and performs no approval, promotion,
  deployment, or autonomous action.
- CLI-only tooling (new `backend/scripts/`) for training and every
  lifecycle-mutating action (approve/reject/retire/mark-candidate/
  authorize-holdout-evaluation).

**Explicitly out of scope for Phase 4B** (deferred to later phases, each
requiring its own ADR when it happens): RandomForest or any other
nonlinear/ensemble model; isotonic calibration; k-fold or any
cross-validation scheme other than the fixed temporal carve-out; online
learning or automated retraining; automated model promotion or
deployment; any HTTP endpoint that mutates model lifecycle state; any
authentication/authorization mechanism (unchanged residual risk from
ADR-0009); real-world data ingestion; LLM integration; frontend
development; time-to-detection metrics (unchanged from Phase 4A).

**Safety-and-scope reaffirmation, recorded here because it governs what
"trained model" is allowed to mean in this phase** (see
`docs/safety-and-scope.md`):

- **Synthetic data only.** Training operates exclusively on
  `generate_dataset(seed, count)` snapshots already governed by Phase 4A's
  `DatasetManifest`. No real-world data ingestion path is introduced or
  enabled by this ADR; that remains gated by `docs/safety-and-scope.md`'s
  existing real-dataset ADR requirement.
- **Existing feature leakage denylist is unchanged and reaffirmed.**
  `risk_score`, `risk_tier`, `review_status`, and `human_approved` never
  enter any feature vector used for training, calibration, or inference —
  unchanged from ADR-0011.
- **Mandatory disclosure.** Every new manifest, report, model card, and
  API response introduced by this phase carries a non-empty `disclosure`
  or equivalent statement that reported performance measures recovery of
  synthetic generator structure, not real-world (and specifically not
  real-world military) predictive validity.
- **No autonomous action.** A trained model's output remains decision
  support only. Training, calibration, evaluation, and inference never
  trigger an external action; approval, rejection, retirement, and
  candidate-marking all require an explicit, human-initiated call that
  produces an audit record. No component in this phase combines reading
  sensitive assessment data with triggering an action without a human
  decision in between.
- **Traceability is mandatory.** Every model manifest, training run, and
  lifecycle event records provenance (dataset/training-run linkage),
  timestamps, actor, and rationale; lifecycle events are immutable and
  form a complete, replayable history of every state a model has held.

**Model-artifact trust boundary, recorded here because it is a new risk
category for this project:** the logistic-regression artifact is
represented entirely as plain JSON numbers (coefficients, intercept,
preprocessing statistics, optional calibration parameters, threshold).
No `pickle`, `joblib`, `skops`, `cloudpickle`, or any other
object-deserializing format is used anywhere in this phase — closing the
arbitrary-code-execution risk that unsafe model deserialization would
otherwise introduce. Every load path re-verifies the artifact's checksum
against the database-recorded value and cross-checks the artifact's
embedded identity, contract, and dependency fields (`model_id`,
`algorithm_id`, `training_run_id`, `feature_set_version`,
`label_definition_version`, `ordered_feature_schema`,
`dependency_metadata`) against the persisted `ModelManifest`/
`TrainingRunRecord` before use; a mismatch on any check is refused, never
silently tolerated. The artifact is stored durably beneath a configured,
path-confined filesystem root (`FilesystemArtifactStore`, written
atomically) and loaded only through `TrustedArtifactLoader`, which never
accepts a caller-supplied path — see `docs/model-governance.md` for the
full schema, write/load sequence, and configuration reference.

**Persistence boundary:** Phase 4B adds six new PostgreSQL tables
(`training_runs`, `hyperparameter_trials`, `model_manifests`,
`model_artifacts`, `calibration_results`, `model_lifecycle_events`)
behind a new **sibling** repository bundle
and unit-of-work (`TrainingRepositoryBundle`, `TrainingPostgresUnitOfWork`),
not an extension of `RepositoryBundle`/`PostgresRepositoryBundle` or of
Phase 4A's `EvaluationRepositoryBundle` — for the same reason Phase 4A gave
for its own sibling bundle: training runs are triggered out-of-band
(CLI), not per-HTTP-request, and keeping bundles separate keeps each
existing bundle's blast radius at zero. `model_manifests.current_status`
and `state_version` are the only genuinely mutable columns anywhere in
this project's schema (every other table across Phases 1–4B is
insert-only); their mutation path is narrowed to a single atomic
repository method that appends the corresponding immutable lifecycle event
in the same transaction, so it is structurally impossible to change a
model's status without a matching event in the log.

**API boundary:** Phase 4B's new endpoints are read-only (`GET`) with
exactly one exception — a bounded trusted-model inference endpoint that
accepts only a pre-existing, registered dataset-snapshot id plus a
scenario id within it, never a raw feature payload, file, model upload,
algorithm name, or executable content, and only serves models already
carrying explicit human approval. No endpoint
trains a model, changes model lifecycle state, or implies autonomous
operational deployment. Given this project's documented lack of an
authentication mechanism (ADR-0009's residual risk, still unaddressed),
every lifecycle-mutating action (approve, reject, retire, mark-candidate,
authorize-holdout-evaluation) stays CLI/internal-application-service-only
in this phase, not HTTP-exposed.

## Consequences

- `docs/roadmap.md`'s phase table gains a `Phase 4B` row (this ADR) and its
  `Later phases` row is unchanged (frontend analyst dashboard, retrieval,
  real provider integration, MCP exposure remain undefined).
- Repository, application-service, and API additions for Phase 4B follow
  the existing acyclic dependency direction established by ADR-0009 and
  extended by ADR-0011 (`schemas -> {scoring, review, audit, features,
  labeling} -> {orchestration, evaluation, training} -> services -> api`).
  `app/training/` sits beside `app/evaluation/` and is never imported by
  it.
- Any future phase that introduces a second trainable algorithm (e.g. a
  nonlinear comparison model), isotonic calibration, cross-validation,
  automated retraining, automated promotion, or any authenticated/
  HTTP-exposed lifecycle-mutating action requires its own ADR and is not
  authorized by this one.
- Every Phase 4B training run, model manifest, calibration report, and
  inference response is a synthetic-benchmark artifact, not a real-world
  predictive-validity claim, and must say so prominently — a permanent
  characteristic of any model built on the current generator, not a
  Phase-4B-specific gap expected to be "fixed" later.
- Bitwise reproducibility is guaranteed only for a fixed
  `(seed, scikit-learn version)` pair; metric-level (not necessarily
  bit-for-bit) reproducibility is the guarantee across scikit-learn patch
  version changes. This limitation is recorded here rather than
  overclaimed.
