# Model governance (Phase 4B)

See [`adr/0012-define-phase-4b-trained-baseline-models.md`](adr/0012-define-phase-4b-trained-baseline-models.md)
for the full decision record. This document is the practical reference:
what each module does, how training/calibration/lifecycle/artifact/CLI/API
pieces fit together, and how to reproduce a training run — mirroring
[`evaluation.md`](evaluation.md)'s role for Phase 4A.

**Every model artifact, training run, and inference response produced by
this system applies only to the synthetic benchmark environment.** It
measures whether a logistic-regression model can recover the deterministic
synthetic-data generator's own structure — it is not, and must never be
read as, a validated real-world or military predictive-performance claim.
No autonomous action is taken anywhere in this phase: every prediction
remains decision support, and every lifecycle-mutating action requires an
explicit, human-initiated CLI call.

## Module layout

```
backend/app/training/    pure domain logic: preprocessing, hyperparameter
                          selection, calibration, threshold/abstention
                          policy, the canonical artifact schema, the
                          trained predictor adapter (no FastAPI/SQLAlchemy/
                          repository imports; the only package permitted
                          to import scikit-learn/numpy)
backend/app/repositories/training_*.py, training_bundle.py, artifact_store.py
                          Protocols (contracts only)
backend/app/adapters/memory_training.py, memory_artifact_store.py,
                          filesystem_artifact_store.py,
                          postgres/training_*.py
                          in-memory (test/dev), PostgreSQL, and durable
                          filesystem adapters
backend/app/db/training_models.py
                          six training/model-governance tables
backend/app/services/training.py, training_commands.py, training_errors.py,
                          artifact_loader.py, inference.py
                          application services (the only things that touch
                          a repository or the artifact store)
backend/app/api/v1/routes/{models,training_runs}.py
                          bounded read-only API plus one trusted-inference
                          POST route
backend/scripts/          the project's CLI: training, evaluation, every
                          lifecycle-mutating action, and read-only lookups
```

Dependency direction extends, without replacing, ADR-0009/ADR-0011's
existing chain: `schemas -> {scoring, review, audit, features, labeling}
-> {orchestration, evaluation, training} -> services -> api`. `app/training/`
sits beside `app/evaluation/` and is never imported by it. Training/model-
governance persistence is a **sibling** bundle to Phase 4A's evaluation
bundle (`TrainingRepositoryBundle`/`TrainingPostgresUnitOfWork`), not an
extension of it — training/lifecycle actions are triggered out-of-band
(CLI), not per-HTTP-request, so keeping every existing bundle's blast
radius at zero matters more than sharing one abstraction. See
[`architecture.md`](architecture.md) for the full module map.

## Training workflow and leakage boundaries

`StartTrainingRun` (CLI: `train_model.py`) takes a registered `dataset_id`
and `training_config_version` and produces exactly one `TRAINED` model.
Every stage reads only its own designated data:

1. **Preprocessing and final model fit** — `TRAIN` split only
   (`app.training.preprocessing.fit_preprocessing`). Centering/scaling
   statistics, missing-value fill values, and OOD bounds are fit once,
   here, and reused unchanged at inference time.
2. **Hyperparameter selection** — `validation_tune` only
   (`app.training.hyperparameters.select_hyperparameters`), a bounded grid
   search (no k-fold; `MAX_HYPERPARAMETER_TRIALS = 16`), selected by PR-AUC
   with a deterministic lowest-index tie-break. The final chosen candidate
   is refit on `TRAIN` only (never `TRAIN + validation_tune`).
3. **Calibration** — `validation_calibration` only (see below).
4. **Threshold/abstention-policy selection** — `validation_policy` only
   (see below).
5. **Final comparison** — `TEST`, via the unmodified `BenchmarkRunner`
   (`EvaluateTrainedModel`) — never read during training or calibration.
6. **`HOLDOUT`** — never touched by training or ordinary evaluation; see
   "Holdout restrictions" below.

`validation_tune`/`validation_calibration`/`validation_policy` are a
Phase-4B-owned three-way partition of Phase 4A's own `VALIDATION` split
only (`app.training.validation_subsplit.split_validation_subsets`) — the
same deterministic, temporally-ordered cut algorithm as
`app.evaluation.splitting.split_dataset`, applied one level deeper. Phase
4A's `DatasetManifest`/`SplitConfig`/`split_dataset` are unmodified.
Scenario-level grouping and temporal ordering are preserved throughout:
every split (and subsplit) is still a partition of whole scenarios, sorted
by `(generated_at, scenario_id)`, never a random per-row sample.

