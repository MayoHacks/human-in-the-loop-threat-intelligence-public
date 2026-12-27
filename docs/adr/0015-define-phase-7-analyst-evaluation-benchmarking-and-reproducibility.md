# 0015. Define Phase 7: analyst evaluation, benchmarking, and reproducibility

## Status

Accepted. This ADR and its companion Phase 7 plan
were reviewed for architecture, security, and test coverage at Phase 7 closeout. Tasks 7A through 7F (see Decision)
are implemented on branch `phase-7-analyst-evaluation-benchmarking`:
`backend/app/analyst_evaluation/{cases,metrics,benchmark,comparison}.py`,
`backend/scripts/run_analyst_benchmark.py` (`--seed`/`--compare-anthropic`),
and `backend/tests/integration/test_end_to_end_agentic_workflow.py`. This
acceptance closes Phase 7's implementation scope and, together with it,
Task 6G's scope carried forward from ADR-0014; it does not itself
constitute production readiness, accreditation, or operational deployment
for any Phase 7 component -- see `docs/safety-and-scope.md` for the
standing constraints that continue to apply regardless of implementation
completeness. This ADR did not itself authorize starting any task -- each task required its own approved plan
before implementation began, exactly as ADR-0013 required for Phase 5A's
tasks and ADR-0014 required for Phase 6's.

## Context

Phase 6 (ADR-0014) is merged to `main` (PR #9, tasks 6A-6F, post-merge
verification passed 2026-08-16). ADR-0014's own "Evaluation-truth
isolation" section names a seventh task, **Task 6G**, as the sole future
component "structurally permitted to read retrieval-evaluation or
analyst-evaluation ground truth" -- an `app/analyst_evaluation/` benchmark
package. Task 6G was never started: `app/analyst_evaluation/` does not
exist, no benchmark runner, metrics module, or end-to-end integration test
was committed, and ADR-0014 itself is still marked "Proposed," never
flipped to "Accepted," pending exactly the closure this ADR now performs
alongside Phase 7's definition.

A read-only post-Phase-6 planning assessment confirmed Task 6G is the only
next-phase work item the repository itself already defines -- no roadmap
or ADR names a "Phase 7" scope of its own, and `docs/roadmap.md`,
`README.md`, `docs/architecture.md`, and `docs/open-questions.md` are all
stale relative to the merged Phase 6 state (none mention Phase 6 at all).
The user reviewed that assessment and approved four governing planning
decisions, recorded in Decision below, before this ADR was drafted.

The system Phase 6 built is architecturally sound but empirically
unvalidated at the system level: no infrastructure exists to measure
grounding quality, verifier detection behavior, abstention/uncertainty
preservation, or deterministic-vs-Anthropic comparison across more than
one hand-run example. This ADR closes that gap without adding new AI
capability, new providers, a frontend, or any change to
`GroundingVerifier`'s nineteen checks.

## Decision

Define **Phase 7 -- Analyst Evaluation, Benchmarking, and
Reproducibility** as the next roadmap phase after 6, realizing Task 6G's
scope and closing Phase 6's outstanding documentation debt. Phase 7 adds
exactly one new package, `backend/app/analyst_evaluation/`, that measures
the already-built, already-trusted Phase 6 pipeline -- it introduces no
new provider, no new verifier check, no new persisted table, and no new
production code path.

### Governing planning decisions (approved before drafting, binding on every task below)

