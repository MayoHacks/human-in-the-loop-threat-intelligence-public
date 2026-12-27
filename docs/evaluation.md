# Evaluation (Phase 4A)

See [`adr/0011-define-phase-4a-evaluation-foundation.md`](adr/0011-define-phase-4a-evaluation-foundation.md)
for the full decision record. This document is the practical reference: what
each module does, how the pieces fit together, and how to reproduce a
benchmark run.

**Every benchmark result produced by this system applies only to the
synthetic benchmark environment.** It measures whether a predictor can
recover the deterministic synthetic-data generator's own scenario-generation
structure -- it is not, and must never be read as, a validated real-world
predictive-performance claim. See "Leakage and disclosure policy" below.

## Module layout

```
backend/app/features/    FeatureSetDefinition, extract_features (pure)
backend/app/labeling/    LabelDefinition, compute_label (pure)
backend/app/evaluation/  predictor contract, dataset snapshots, splitting,
                          metrics, the pure BenchmarkRunner
backend/app/services/evaluation.py
                          BuildDatasetSnapshot, RunBenchmark (the only things
                          that touch a repository)
backend/app/db/evaluation_models.py, backend/app/repositories/evaluation_*,
backend/app/adapters/memory_evaluation.py,
backend/app/adapters/postgres/evaluation_*
                          sibling persistence layer (see "Persistence" below)
backend/app/api/v1/routes/evaluation.py
                          bounded, read-only (GET-only) API
```

Dependency direction extends, without replacing, ADR-0009's existing chain:
`schemas -> {scoring, review, audit, features, labeling} -> {orchestration, evaluation} -> services -> api`.
`evaluation` may adapt `scoring.interfaces.RiskModel`; `scoring`/`features`/`labeling`
never import from `evaluation`.

## Dataset snapshots

A `DatasetManifest` (`app.evaluation.dataset`) is an immutable, checksummed
description of one dataset: a generator `seed`, a `scenario_count`, a
`feature_set_version`, a `label_definition_version`, a `split_config`, and a
`checksum` covering the deterministic content derived from all of those. It
is never built from real or ingested data -- `build_dataset_snapshot` always
regenerates its scenarios via the existing Phase 1 generator,
`synthetic_data.generators.scenario_generator.generate_dataset(seed, count)`.
Feature vectors and per-row derived values are never independently
persisted: they are always recomputable from `(seed, scenario_id,
feature_set_version)`, and every benchmark run re-verifies a manifest's
checksum against freshly regenerated data before scoring anything, so a
stale or tampered manifest is a hard failure
(`DatasetChecksumMismatchError`/`DatasetGeneratorVersionMismatchError`), not
a silently-accepted input.

## Labels