A dataset's regenerated checksum is re-verified against its stored
manifest before every training run, evaluation, or inference call
(`DatasetChecksumMismatchError`/`DatasetGeneratorVersionMismatchError`) --
a stale or tampered manifest is a hard failure, never silently accepted.

### Calibration

Sigmoid (Platt) calibration only — isotonic calibration is explicitly
deferred to a later, separately approved phase. Fit on
`validation_calibration` only, gated by a fixed minimum-support check
(`CalibrationConfig`: minimum total samples, positive count, negative
count, and scenario count). When the gate fails, the model falls back to
its raw (uncalibrated) score and `app.training.calibration.fit_calibration`
returns a **structured `EvaluationWarning`** (`calibration_insufficient_support`)
recorded alongside the `CalibrationResultRecord` — never a silent
substitution. Given this project's synthetic dataset sizes, the
no-calibration fallback is the common case, not an edge case, and is
documented as such rather than treated as a bug to fix.

### Threshold and abstention

Threshold selection (`app.training.threshold.select_threshold`) runs on
`validation_policy` only, after calibration, so the threshold applies to
whatever score is actually surfaced at inference time. Candidate
thresholds are every distinct `validation_policy` score plus `{0.0, 1.0}`;
ties on the configured objective (`max_f1` by default) are broken toward
the **highest** threshold (more conservative, more abstention-biased) —
deterministic, never randomized. Because candidates are already the set of
distinct scores, this single rule resolves every tie with no further
ambiguity.

Abstention (`app.training.abstention.evaluate_abstention`) is five bounded,
deterministic, explainable checks — threshold-margin, calibration-bin
support, missingness fraction, bounded IQR-based out-of-distribution, and a
feature-schema check — combined by union-of-reasons (every check that
fires is recorded, not just the first). There is no learned anomaly/OOD
model anywhere in this phase. Any check firing routes the case to
`PredictionOutcome.ABSTAIN` (`score=None`), the same outcome
`app.evaluation.metrics` already accounts for in every metric this project
reports.

## Model lifecycle and explicit human approval

```
TRAINED -> EVALUATED -> CANDIDATE -> {APPROVED_FOR_SYNTHETIC_EVALUATION | REJECTED}
APPROVED_FOR_SYNTHETIC_EVALUATION -> RETIRED
CANDIDATE -> RETIRED
```

- **Training** produces `TRAINED` only. **Evaluation** (`EvaluateTrainedModel`,
  CLI: `evaluate_model.py`) atomically transitions `TRAINED -> EVALUATED`
  in the same call that links the model to its `benchmark_runs` row
  (`ModelManifestRepository.record_evaluation`) — evaluation alone never
  approves a model.
- **`APPROVED_FOR_SYNTHETIC_EVALUATION` and `REJECTED` are reachable only
  through an explicit, human-authorized CLI call** (`approve_model.py`/
  `reject_model.py`), each requiring a non-blank `--actor` and
  `--rationale` — there is no automatic promotion anywhere in this
  codebase, and no code path reaches either status as a side effect of
  training or evaluation.
- **At most one model per `(feature_set_version, label_definition_version)`
  contract may hold `APPROVED_FOR_SYNTHETIC_EVALUATION`** at a time,
  enforced at the database layer by a PostgreSQL partial unique index on
  `model_manifests` (matching behavior in the in-memory adapter) — genuine
  concurrency safety, not just an application-level check. `approve_model.py`
  never demotes an existing holder automatically; retiring it first
  (`retire_model.py`) is required before another model may be approved for
  the same contract.
- **Every transition is recorded as a `model_lifecycle_events` row** in the
  same transaction as the `current_status`/`state_version` projection update.
  `PostgresModelManifestRepository.apply_lifecycle_transition` guards the
  update with an optimistic `state_version` match and checks that the event's
  model id matches and its version is exactly one greater than the expected
  version. It does not check that the event's previous state matches the
  projection or that the transition is legal; those rules, including the
  human-actor requirement, are enforced by the lifecycle services in
  `app.services.training`. The database constrains `current_status` to known
  values but does not make that column immutable. Separate database triggers
  reject `UPDATE`/`DELETE` on `model_lifecycle_events` rows and `TRUNCATE` of
  that table (migration `d692b4727a28`).