1. **File-based artifacts, not a persistence layer.** Benchmark/evaluation
   results are reproducible derived output, not authoritative operational
   state. No evaluation database tables, repositories, migrations, or
   `UnitOfWork` are added. Generated reports live under
   `backend/.artifacts/analyst_evaluation/`, which the existing
   `backend/.artifacts/` blanket `.gitignore` entry already covers (see
   D3) -- mirroring the identical Phase 4A precedent (`.gitignore`
   lines 34-47: benchmark reports "reproducible from a dataset manifest's
   seed and a benchmark run's recorded config -- never committed").
2. **Anthropic is mocked in CI, real calls are opt-in and local only.**
   Normal CI exercises the Anthropic-comparison code path with a
   hand-authored synthetic mock, zero credentials, zero network calls. A
   real Anthropic comparison run is explicit, local, credential-gated, and
   never required, recorded as a raw-response fixture, or committed as a
   live-output artifact (D7, D8).
3. **ADR-0014 is accepted as part of this closeout**, without altering its
   accepted decisions -- Phase 6's implementation is done; Task 6G's
   remaining scope becomes Phase 7 (see the companion edit to ADR-0014's
   Status section).
4. **`GroundingVerifier` is not touched.** No redesign, no twentieth
   check, no semantics change "for easier benchmarking." The
   "no-genuine-negative-fixture-constructible" debt on
   `PROVENANCE_PRESENCE`/`SYNTHETIC_DISCLOSURE_PRESENCE`/
   `MODEL_PROVIDER_VERSION_LINKAGE` and `ENTITY_VOCABULARY_CONSISTENCY`'s
   documented false-negative gap are explicitly deferred past Phase 7 (see
   Technical-debt disposition in the companion plan).

### D1 -- The hard evaluation/production isolation boundary

Mirroring ADR-0013's `RetrievalGroundTruthLabel` isolation and ADR-0014's
own restatement of it: **no normal application, agent, or provider code
path may ever receive evaluation-only truth.** Concretely, none of the
following may import from, construct, or receive a value originating in
`app/analyst_evaluation/`'s evaluation-only material:

- `AnalystGenerationRequest` / `AnalystGenerationResult` (D2, ADR-0014)
- `AnalystAgent` (`app/analyst/agent.py`)
- `AnalystModelProvider` implementations (`app/analyst/providers/*.py`)
- `ContextBuilder` (`app/analyst/context_builder.py`)
- `HumanReviewPacket` as constructed for normal (non-evaluation) use
- `EvidenceBundle` as constructed for normal (non-evaluation) use
- any repository or unit-of-work used by the normal CLI/API generation
  paths (`backend/scripts/generate_analyst_narrative.py`,
  `backend/app/api/v1/routes/analyst.py`)

The evaluation package may *construct* trusted synthetic pipeline inputs
(a synthetic `HumanReviewPacket` and its supporting `ExplanationPacket`/
`EvidenceBundle`) and hand them to `AnalystAgent` exactly as any other
caller would -- that is the system under test, not a leak. What must never
happen is the reverse: an evaluation-only *expected value* (a designed
scenario's intended abstention outcome, a case-set label, a benchmark
identifier) flowing into `AnalystGenerationRequest`, the rendered prompt,
or any field `GroundingVerifier` inspects. This boundary is enforced the
same way ADR-0013 enforces it for retrieval: separate modules with no
cross-import from evaluation-only material into production schemas, plus
a structural isolation test (7B). `test_retrieval_evaluation_isolation.py`'s
precedent checks four layers (schema/serialization, persistence
query-shape, bundle-construction, API DTOs); only the first two apply to
Phase 7 by construction -- Phase 7 adds no persistence layer (D3) and no
API routes, so 7B's isolation test covers exactly (a) no evaluation-only
field on any schema `AnalystAgent`/`AnalystModelProvider`/
`GroundingVerifier` consume, and (b) no evaluation-only value reachable
from a constructed `AnalystGenerationRequest`.

**Named concrete risk (security-governance review finding):**
`synthetic_data.generators.evidence_corpus_generator.generate_evidence_corpus()`
-- the one generator `cases.py` calls to obtain synthetic evidence chunks
for a case-seed bundle (D2) -- returns an
`EvidenceCorpusGenerationResult` whose `ground_truth_labels:
list[RetrievalGroundTruthLabel]` field is evaluation-only truth, kept
deliberately separate from `.documents`/`.chunks` by that generator's own
existing design (mirroring the same entanglement ADR-0013 already solved
for Phase 5A). `cases.py`'s case-construction helper must consume only
`.documents`/`.chunks` from this result and must never retain, log,
serialize, count, or otherwise reference `.ground_truth_labels` in any
form -- not even a count or a diversity check. 7B's isolation test reuses
ADR-0013's actual enforcement mechanisms rather than only its documented
layers: it extends `app.schemas.metadata_visibility.EVALUATION_ONLY_FIELD_NAMES`/
`assert_no_evaluation_only_fields()` to cover `AnalystEvaluationCase`/
`AnalystEvaluationCaseSeed`, and adds an AST-based import-direction test
(mirroring `test_evidence_corpus_module_does_not_import_retrieval_evaluation`)
asserting `app/analyst_evaluation/cases.py` never imports
`app.schemas.retrieval_evaluation` and never accesses a
`.ground_truth_labels` attribute anywhere in its source.

**Case-set fixture-content boundary:** Task 7B's checked-in case-set
fixture data is limited to `(seed, case_set_id, case_set_version)`-shaped
configuration values -- it never hand-authors free-text narrative content
outside the existing `app.claims.*`/`synthetic_data.generators.*`
construction path, closing the same loophole ADR-0006 already closed for
Phase 1's generator (a case-set author writing custom claim/citation prose
directly would bypass the reviewed template/name-pool system and its
`reject_real_data_indicators`/content-safety validation).