`compute_label` (`app.labeling.labels`) derives ground truth **only** from a
`Scenario`'s own `signal_level`, `is_contradictory`, and `is_incomplete`
fields -- fields the synthetic generator assigns before, and independently
of, the deterministic assessment's `risk_score`. It never reads
`scenario.assessment` at all; this is enforced both behaviorally (a test
asserts label output is unchanged across scenarios differing only in their
`assessment`) and structurally (a test asserts the literal substring
`"assessment"` never appears in `compute_label`'s source).

Ambiguous scenarios (`is_contradictory or is_incomplete`) are excluded from
metrics by default (`LabelDefinition.ambiguous_policy = "exclude"`).

## Features

`extract_features` (`app.features.extraction`) computes 22 features from
within-scenario structure only (evidence/entity counts, timing deltas,
reliability/corroboration mix, missingness indicators, and the assessment's
own `confidence`/`uncertainty` statements). It hard-denies four fields --
`risk_score`, `risk_tier`, `review_status`, `human_approved` -- both by name
(a test checks `FeatureSetDefinition.feature_names`) and structurally (a
test checks `extract_features`'s source for those literal substrings): these
are the deterministic baseline's own verdict, and letting a future model see
them would mean evaluating "can you recover the old model's answer," not
"can you predict the synthetic ground truth."

## Leakage and disclosure policy

Everything else -- evidence/entity counts, reliability mix, confidence,
uncertainty -- **is** correlated with the label, because the generator
assigns both the label (`signal_level`) and most of these fields from
disjoint, signal-level-keyed lookup tables (see
`synthetic_data/generators/scenario_generator.py`). This is not a bug to
eliminate -- it's inherent to how this generator produces synthetic ground
truth, and some correlation between features and label is what makes
prediction possible at all. Instead of stripping every correlated feature
(which would leave nothing to predict from), every dataset manifest,
benchmark result, and API/report output carries a fixed, non-empty
`disclosure` field stating that results measure recovery of synthetic
generator structure, not real-world predictive validity. Treat any benchmark
number accordingly.

## Split strategy

`split_dataset` (`app.evaluation.splitting`) sorts non-excluded scenarios by
`generated_at` ascending (ties broken by `scenario_id`) and cuts them into
train/validation/test/holdout by configured fractions
(`SplitConfig`, default 60/20/15/5). Since each `Scenario` is already an
atomic, self-contained case with no cross-scenario entity/event linkage,
"grouping complete scenarios into one split" is automatically satisfied --
the only real discipline is temporal. **Honest limitation:** the current
generator draws each scenario's timestamp independently at random, so
today's dataset has no real temporal structure to leak across yet; the
temporal split is the correct leakage-safe design for when the generator
eventually produces temporally structured data, not a protection this
system can currently demonstrate. A test documents this directly rather than
implying otherwise.

Random row-level splitting is not offered.

## Predictor contract

`Predictor` (`app.evaluation.predictor`) is model-independent:
`predict(self, input: PredictorInput) -> PredictionResult`. `PredictorInput`
structurally cannot carry a label -- it bundles raw domain records (for the
rule-based baseline, which needs them) and a precomputed `FeatureVector`
(for a future statistical model, which would use only `.features.values`).
`EvaluationCase` (= `PredictorInput` + the matching `LabelResult`) is
assembled only inside the benchmark runner/metrics code, never passed to
`predict()`. `RuleBasedPredictorAdapter` wraps the existing `RiskModel`
(constructor-injected, per ADR-0003) as the first, and for Phase 4A the
only, `Predictor` implementation; it never abstains.

## Metrics

`app.evaluation.metrics` is stdlib-only (no NumPy, no pandas -- Phase 4A
ships no trainable model, so a modeling library has nothing to do yet).
Every metric returns a `MetricValue` (`value: float | None`,
`undefined_reason: str | None`) rather than raising or silently returning
`0.0` when undefined. Pinned choices: decision comes from the predictor's
own `outcome` (never re-thresholded here); PR-AUC/ROC-AUC use trapezoidal
integration; calibration uses 10 equal-width bins by default; ranking ties
break `(score desc, scenario_id asc)`. `accuracy` is computed but never the
headline metric anywhere.

## Benchmark runner

`BenchmarkRunner.run(manifest, predictor, *, metrics_config, computed_at)`
(`app.evaluation.benchmark`) is pure -- zero repository dependency. It
regenerates scenarios via a **hard-coded** call to `generate_dataset` (never
an injectable scenario source, so a real/ingested dataset can never be
substituted without a new, explicitly-reviewed design decision and the
`docs/safety-and-scope.md` real-dataset ADR gate), checksum-verifies the
manifest, scores every scenario, and reports `test_metrics` (the primary
result, computed over the TEST split only) plus `metrics_by_split` and
subgroup breakdowns by `EventCategory` and label severity. It never mutates
`observed_events`/`assessments`/`audit_events`, and never auto-promotes
anything.

## Persistence

Four tables, added as a **sibling** to the existing six (`dataset_manifests`,
`benchmark_runs`, `metric_results`, `predictions` -- see
`app.db.evaluation_models`), behind a sibling `EvaluationRepositoryBundle`/
`EvaluationPostgresUnitOfWork` rather than an extension of the existing
`RepositoryBundle`/`PostgresRepositoryBundle`. `RunBenchmark` writes
`benchmark_runs` + `metric_results` + `predictions` atomically in one
transaction, then appends one `AuditEvent`
(`AuditAction.BENCHMARK_RUN_RECORDED`) via the existing, separate audit
repository -- that append is **not** part of the same transaction (a
documented consequence of keeping the existing six-repository contract's
blast radius at zero, not a defect).

## API

`GET /api/v1/evaluation/dataset-manifests/{dataset_id}`,
`GET /api/v1/evaluation/benchmark-runs/{benchmark_run_id}`,
`GET /api/v1/evaluation/benchmark-runs` -- read-only, GET-only, no request
body anywhere. Running a benchmark is a local, developer-triggered operation
(see below), never an HTTP write.

## Reproduction

From `backend/`, with `DATABASE_URL` set if using the Postgres backend
(otherwise everything below also works against the in-memory adapters in a
short Python script or a test):

```python
from uuid import uuid4
from datetime import datetime, UTC

from app.evaluation.dataset import build_dataset_snapshot
from app.evaluation.benchmark import BenchmarkRunner
from app.evaluation.baseline import RuleBasedPredictorAdapter
from app.evaluation.metrics import MetricsConfig
from app.evaluation.splitting import SplitConfig
from app.features.registry import resolve_feature_set
from app.features.feature_set import DEFAULT_FEATURE_SET
from app.labeling.registry import resolve_label_definition
from app.labeling.label_set import DEFAULT_LABEL_DEFINITION
from app.scoring.rules import RuleBasedRiskModel

manifest, warnings = build_dataset_snapshot(
    dataset_id=uuid4(),
    seed=42,
    scenario_count=200,
    feature_set=resolve_feature_set(DEFAULT_FEATURE_SET.version),
    label_definition=resolve_label_definition(DEFAULT_LABEL_DEFINITION.version),
    split_config=SplitConfig(),
    created_at=datetime.now(UTC),
)

result = BenchmarkRunner().run(
    manifest,
    RuleBasedPredictorAdapter(RuleBasedRiskModel()),
    metrics_config=MetricsConfig(),
    computed_at=datetime.now(UTC),
)
print(result.disclosure)
print(result.test_metrics.model_dump_json(indent=2))
```

Building the same `(seed, scenario_count, feature_set_version,
label_definition_version, split_config)` twice always produces the same
`checksum` -- that reproducibility is itself what `BenchmarkRunner`
re-verifies on every run. Persisting the result (`app.services.evaluation`)
and querying it back is a local, developer-triggered operation via the
application services, not something Phase 4A exposes over HTTP.

Generated JSON/text reports (when a future CLI wrapper writes them) belong
under `backend/.artifacts/`, `.gitignore`d -- never committed, always
reproducible from a manifest's seed and a run's recorded config.

## Known limitations (see ADR-0011 for the full record)

- No true multi-event, per-entity longitudinal history in the current
  generator -- each `Scenario` is one self-contained case, so rolling-window,
  trend, and cross-event sequence-transition features, and a genuine
  time-to-detection metric, are not implemented; they would need a Phase 1
  generator change and its own ADR.
- Benchmark numbers measure synthetic-generator-structure recovery, not
  real-world predictive validity (see "Leakage and disclosure policy"
  above) -- a permanent characteristic of any benchmark built on this
  generator, not something a later Phase 4A change is expected to "fix."
- The temporal split does not yet protect against a demonstrated leak, since
  the generator's timestamps aren't currently correlated with anything.