- **Each human-authorized transition also appends a central audit event** with
  action `AuditAction.MODEL_LIFECYCLE_TRANSITIONED` and subject type
  `ModelManifest`, in the same unit of work as the lifecycle history and
  projection update. The event is emitted by `MarkModelCandidate`,
  `RequestModelApproval`, `RejectModel`, and `RetireModel` in
  `app.services.training` (see [`audit-events.md`](audit-events.md)). There is
  no model-scoped audit read route; the audit route and MCP tool take an
  assessment id. The model's approval history remains readable through
  `GET /api/v1/models/{model_id}/lifecycle` (an accepted gap; see
  `phase-14/claude-tasks.md`).
- Optimistic concurrency: every transition requires the caller's expected
  `state_version` to match; a stale read fails cleanly
  (`ConcurrentLifecycleModificationError`) rather than silently
  overwriting a concurrent change.

## Model card

Every `ModelManifestRecord` carries a fixed `ModelCard` (intended use,
limitations, synthetic-only statement, no-real-world-validity statement),
written once at training time. `get_model_card.py` (CLI) and
`GET /api/v1/models/{model_id}/card` (API) both return this data verbatim,
composed with the manifest's own identity/version fields — no new
computation, and no gating on lifecycle status (a candidate's card is
just as readable as an approved model's).

## CLI usage

All commands accept `--backend {memory,postgres}` (default `memory`,
reads `DATABASE_URL` for `postgres`); every identifier is a UUID and every
lifecycle command requires `--actor`/`--rationale`. Run from `backend/`,
or with `PYTHONPATH=backend` set from the repository root:

```
python -m scripts.train_model --dataset-id <uuid> --algorithm-id logistic_regression \
    --config-version <str> [--backend postgres]
python -m scripts.evaluate_model --model-id <uuid> [--backend postgres]
python -m scripts.get_training_run --training-run-id <uuid>
python -m scripts.list_training_runs
python -m scripts.get_model_manifest --model-id <uuid>
python -m scripts.list_model_manifests
python -m scripts.get_model_lifecycle_history --model-id <uuid>
python -m scripts.get_model_card --model-id <uuid>
python -m scripts.mark_model_candidate --model-id <uuid> --actor <str> --rationale <str>
python -m scripts.approve_model --model-id <uuid> --actor <str> --rationale <str>
python -m scripts.reject_model --model-id <uuid> --actor <str> --rationale <str>
python -m scripts.retire_model --model-id <uuid> --actor <str> --rationale <str>
```

`train_model.py`/`evaluate_model.py` always use the durable
`FilesystemArtifactStore` (see "Artifact-root configuration" below) --
never the in-memory adapter. No script accepts a file path, import
string, shell command, or free-form hyperparameter dictionary; every
output is one deterministic JSON object on stdout, and any failure prints
a single-line, non-leaking JSON error object to stderr with a nonzero
exit code.

## Read-only model metadata API

Every route below is `GET`-only and returns a dedicated response DTO
(never a domain/ORM object), with a mandatory non-empty `disclosure`
field on every training-run/model response:

| Method | Path | Response |
|---|---|---|
| GET | `/api/v1/training-runs` | `list[TrainingRunSummaryResponse]` |
| GET | `/api/v1/training-runs/{training_run_id}` | `TrainingRunDetailResponse` |
| GET | `/api/v1/models` | `list[ModelManifestSummaryResponse]` |
| GET | `/api/v1/models/{model_id}` | `ModelManifestDetailResponse` (includes current lifecycle status) |
| GET | `/api/v1/models/{model_id}/card` | `ModelCardResponse` |
| GET | `/api/v1/models/{model_id}/lifecycle` | `ModelLifecycleHistoryResponse` |

No route trains a model, evaluates it, or mutates its lifecycle status
(mark-candidate/approve/reject/retire) -- those stay CLI-only. There is no
model-upload, artifact-upload, or deployment route anywhere in this API.

## Trusted inference API

`POST /api/v1/models/{model_id}/inference` is the **one** approved
exception to "read-only." Request body:

```json
{"dataset_snapshot_id": "<uuid>", "scenario_id": "<uuid>"}
```

`model_id` is a path parameter. The request accepts **only** these two
identifiers -- never a raw feature dictionary, a raw `Scenario` payload,
an `observed_event_id` alone, an artifact path, or an algorithm choice
(a bare Phase-3A `observed_event_id` cannot be reconstructed into the
`Scenario` shape `extract_features` requires, since Phase 3A never
ingests `SourceRecord`s -- see ADR-0012's Task #7 decision). Required
sequence (`app.services.inference.RunTrustedModelInference`):

1. Load the model's lifecycle projection; require
   `current_status == APPROVED_FOR_SYNTHETIC_EVALUATION` (409 otherwise).
2. Load and fully verify the trusted artifact (`TrustedArtifactLoader` --
   see "Trusted-artifact registration and loading sequence" below).
3. Load the requested dataset snapshot; regenerate and checksum-verify it
   exactly like `BenchmarkRunner`/`StartTrainingRun`.
4. Verify `scenario_id` belongs to that regenerated snapshot (422 if not).
5. Refuse the scenario if it belongs to the `HOLDOUT` split (403; see
   below) -- checked before any prediction is computed.
6. Cross-check the snapshot's `feature_set_version`/`label_definition_version`
   against the model's own manifest (422 on mismatch).
7. Extract features via the unmodified `extract_features`, predict, and
   return the result.

The response always carries the synthetic-only `disclosure` field and
never mutates an assessment, a dataset, or a lifecycle record -- it is a
pure, bounded read-and-score operation. A result with `abstained: true`
is a normal, successful response (mirroring `PredictionOutcome.ABSTAIN`'s
treatment everywhere else in this codebase), not an error.

### Holdout restrictions

Every scenario assigned to the `HOLDOUT` split is refused for inference
**unconditionally**. No holdout-authorization mechanism
(`model_holdout_authorizations`) exists in this codebase yet -- this is a
deliberately stricter, fail-closed posture pending that later, separately
approved capability, not a relaxed one.

## Artifact trust boundary

**This is local development / capstone infrastructure, not a production
model registry.** `FilesystemArtifactStore` writes to a single local
directory on whatever machine runs training. There is no replication, no
backup, no access control beyond the filesystem's own permissions, and no
multi-host distribution. Treat every artifact as reproducible-but-not-backed-up:
if `backend/.artifacts/models/` is lost, every artifact in it can be
regenerated by re-running `train_model.py` against the same
`(dataset_id, config_version)` pair recorded in `training_runs`/
`model_manifests` (bitwise reproducibility holds for a fixed `(seed,
scikit-learn version)` pair; see ADR-0012's Consequences section for the
exact reproducibility guarantee).

### Artifact-root configuration

`app.config.get_artifact_root()` reads `ARTIFACT_ROOT` from the
environment (see `.env.example`). If unset, it defaults to
`backend/.artifacts/models` (resolved relative to the `app/` package, not
the process's current working directory, so the default is identical
regardless of where a script is launched from). The directory is created
if it does not already exist. Configuration fails loudly at the point
`get_artifact_root()` is called -- never on the first artifact read/write
-- if the configured path exists but is not a plain directory, or is a
symlink.

No credential of any kind is involved. `FilesystemArtifactStore` is wired
as the default runtime artifact store everywhere in this codebase (the
FastAPI app, `train_model.py`, `evaluate_model.py`) -- `InMemoryArtifactStore`
is never the default; it is used only by tests and only when a test
explicitly constructs and injects it.

### Local durability limitations

- No backup or replication. A lost or corrupted `ARTIFACT_ROOT` loses
  every artifact in it; recovery is "retrain," not "restore."
- No concurrent-writer coordination beyond what a single filesystem
  provides. This project assumes single-operator local usage, consistent
  with the rest of ADR-0012's residual-risk posture.
- No retention policy or garbage collection. Retired/rejected models'
  artifacts are never automatically deleted.

### Removing local generated artifacts safely

`backend/.artifacts/` (including `backend/.artifacts/models/`) is
git-ignored and safe to delete wholesale between work sessions:

```
rm -rf backend/.artifacts/models
```

This does **not** delete anything from the database (`model_manifests`,
`model_artifacts`, `training_runs`, lifecycle events all remain). After
deleting the directory, any later attempt to evaluate or run inference
against an already-registered model will fail cleanly with a typed
`ArtifactNotFoundError` (surfaced as a 404 over HTTP, or a nonzero exit
with a bounded stderr message from the CLI) -- never a silent success and
never a stack trace. To make that model usable again, retrain it (which
mints a new `model_id`); there is no "re-attach an old manifest to a new
artifact" path, by design.

### Trusted-artifact registration and loading sequence

**Write (`StartTrainingRun`, via the injected `ArtifactStore`):**

1. Build the canonical JSON payload in memory (`app.training.artifact.build_artifact_payload`).
2. Serialize it deterministically (`serialize_artifact_payload`) and compute its SHA-256 checksum.
3. `FilesystemArtifactStore.write` creates a per-`training_run_id` directory, writes the bytes to a temporary file in that same directory, `fsync`s it, and atomically renames it into place with `os.replace` (Python guarantees this rename is atomic when source and destination share a filesystem) -- never writing directly into the final path.
4. The store re-reads the final file and re-verifies its checksum before returning.
5. `StartTrainingRun` persists `training_runs`/`model_manifests`/`model_artifacts`/etc. in one transaction. If persistence fails inside `StartTrainingRun.execute`, it calls `ArtifactStore.discard` to remove the just-written file (best-effort; a cleanup failure is not itself treated as making the failed transaction "succeed"). The artifact file is written before the database commit; if that later commit fails, an unregistered file can remain on disk. With no registered artifact row, that file is never loadable.

**Read (`TrustedArtifactLoader.load(model_id)`, the only load path in this codebase):**

1. Load the model manifest and registered artifact metadata by `model_id` -- never a caller-supplied path. Missing model or artifact metadata raises `RecordNotFoundError`.
2. Read the exact bytes through the injected `ArtifactStore`, which independently re-confines the resolved path beneath the artifact root (rejecting absolute paths, parent traversal, symlinks, and Windows junctions) and enforces a maximum size before returning anything.
3. Recompute the SHA-256 checksum and compare it to the registered value **before** any JSON parsing. A mismatch raises `ArtifactChecksumMismatchError`.
4. Strictly decode UTF-8 and parse JSON, rejecting `NaN`/`Infinity`/`-Infinity` tokens (`ArtifactDecodeError` on any of invalid UTF-8, malformed JSON, or a non-finite token).
5. Validate the decoded payload against the single allowlisted `ArtifactPayload` schema (every field required, every level rejects unknown extra keys) -- `ArtifactSchemaValidationError` otherwise.
6. Cross-check the artifact's self-described `algorithm_id`/`model_id`/`model_version`/`training_run_id`/`feature_set_version`/`label_definition_version`/`ordered_feature_schema`/`dependency_metadata`/`threshold_policy`/`abstention_policy` against the registered `ModelManifestRecord`/`TrainingRunRecord` -- any disagreement raises `ArtifactManifestMismatchError`. This includes cross-checking whether `calibration`/`calibration_bins` are present at all against the registered `calibration_method`: required when it is `"sigmoid"`, forbidden otherwise. The checksum check in step 3 compares the bytes' SHA-256 only with `model_artifacts.checksum`; it does not compare `model_manifests.artifact_checksum`, `artifact_id`, or `artifact_format`. The manifest and artifact tables have no immutability trigger, so these checks do not protect against a database-level edit of the registration followed by a swapped file.
7. Verify the coefficient count matches the declared feature-schema length.
8. Reconstruct a `TrainedModelPredictorAdapter` from the now-fully-verified primitive values, including `calibration_bins` -- the model's fitted, post-calibration bins, embedded verbatim in the artifact and reconstructed exactly as persisted. Calibration is never refit or recomputed during loading. No class named inside the artifact is ever dynamically imported or instantiated.

No predictor is cached across calls -- every `load()` re-reads, re-verifies, and rebuilds from scratch.

### Canonical JSON artifact format

Every artifact is one JSON object, UTF-8 encoded, produced by
`app.training.artifact.serialize_artifact_payload`: sorted keys, compact
separators (`","`/`":"`, no extra whitespace), `allow_nan=False`. Two
calls given an equal payload always produce byte-identical bytes -- this
is the single implementation shared by artifact creation, checksum
calculation, and every test in this codebase; nothing else serializes an
artifact independently.

Top-level shape (see `app.training.artifact.ArtifactPayload` for the
authoritative, strictly-validated schema):

```json
{
  "artifact_schema": "logistic-regression-predictor",
  "artifact_schema_version": "1.0",
  "algorithm_id": "logistic_regression",
  "model_id": "<uuid>",
  "model_version": "<algorithm_version string>",
  "training_run_id": "<uuid>",
  "feature_set_version": "featureset-2026.1",
  "label_definition_version": "labels-2026.1",
  "ordered_feature_schema": ["evidence_count", "..."],
  "dependency_metadata": {"python": "3.12.x", "numpy": "x.y.z", "scikit_learn": "x.y.z"},
  "model_parameters": {"coefficients": [0.12, -0.4], "intercept": -1.3},
  "preprocessing": { "...": "PreprocessingSpec fields" },
  "calibration": {"method": "sigmoid", "a": 1.8, "b": -0.6} | null,
  "calibration_bins": [{"bin_lower": 0.0, "bin_upper": 0.1, "predicted_mean": 0.05, "observed_rate": 0.0, "count": 12}, "..."] | null,
  "threshold_policy": {"threshold": 0.62, "objective": "max_f1"},
  "abstention_policy": { "...": "AbstentionConfig fields" }
}
```

Every value is a plain number, string, list, or mapping. There is no
field anywhere in this schema that holds a Python object reference, a
class name, or executable content.

`calibration_bins` is the model's fitted, post-calibration
`CalibrationBin` list (`app.evaluation.metrics.CalibrationBin`, the same
type Phase 4A's own calibration reporting uses -- not a separate,
artifact-only representation), included verbatim in the canonical JSON
artifact and reconstructed by `TrustedArtifactLoader` exactly as
persisted; calibration is never refit or its bins recomputed during
loading. `calibration` and `calibration_bins` are always both present or
both `null` together -- `null`/`null` is the uncalibrated fallback (the
calibration gate did not pass at training time), and `ArtifactPayload`'s
own schema validation rejects any payload where only one of the two is
`null`.

### Checksum validation

A SHA-256 digest is computed over the *exact serialized bytes* at three
points: immediately after serialization (before the file exists),
immediately after the atomic write (reading the file back from disk), and
on every subsequent load (comparing against the value recorded in
`model_artifacts.checksum`). All three must agree; any disagreement is
treated as tampering or corruption, never silently tolerated or
"repaired."

### Why pickle and joblib are prohibited

Deserializing a `pickle` (or `joblib`, which uses `pickle` internally)
stream can execute arbitrary code chosen by whoever produced the bytes --
loading a model artifact would then mean trusting the artifact's *author*
with full code execution on whatever process loads it, not just trusting
its *numbers*. Every value this project's logistic-regression artifact
needs (coefficients, intercept, preprocessing statistics, optional
calibration parameters, threshold, abstention thresholds) is a plain
number, so representing the whole artifact as allowlisted-schema JSON
closes that risk entirely: parsing JSON can never execute code, and
`TrustedArtifactLoader` never dynamically imports or instantiates
anything named inside the artifact. A structural test
(`test_no_script_module_imports_pickle_joblib_or_subprocess`, and
equivalent checks in `tests/unit/training/test_artifact.py`) asserts that
`pickle`/`joblib`/`cloudpickle` are never imported anywhere in the
artifact-producing or artifact-loading code paths.

## Deferred / out of scope

- **A second trainable algorithm** (e.g. RandomForest or any other
  nonlinear/ensemble model), isotonic calibration, k-fold or any other
  cross-validation scheme, automated retraining or promotion, and any
  HTTP endpoint that mutates model lifecycle state are all explicitly out
  of scope for Phase 4B and require their own future ADR.
- **Authentication/authorization** remain deferred, unchanged from
  ADR-0009's own residual-risk framing -- this is why every
  lifecycle-mutating action stays CLI-only even though the bounded
  inference endpoint is exposed over HTTP.
- **No LLM, retrieval-augmented generation, reinforcement learning, or
  agentic orchestration** exists anywhere in this phase or this project
  to date.
- **No real-world data ingestion.** Training operates exclusively on
  `generate_dataset(seed, count)` snapshots; see `docs/safety-and-scope.md`.

## Inference is synthetic-only and non-operational

The one HTTP endpoint that performs inference,
`POST /api/v1/models/{model_id}/inference`, only ever scores a scenario
from a regenerated, checksum-verified synthetic dataset snapshot
(`app.services.inference.RunTrustedModelInference`) -- never a real-world
observation. Every response carries a non-empty `disclosure` field
stating this plainly. The endpoint performs no lifecycle transition, no
assessment mutation, and no external or autonomous action of any kind; it
requires `current_status == APPROVED_FOR_SYNTHETIC_EVALUATION` (explicit,
prior human approval) and refuses every `HOLDOUT`-split scenario
unconditionally (no holdout-authorization mechanism exists in this
codebase yet). Nothing in this endpoint, or in this project, establishes
real-world or military predictive validity -- see
`docs/safety-and-scope.md`.