**Package import rule (mirrors `app/retrieval_evaluation/`'s existing
"zero `app.services`/zero `app.repositories` import" purity rule,
restated in ADR-0014's Consequences):**

| Module | May import | Must never import |
|---|---|---|
| `app/analyst_evaluation/cases.py` | `app.schemas.*`, `app.claims.*` (citation/claim-construction helpers -- e.g. `app.claims.citation.build_citation`), `synthetic_data.generators.*` (Phase 1/5A synthetic scenario/evidence generators), stdlib, pydantic | `app.services.*`, `app.repositories.*`, `app.db.*` |
| `app/analyst_evaluation/metrics.py` | `app.schemas.analyst` (source of `VerificationCheckId`/`VerificationStatus` directly -- not via `app.analyst.verifier`, which merely re-imports them and pulls in a much larger transitive surface), stdlib | `app.services.*`, `app.repositories.*`, `app.db.*`, any provider adapter, `app.analyst.verifier` |
| `app/analyst_evaluation/benchmark.py` | `app.analyst_evaluation.{cases,metrics}`, `app.schemas.analyst`, stdlib | `app.services.*`, `app.repositories.*`, `app.db.*` -- it accepts an **already-constructed** `AnalystAgent` instance from its caller (see D5); it never constructs repositories or a provider itself |

`cases.py`'s inclusion of `app.claims.*`/`synthetic_data.generators.*` is
not a weakening of the isolation boundary -- both are the same trusted,
already-reviewed synthetic-construction machinery every other Phase 1-6
component reuses; the boundary this table protects is `app.services.*`/
`app.repositories.*`/`app.db.*` (persistence and orchestration), never
"any import at all outside `app.schemas`."

Wiring an `AnalystAgent` against in-memory, per-run repositories seeded
with synthetic case data is orchestration, not evaluation logic, and lives
in the CLI script (`backend/scripts/run_analyst_benchmark.py`, Task 7D) --
the one place in Phase 7 permitted to import `app.repositories`/
`app.adapters.memory_*`, exactly mirroring how `run_retrieval_benchmark.py`
already imports `app.services.retrieval_evaluation` while
`app/retrieval_evaluation/*.py` itself stays pure. No Postgres
`UnitOfWork` is ever constructed by any Phase 7 code path (Decision 1).

### D2 -- AnalystEvaluationCase: the case-set contract

```python
# app/analyst_evaluation/cases.py
class AnalystEvaluationCase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    case_id: UUID
    case_set_id: str
    case_set_version: str
    seed: int
    human_review_packet_id: UUID
    # the id of the synthetic HumanReviewPacket this case seeds into the
    # per-run in-memory repositories (D1); the packet itself is built by
    # a deterministic case-construction helper in this module, reusing
    # existing Phase 1/5A synthetic generators and claim/citation
    # construction -- never a hand-duplicated copy of a persisted
    # aggregate's shape
    is_synthetic: Literal[True] = True
    provenance: Provenance
```

**Case-seed bundle:** `AnalystAgent.generate(human_review_packet_id)`
(`app/analyst/agent.py:224`) resolves its input through three repository
protocols -- `HumanReviewPacketRepository.get()` (returning
`(packet, claims, citations, links)`), `ExplanationRepository.get
(packet.explanation_id)`, and `EvidenceBundleRepository.get
(packet.evidence_bundle_id)`. Accordingly, `cases.py`'s case-construction
helper does not build a bare `HumanReviewPacket` -- it builds a complete,
internally cross-referential **case-seed bundle**
(`AnalystEvaluationCaseSeed`: the `HumanReviewPacket`, its `claims`/
`citations`/`links` tuple, its `ExplanationPacket`, and its
`EvidenceBundle`, every id cross-consistent) for Task 7D's CLI to insert
into fresh in-memory repositories, one bundle per `AnalystEvaluationCase`.
This helper reuses `app.claims.*`'s existing claim/citation-construction
functions, `app.claims.review_packet.compose_human_review_packet` (a pure
function over an already-built `ExplanationPacket`/`EvidenceBundle`, no
repository access), and the Phase 1/5A synthetic generators (D1's
corrected import table) rather than hand-assembling parallel
fixture-construction logic.

**`ExplanationPacket`/`EvidenceBundle` construction path (test-auditor
review finding):** `app.explanation.packet`'s existing assembly helpers
(`assemble_logistic_packet`/`assemble_rules_packet`) transitively import
`app.repositories.errors`, which D1's table prohibits for `cases.py` --
they are not an available path here. `cases.py` instead constructs
`ExplanationPacket`/`EvidenceBundle` instances **directly**, via their
ordinary Pydantic constructors, exactly as `backend/tests/fixtures/
analyst/packet_fixtures.py` already does for `HumanReviewPacket` today --
both types are already importable under D1's existing `app.schemas.*`
allowance, so no change to the import table is needed. This is not the
"hand-duplicated copy of a persisted aggregate's shape" the paragraph
above warns against -- that warning is about not reinventing a parallel,
differently-shaped type to stand in for `HumanReviewPacket`; direct
Pydantic construction of the one true schema type, seeded from a
deterministic `random.Random(seed)` exactly as
`evidence_corpus_generator.py` already does, is the same pattern every
Phase 1/5A synthetic generator already uses, not a new one.

No `AnalystEvaluationCase` in Phase 7 carries an "expected value"/ground-
truth field. This is a deliberate, evidence-based scope decision, not an
oversight: every metric in D6 is computed directly from the pipeline's own
produced `AnalystAgentResult` (its `GenerationAttempt`, `AnalystOutput`,
and `VerificationResult`) -- none of Phase 7's approved nine metrics
requires comparing the output against a separately authored "correct
answer." `ABSTENTION_PRESERVATION`/`UNCERTAINTY_PRESERVATION` are already
computed by `GroundingVerifier` itself (D8, ADR-0014); Phase 7's
corresponding metrics (D6 below) aggregate those existing check results,
they do not re-derive them against new evaluation truth. A future metric
that genuinely needs a designed-scenario expected value (e.g., "this case
was authored to force abstention -- did it?") is out of scope for Phase 7
and would extend this contract with its own clearly-isolated
`evaluation_truth` field and its own ADR amendment when a concrete metric
needs it -- not speculatively added now.

Case construction must be deterministic (same `seed` -> byte-identical
synthetic packet), fully synthetic/fictional/non-actionable (same
constraints `docs/safety-and-scope.md` already imposes on every synthetic
generator), and versioned: `case_set_id`/`case_set_version` identify a
checked-in, hand-authored case-set definition (small fixture data,
mirroring Phase 4A's committed dataset-manifest `(seed, scenario_count)`
precedent) -- the case set itself is committed to the repository; a
benchmark *run's output* against that case set is not (D3). Task 7B must
author a case set diverse enough to exercise every path in ADR-0014's D7
lifecycle table that a synthetic packet can reach without a live
Anthropic credential -- including at least one case each for: a
straightforward supported-claim narrative, a packet whose
`should_abstain=True`, and a packet with citations spanning the
`REQUIRED_CITATION_PRESENCE` boundary -- so the metrics in D6 have
something other than uniform trivial input to aggregate over.

### D3 -- File-based benchmark artifact, not a persisted table

A benchmark run produces one JSON report file per invocation, written to
`backend/.artifacts/analyst_evaluation/<run_id>.json` (already covered by
the repository's existing `backend/.artifacts/` `.gitignore` entry -- no
`.gitignore` change is needed). No database table, repository, migration,
or `UnitOfWork` is added for this data (Decision 1) -- this is the one
deliberate divergence from `app/retrieval_evaluation/`'s precedent (whose
results *are* persisted via `RunRetrievalBenchmark`/
`retrieval_evaluation_results`); the rationale is that a Phase 7 benchmark
report is a reproducible research artifact regenerable at any time from
`(case_set_id, case_set_version, seed, provider config)`, exactly like
Phase 4A's own benchmark reports already are (`.gitignore` lines 34-38),
not a fact about the system's operational history that needs a durable,
queryable, append-only record. A future longitudinal evaluation datastore
(trending benchmark results over time, across commits) is out of scope
for Phase 7 and would require its own ADR.

### D4 -- Reproducibility definition and the deterministic result hash

**For the deterministic provider**, "reproducible" means: given the same
source revision (or, at minimum, the same `app.analyst`/
`app.analyst_evaluation` component versions below), the same
`case_set_id`/`case_set_version`, the same `seed`, the same provider
configuration (`provider_id="deterministic"`), the same `prompt_id`/
`prompt_version`, the same `context_builder_version`, and the same
`verifier_version` (`GROUNDING_VERIFIER_VERSION`), two independent
benchmark runs produce **result-hash-equal** reports (see below) -- not
merely "similar," but byte-identical over the canonical result material.

**For the Anthropic provider**, reproducibility never means byte-identical
generated prose -- an API-hosted model is not guaranteed to return the
same completion twice even at the same configuration. Instead,
reproducibility means: the same trusted inputs were used (verifiable via
`input_context_hash`, unchanged from ADR-0014 D2), the same recorded
model/provider/configuration provenance is captured
(`provider_id`/`provider_model_id`/`provider_adapter_version`/
`prompt_version`), the same evaluation machinery and metric definitions
were applied, and every individual run's `VerificationResult` is
independently, deterministically re-checkable against the `AnalystOutput`
it actually produced (re-running `GroundingVerifier.verify()` on a saved
`AnalystOutput` is always reproducible, even when the generation that
produced that `AnalystOutput` was not).

**Why `AnalystOutput.normalized_output_hash` is not reused verbatim:**
`AnalystAgent._hydrate_output`/`_compute_normalized_output_hash`
(`app/analyst/agent.py`) mints each `AnalystNarrativeSegment.segment_id`
via the injected `id_factory` at hydration time, and includes
`str(segment.segment_id)` in the hashed payload. Every real caller in this
codebase (`backend/scripts/generate_analyst_narrative.py`) constructs
`AnalystAgent` with `id_factory=uuid4` -- non-deterministic by
construction, exactly as ADR-0014 intends for production use (a real
`output_id`/`segment_id` must not be guessable or repeatable). Reusing
`normalized_output_hash` as-is in a cross-run equality assertion would
therefore fail even between two runs of the identical deterministic-
provider case, since each run mints fresh random segment ids. Phase 7
does not change `AnalystOutput`, `_compute_normalized_output_hash`, or
`id_factory`'s production default (`uuid4`) to fix this -- both stay
exactly as ADR-0014 defined them. Instead, the Phase 7 result hash defines
its own, narrower, content-only segment digest.

**Deterministic result hash:** a SHA-256 hex digest computed over the
canonical JSON serialization (sorted keys, no whitespace) of exactly:
`schema_version`, `case_set_id`, `case_set_version`, `seed`, `provider_id`,
`provider_adapter_version`, `provider_model_id`, `prompt_id`,
`prompt_version`, `context_builder_version`, `verifier_version`, and, for
each case sorted by `case_id` ascending: `case_id`,
`attempt.status`/`attempt.failure_category`,
`output.should_abstain`/`.abstention_reason_codes`/`.uncertainty_lower`/
`.uncertainty_upper`, and, for each segment **sorted by `sequence_index`**
(never by `segment_id`, which is not reproducible -- see above): only
`segment_kind`, `text`, and `cited_citation_ids` (sorted ascending) --
never `segment_id`, `output_id`, `attempt_id`, or `created_at`, none of
which this hash includes for any case -- plus `verification.overall_status`
and each `verification.checks[].check_id`/`.passed`/
`.is_deterministically_checkable` pair sorted by `check_id`.
**Explicitly excluded from the hash:** every id minted by `id_factory`
(`attempt_id`, `output_id`, every `segment_id`, `verification_id`),
`created_at`/`generated_at` (timestamps), every `latency_ms` field, every
token-usage field, and `provider_request_id` -- all either
non-deterministic-by-design or environment-dependent, mirroring
`app.retrieval_evaluation.metrics.retrieval_latency`'s identical "never a
correctness metric" treatment. Two deterministic-provider runs over the
same case set and configuration must produce the same result hash; a
mismatch is a regression, not an expected variance. Anthropic-path runs
are never asserted equal by hash -- only their input provenance and
re-verifiability are checked (above).

Task 7D's CLI should still construct `AnalystAgent` with a fixed,
case-derived `id_factory` (not production's `uuid4`) purely for manifest
*readability* across repeated runs (stable `case_id` <-> `output_id`
correlation in `AnalystBenchmarkCaseSummary` when a human inspects two
reports side by side) -- this is a usability nicety for Task 7D, never the
mechanism the result-hash equality guarantee depends on, since the hash
above excludes every minted id regardless of whether it happens to be
stable.

### D5 -- Benchmark manifest schema

```python
# app/analyst_evaluation/benchmark.py
class AnalystBenchmarkCaseSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    case_id: UUID
    attempt_status: str          # AttemptStatus value
    failure_category: str | None
    verification_status: str | None   # VerificationStatus value, None if no VerificationResult
    segment_count: int | None
    cited_segment_count: int | None
    latency_ms: int | None
    token_usage_total: int | None


class AnalystBenchmarkManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: str
    run_id: UUID
    case_set_id: str
    case_set_version: str
    seed: int
    source_revision: str | None          # git SHA where available, never required
    provider_id: str
    provider_adapter_version: str
    provider_model_id: str
    prompt_id: str
    prompt_version: str
    context_builder_version: str
    verifier_version: str
    generated_at: UtcDatetime             # informational only -- excluded from D4's hash
    result_hash: str                      # D4
    metrics: dict[str, MetricValue]       # D6, reusing app.evaluation.metrics.MetricValue
    cases: tuple[AnalystBenchmarkCaseSummary, ...]
    is_synthetic: Literal[True] = True
    disclosure: str = Field(min_length=1)
```

**Never included, under any circumstance:** `ANTHROPIC_API_KEY` or any
other credential; a raw Anthropic SDK response object or raw HTTP body;
chain-of-thought or hidden reasoning; an unrestricted rendered prompt
payload (only `prompt_id`/`prompt_version` -- the same "never re-persist
raw prompt context" rule ADR-0014 D11 already applies); real data of any
kind. `AnalystOutput.diagnostic_excerpt`/`GenerationAttempt.failure_detail`
(already bounded and template-constructed per ADR-0014 D6) may appear in
`AnalystBenchmarkCaseSummary` only if a future task adds them explicitly
and re-affirms they remain confined to the D6 diagnostic-message
construction contract -- Phase 7's initial manifest schema above omits
them, since none of the nine approved metrics needs them.

### D6 -- Metric set

All nine metrics are pure functions in `app/analyst_evaluation/metrics.py`
over a completed benchmark run's collected `AnalystAgentResult` values,
reusing `app.evaluation.metrics.MetricValue`'s existing
`value`/`undefined_reason` XOR convention exactly as
`app.retrieval_evaluation.metrics` already does -- a mathematically
undefined case (zero-denominator) reports `MetricValue(value=None,
undefined_reason=...)`, never a fabricated `0.0`.

| Metric | Numerator | Denominator | Eligible population | Zero-denominator behavior | Deterministic? |
|---|---|---|---|---|---|
| `groundedness_rate` | count of `SUPPORTING_SYNTHESIS`/`CONTRADICTING_SYNTHESIS` segments with `len(cited_citation_ids) >= 1` | count of `SUPPORTING_SYNTHESIS`/`CONTRADICTING_SYNTHESIS` segments across all cases in the run | segments of those two kinds only -- `UNCERTAINTY_STATEMENT`/`ABSTENTION_STATEMENT`/`LIMITATION_STATEMENT` are never required to cite (ADR-0014 D6) | undefined -- "no citable-kind segments in this run" | Yes for the deterministic provider; the *value* for the Anthropic provider is real but not hash-asserted (D4) |
| `unsupported_segment_rate` | count of same-kind segments with zero citations | same denominator as `groundedness_rate` | same | undefined, same reason | same |
| `verifier_pass_rate` | count of cases with `verification.overall_status == PASSED` | count of cases where a `VerificationResult` was produced (i.e. `attempt.status == SUCCEEDED`) | excludes pre-verification `FAILED` attempts entirely -- those are a distinct population (attempt failure), not a verifier outcome | undefined -- "no successful generation attempts in this run" | Yes / not-hash-asserted, as above |
| `verifier_fail_rate` | count with `overall_status == FAILED` | same as `verifier_pass_rate` | same | same | same |
| `verifier_limitation_rate` | count with `overall_status == PASSED_WITH_UNVERIFIED_PROPERTIES` | same as `verifier_pass_rate` | same | same | same |
| `abstention_preservation_rate` | count of verified cases whose `VerificationCheckResult` for `check_id == ABSTENTION_PRESERVATION` has `passed=True` | same as `verifier_pass_rate` | reuses the verifier's own already-computed check result -- no separate ground truth (D2) | undefined, same reason | same |
| `uncertainty_preservation_rate` | same pattern for `check_id == UNCERTAINTY_PRESERVATION` | same as `verifier_pass_rate` | same | same | same |
| `generation_latency_ms_mean` / `_median` / `_p95` | -- (three separate descriptive-statistic entries, not a rate) | each computed over `GenerationAttempt.latency_ms` across all attempts where not `None` | all attempts, success or failure, that recorded a latency | undefined -- "no attempts recorded latency" | **No** -- explicitly excluded from any reproducibility assertion (D4), mirroring `app.retrieval_evaluation.metrics.retrieval_latency` |
| `token_usage_total_mean` / `_median` / `_p95` | -- (three separate descriptive-statistic entries) | each computed over, per attempt: `GenerationAttempt.token_usage_prompt + GenerationAttempt.token_usage_completion` when both are not `None` (falling back to `AnalystOutput.token_usage_total` for a `SUCCEEDED` attempt when the provider populated that field instead) | attempts where at least one of those sources yields a value -- a `FAILED` pre-verification attempt with neither field populated is excluded, not counted as zero | undefined -- "no attempts recorded token usage" | **No**, same exclusion as latency; the deterministic provider is not required to report token usage at all |

**Manifest key naming (test-auditor review finding):** `MetricValue` (D5's
`metrics: dict[str, MetricValue]`) holds exactly one scalar per key,
matching `app.evaluation.metrics`/`app.retrieval_evaluation.metrics`'s
existing precedent -- so the two descriptive-statistic rows above are six
manifest keys (`generation_latency_ms_mean`, `_median`, `_p95`,
`token_usage_total_mean`, `_median`, `_p95`), each an independent
`MetricValue`, not one combined "latency" or "token usage" entry.

**`GenerationAttempt` has no `token_usage_total` field** (only
`token_usage_prompt`/`token_usage_completion`, `app/schemas/analyst.py`)
-- the aggregation rule above states exactly how the eligible population
and value are derived instead; an implementation must not invent a
different fallback.

**`verifier_pass_rate` is expected to read `0.0` on every real run, not a
bug (test-auditor review finding):** given ADR-0014's current
nineteen-check set, `_check_unsupported_claim_detection`
(`UNSUPPORTED_CLAIM_DETECTION`) unconditionally sets
`is_deterministically_checkable=False` on every invocation, which means
`overall_status` (`app/analyst/verifier.py`'s `_compute_overall_status`)
can never resolve to plain `PASSED` -- only `PASSED_WITH_UNVERIFIED_
PROPERTIES` or `FAILED`, exactly as ADR-0014 documents
("`PASSED_WITH_UNVERIFIED_PROPERTIES` -- the expected steady state, never
treated as a plain `PASSED`"). `verifier_pass_rate` is therefore
structurally unreachable above `0.0` unless a future ADR changes
`GroundingVerifier`'s check set (explicitly out of scope for Phase 7).
Task 7C's known-answer test for this metric's positive branch must use a
hand-constructed `VerificationResult` fixture -- no real `verify()` call
can produce one -- and Phase 7's reporting must not present a `0.0`
`verifier_pass_rate` as a regression or defect.

`verifier_pass_rate + verifier_fail_rate + verifier_limitation_rate` sums
to `1.0` over their shared denominator whenever that denominator is
nonzero -- a useful sanity check for Task 7C's tests, stated here so a
future reader does not mistake it for a coincidence. No metric in this
table requires a second LLM judge, a semantic-similarity score, or any
open-ended reasoning; each is a closed-form count or aggregate over
already-typed, already-produced fields. Phase 7 makes **no claim** of
operator usefulness, real-world decision quality, or human trust from any
of these nine metrics (D10).

### D7 -- Retrieval metrics: not duplicated here

`Recall@K`/`Precision@K`/`MRR`/`nDCG` already exist, fully implemented and
tested, in `app/retrieval_evaluation/metrics.py` (ADR-0013, Task 5A-5) --
they score `Retriever` output against `RetrievalGroundTruthLabel`, a
concept entirely upstream of and independent from `AnalystAgent`/
`GroundingVerifier`. `app/analyst_evaluation/` does not read
`RetrievalGroundTruthLabel` (D1) and does not reimplement any retrieval
metric. If a future task wants an end-to-end score spanning retrieval
quality through narrative grounding, it composes both packages' existing
metric outputs at the CLI/reporting layer -- it does not merge the two
evaluation packages or duplicate either one's ground-truth schema.

### D8 -- Provider comparison: fairness rules

When a benchmark run is configured to compare `DeterministicTemplate
AnalystProvider` against `AnthropicAnalystProvider`, both providers are
run against:

- the identical `case_set_id`/`case_set_version`/`seed`
- the identical in-memory `HumanReviewPacket`/`ExplanationPacket`/
  `EvidenceBundle` fixtures per case (D1/D2)
- the identical `ContextBuilder` and `AnalystContextBudget`
- the identical `GroundingVerifier` and `verifier_version`
- the identical D6 metric definitions
- the identical human-facing eligibility policy (ADR-0014 D7's lifecycle
  table, unmodified)

Neither provider receives extra evidence, evaluation truth, a relaxed
verification requirement, or any provider-specific scoring exemption. The
comparison output is two `AnalystBenchmarkManifest` reports (one per
provider) plus a small diff/summary produced by the CLI (Task 7F) -- never
a single blended "winner" score, since D4 already establishes the two
providers are not comparable by hash equality, only by the same metric
definitions applied independently to each.

### D9 -- Anthropic CI / live boundary

**Normal CI:** no `ANTHROPIC_API_KEY` is present, no live network call is
attempted, and the Anthropic-comparison code path is exercised only
through a hand-authored, checked-in mock of `AnthropicAnalystProvider`
(reusing the existing mock/structural test pattern already proven in
`backend/tests/unit/analyst/test_anthropic_provider_structural.py`) --
zero credentials, zero real API calls, every time.

**Optional local comparison (Task 7F):** explicit user invocation only
(a dedicated CLI flag, never a default), requires `ANTHROPIC_API_KEY`,
runs only against Phase 7's synthetic case set, has a bounded case count
per invocation (no unbounded/looping live-call usage), never records a
raw provider response as a committed fixture, and never commits a
live-generated `AnalystBenchmarkManifest` by default (D3's
`backend/.artifacts/` output is already gitignored, so this is the
default outcome, not an extra control to add). Absence of a credential
when the Anthropic path is requested results in a clean, typed skip
(mirroring `test_anthropic_provider_live.py`'s existing skip-without-
credentials pattern) -- never a benchmark run failure.

### D10 -- Human-in-the-loop claim boundary

Without external study participants, Phase 7 may measure and report:
pipeline behavior (D6's nine metrics), deterministic reproducibility (D4),
grounding and verifier outcomes, abstention/uncertainty preservation,
latency/token usage, and provider comparison (D8). **Phase 7 must not
claim**: operator effectiveness, improved real-world decision quality,
reduced operator workload, human trust, or real operational accuracy --
none of these can be measured by automated metrics over synthetic data,
and no such study is authorized or conducted by this ADR. Any
researcher/self-review documented as part of Phase 7's artifacts (Task
7A/7F reporting) must be labeled explicitly as qualitative, unstudied
demonstration -- never presented as, or adjacent in phrasing to, validated
human-subject results.

### End-to-end deterministic integration test (Task 7E)

One committed test, `backend/tests/integration/
test_end_to_end_agentic_workflow.py`, spans: synthetic scenario generation
-> score/model -> retrieval -> explanation -> claims/citations ->
`HumanReviewPacket` -> `AnalystAgent.generate()` (deterministic provider
only) -> `GroundingVerifier` -> the human-facing composition-eligibility
decision (`GetHumanReviewPacket`'s allowlist, unmodified). No network
call, no credential, and the case's construction never routes evaluation
truth into any pipeline stage (D1). This test runs in normal CI on every
push, alongside a repeatability test that runs the same case twice and
asserts D4's result-hash equality.

### Task ownership: 7A-7F

**7A -- Documentation and Phase 6 ADR closeout.** Owned files:
`docs/roadmap.md`, `README.md`, `docs/architecture.md`,
`docs/open-questions.md`, `docs/safety-and-scope.md` (LLM-disclosure
reaffirmation only, per ADR-0014 Consequences). Allowed dependencies: none
(prose only). Prohibited: any code change, any rewrite of ADR-0014's or
ADR-0015's accepted decisions beyond the Status-section transition already
performed alongside this ADR. Tests: none (docs-only); a doc-consistency
pass by `architecture-reviewer`. Reviewers: `architecture-reviewer`,
`security-governance-reviewer`. Checkpoint: one commit, docs only.
Definition of done: no repository doc describes the system as pre-Phase-6;
`docs/roadmap.md` carries a Phase 6 row and a Phase 7 "in progress" row.

**7B -- Evaluation contracts and synthetic case set.** Owned files:
`backend/app/analyst_evaluation/__init__.py`, `.../cases.py`, checked-in
case-set fixture data. Allowed dependencies: `app.schemas.*`, existing
Phase 1/5A synthetic generators and claim/citation construction helpers,
stdlib, pydantic. Prohibited: `app.services.*`, `app.repositories.*`,
`app.db.*` (D1). Tests: case-construction determinism (same seed -> same
packet), case-set isolation-boundary test (D1, mirroring
`test_retrieval_evaluation_isolation.py`). Reviewers:
`architecture-reviewer`, `security-governance-reviewer` (isolation
boundary is a safety property). Dependencies: none. Checkpoint: contracts
and fixtures pass tests. Definition of done: case set is deterministic,
seeded, versioned, diverse per D2's minimum-coverage requirement, and the
isolation test passes.

**7C -- Metrics.** Owned files: `backend/app/analyst_evaluation/metrics.py`.
Allowed dependencies: `app.schemas.analyst`, `app.analyst.verifier`'s
public enums, `app.evaluation.metrics.MetricValue`, stdlib. Prohibited:
same as 7B. Tests: one known-answer unit test per metric in D6's table,
plus the pass+fail+limitation-sums-to-1.0 sanity check. Reviewers:
`test-auditor`, `architecture-reviewer`. Dependencies: 7B. Checkpoint:
metrics module complete, unit tests green. Definition of done: every D6
metric has at least one known-answer test and one documented
zero-denominator test.

**7D -- Benchmark runner and CLI.** Owned files: `backend/app/
analyst_evaluation/benchmark.py`, `backend/scripts/
run_analyst_benchmark.py`. Allowed dependencies for `benchmark.py`: as
D1's table states -- it accepts an already-constructed `AnalystAgent` and
never wires repositories itself. The CLI script may import
`app.repositories.*` in-memory adapters, `app.analyst.agent.AnalystAgent`,
and `app.analyst.providers.*`, mirroring `run_retrieval_benchmark.py`'s
existing composition-root role. Prohibited: any Postgres `UnitOfWork`
(Decision 1); any write to a Phase 1-6 table. Tests: runner orchestration
test against the deterministic provider (mandatory in CI); the D4
repeatability test; a manifest-schema round-trip test. Reviewers:
`test-auditor`, `security-governance-reviewer` (confirm no credential/raw-
response material ever reaches the manifest). Dependencies: 7B, 7C.
Checkpoint: runner produces a reproducible report from a fixed seed with
zero credentials. Definition of done: `run_analyst_benchmark.py` runs
end-to-end against the deterministic provider with no network access and
produces a manifest whose `result_hash` (D4) is stable across repeated
runs.

**7E -- End-to-end deterministic integration test.** Owned files:
`backend/tests/integration/test_end_to_end_agentic_workflow.py`. Inputs:
the full existing pipeline plus 7B's case-construction helpers. Allowed
dependencies: whatever the pipeline itself already legitimately needs
(this is a test, not a package-purity-bound module). Tests: itself, must
be green in CI, no network, no credential. Reviewers: `test-auditor`.
Dependencies: 7B (for a synthetic case to drive), otherwise none.
Checkpoint: test added and green. Definition of done: CI runs this test
on every push; it never uses `ANTHROPIC_API_KEY`.

**7F -- Optional deterministic-vs-Anthropic comparison.** Owned files:
extends 7D's CLI script with a `--compare-anthropic` mode and a
comparison-summary formatter; a CI-only structural test proving clean skip
without credentials. Allowed dependencies: same as 7D, plus
`app.analyst.providers.anthropic`. Prohibited: making this path mandatory
in CI (D9); persisting or committing any live-generated manifest.
Tests: structural skip-without-credential test (mandatory, runs in CI);
mocked-Anthropic comparison test (D9, runs in CI); no live-call assertion
anywhere in the committed test suite. Reviewers: `security-governance-
reviewer`, `test-auditor`. Dependencies: 7B-7D. Checkpoint: comparison
mode merged; a live run is verified locally by the user, not by CI.
Definition of done: comparison is reproducible in its inputs and
methodology (D8) given a credential, and fully inert -- clean skip, not a
failure -- without one.

### Explicitly out of scope for all of Phase 7

`GroundingVerifier` redesign or a twentieth check; a verification-
robustness/failure-injection testing campaign (real, deferred debt -- see
the companion plan's technical-debt disposition); an operator dashboard or
any frontend; additional LLM providers beyond the existing Anthropic
adapter; a second LLM-based critic/judge; a multi-agent swarm; embeddings
or vector-database expansion; model fine-tuning; real/live data feeds of
any kind; production deployment or accreditation; any claim of real
operational validation; autonomous action; any human-subject claim without
actual study participants; and any evaluation-result persistence layer
(Decision 1) -- each requiring its own future ADR if ever pursued.

## Consequences

- `docs/roadmap.md` gains a Phase 6 row (backfilled) and a Phase 7 row,
  performed by Task 7A -- not by this ADR alone.
- ADR-0014's Status section is transitioned to Accepted alongside this
  ADR's drafting (see that file's edited Status paragraph); its Decision
  and Consequences sections are unchanged.
- `app/analyst_evaluation/` sits beside `app/retrieval_evaluation/` under
  the identical zero-`app.services`/zero-`app.repositories`-import purity
  rule for its `cases.py`/`metrics.py` modules; `benchmark.py` is
  similarly pure and accepts an already-wired `AnalystAgent` rather than
  constructing one, extending the acyclic dependency direction ADR-0009/
  0011/0012/0013/0014 already established.
- No Phase 7 component writes to any Phase 1-6 database table; the only
  new on-disk artifacts are gitignored JSON reports under
  `backend/.artifacts/analyst_evaluation/`.
- Any future task that persists evaluation results, adds a second LLM
  judge, redesigns `GroundingVerifier`, or claims human-subject validation
  requires its own ADR and is not authorized by this one.
- Every `AnalystBenchmarkManifest` carries a mandatory synthetic-only
  disclosure, mirroring every prior phase's identical requirement.
- This ADR authorizes drafting the companion Phase 7 plan and subjecting
  both to review. It does not itself authorize any
  task; each of Tasks 7A-7F requires its own
  approved plan before it starts, exactly as
  ADR-0014 required for Phase 6's tasks.
