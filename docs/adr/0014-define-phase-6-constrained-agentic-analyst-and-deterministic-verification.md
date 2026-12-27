# 0014. Define Phase 6: constrained agentic analyst and deterministic verification

## Status

Accepted. This ADR and its companion Phase 6 plan
were reviewed once for architecture, security, and test coverage (seven blocking findings, recorded in the plan's
section N); all seven were addressed in a subsequent remediation pass to
this ADR and the plan (2026-08-08). Tasks 6A through 6F (see Decision) are
implemented and merged to `main` via PR #9, with post-merge verification
passed (2026-08-16). **Task 6G** -- the `app/analyst_evaluation/` benchmark
package named in this ADR's "Evaluation-truth isolation" section -- was
not implemented as part of Phase 6; its scope is carried forward as
**Phase 7** (ADR-0015), not abandoned. This acceptance closes Phase 6's
implementation scope; it does not itself constitute production readiness,
accreditation, or operational deployment for any Phase 6 component -- see
`docs/safety-and-scope.md` for the standing constraints that continue to
apply regardless of implementation completeness. This ADR did not itself authorize starting any task -- each task required
its own approved plan before implementation began, exactly
as ADR-0013 required for Tasks 5A-2A through 5A-5.

## Context

Phase 5A (ADR-0013) closed with all seven of its tasks implemented and
merged: a retrievable fictional evidence corpus, deterministic BM25
retrieval, deterministic logistic-regression/rules-based explanation,
deterministic claim/citation construction, and a read-only
`HumanReviewPacket` composition. Every one of those components is
deterministic, rule-based, and fully reproducible. ADR-0003 (accepted at
Sprint 0) already committed this project to a specific shape for
introducing any future real ML/LLM provider: define the abstract interface
first, ship a deterministic mock implementation first, and add a real
provider later "as a new class implementing the same interface, selected
via configuration -- never hard-coded into `orchestration`, `review`, or
`audit`."

This project's capstone goal is a human-in-the-loop agentic AI framework
that "recognizes patterns, produces ranked assessments and evidence-grounded
reasoning, and presents decision-support outputs to human operators." The
deterministic system built through Phase 5A already produces ranked
assessments, evidence-grounded claims, and explanations, but nothing yet
synthesizes those already-computed, already-trusted artifacts into an
analyst-style reasoning narrative. That synthesis step -- and only that
step -- is the gap this ADR closes.

A post-Phase-5A roadmap reassessment considered eight candidate next-phase
directions (constrained agentic analyst, model-provider integration,
multi-agent analyst+verifier, operator dashboard, orchestration/workflow
engine, observability/evaluation expansion, security/authorization,
deployment packaging) and recommended combining the first two into a single
phase, deferring the rest. The user reviewed that reassessment and approved
two governing architecture decisions plus six governing configuration/
persistence/budget decisions, all recorded in Decision below.

## Decision

Define **Phase 6 -- Constrained Agentic Analyst and Deterministic
Verification** as the next roadmap phase after 5A. Phase 6 adds exactly one
LLM-backed reasoning step, gated by exactly one deterministic verifier, over
Phase 5A's already-trusted `HumanReviewPacket`/`AnalysisClaim`/
`EvidenceCitation` records. It introduces this project's first optional
external network dependency and its first optional external credential --
both must remain fully optional for the repository as a whole.

### D1 -- Single analyst, single deterministic verifier (no second LLM)

```
HumanReviewPacket (Phase 5A, read-only, unmodified)
        |
        v
AnalystAgent.synthesize(...)  -- exactly one LLM call per invocation
        |
        v
AnalystOutput (structured, schema-validated)
        |
        v
GroundingVerifier.verify(...)  -- deterministic, pure, no model call
        |
        v
VerificationResult
        |
        v
Human-facing composition (advisory only)
```

One `AnalystAgent` (LLM-backed), one `GroundingVerifier` (deterministic).
No second LLM-based critic/verifier is introduced in Phase 6. Rationale,
captured here because it governs every task below:

1. Phase 5A already provides strong deterministic evidence, provenance,
   ownership, integrity, and evaluation controls; Phase 6 does not need a
   second reasoning system to re-derive what is already trustworthy.
2. The LLM's value is synthesis/reasoning over already-grounded material,
   not a replacement for any deterministic guarantee -- see D-LLM-BOUNDARY
   below.
3. A single LLM invocation per narrative minimizes this phase's
   nondeterministic surface area, which is the surface area every new test,
   audit record, and failure mode in this phase has to account for.
4. A deterministic verifier gives reproducible, inspectable enforcement of
   every machine-checkable invariant (D7) -- the same "inspectable over
   powerful" preference this project has applied consistently (BM25 over
   embeddings, plain-JSON artifacts over pickle).
5. A second LLM would add cost, prompt-management burden, disagreement
   handling, and a second evaluation surface before the first LLM's
   incremental value over the existing deterministic claims/citations has
   been demonstrated at all.
6. Human operators retain final authority regardless of any verifier
   outcome (D-HITL) -- a second automated opinion does not change who
   decides.

A second, LLM-based critic/verifier is **explicitly deferred**, recorded
here as a possible later experimental capability to be evaluated *against*
`GroundingVerifier` only after the Phase 6 baseline exists and has
evaluation data (see `agent_evaluation`, D-EVAL). It is not authorized by
this ADR.

### D2 -- AnalystModelProvider: async, provider-independent, credential-optional

```python
# app/analyst/interfaces.py
class AnalystModelProvider(Protocol):
    provider_id: str
    provider_adapter_version: str

    async def generate_narrative(
        self, request: AnalystGenerationRequest
    ) -> AnalystGenerationResult: ...
```

One interface, async throughout -- no separate sync variant. The rest of
the application/service layer is already async, real model invocation is
network I/O, and every provider (deterministic or real) must conform to the
identical contract; the deterministic provider may resolve immediately
internally but its public method is still `async`. `AnalystGenerationRequest`/
`AnalystGenerationResult` are this project's own frozen Pydantic types --
no provider SDK object (Anthropic's or any future provider's) is a
parameter or return type anywhere in this interface, and no SDK import
appears outside that provider's own adapter module. **The provider owns
model invocation and provider-response normalization into the approved
provider-independent generation DTOs (D2 below). It owns no retrieval,
context selection, domain identity generation, verification, persistence,
audit lifecycle, or human-review authority.** Any future provider
(another commercial API, cloud-hosted, local, or enclave-compatible model
host) implements this same interface and is selected by configuration;
none of those are built in Phase 6.

**Provider-neutral generation contracts (resolves the finding recorded at
remediation time as "§24-2"):**

```python
class AnalystNarrativeSegmentDraft(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    segment_kind: AnalystSegmentKind
    text: AnalystNarrativeText
    cited_citation_ids: tuple[UUID, ...] = Field(default_factory=tuple)


class AnalystGenerationRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    human_review_packet_id: UUID
    rendered_prompt: str
    available_citation_ids: tuple[UUID, ...]
    prompt_id: str
    prompt_version: str
    context_builder_version: str
    input_context_hash: str
    context_budget: AnalystContextBudget  # D10


class AnalystGenerationResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    provider_id: str
    provider_adapter_version: str
    provider_model_id: str
    segments: tuple[AnalystNarrativeSegmentDraft, ...]
    finish_reason: str | None = None
    provider_request_id: str | None = None
    token_usage_prompt: int | None = Field(default=None, ge=0)
    token_usage_completion: int | None = Field(default=None, ge=0)
    token_usage_total: int | None = Field(default=None, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)
```

*`AnalystNarrativeSegmentDraft`* carries only what the generation step
itself produces: `segment_kind`, `text`, and which of the request's
`available_citation_ids` it cites. It has no `segment_id` (assigned only
at hydration, see below) and no `sequence_index` field -- a draft's
position within `AnalystGenerationResult.segments`' tuple *is* its
order, so no redundant ordering field exists on the draft itself.

*`AnalystGenerationRequest`* carries only the already-built, bounded
context (D10) -- never a mechanism for the provider to perform its own
retrieval. `human_review_packet_id` is a bounded identifier (for
correlation/logging), not a database handle. `rendered_prompt` is the
fully template-substituted text (D9) actually sent to the provider.
`available_citation_ids` is the closed set of citation ids the provider
may cite -- the real Anthropic adapter (Task 6F) uses this to constrain
its structured-output/tool-use schema (e.g. an enum of legal citation
ids), not merely as documentation. `context_budget` lets the provider
bound its own call (e.g. a `max_tokens` parameter) to
`max_output_tokens`. None of `rendered_prompt`/`available_citation_ids`
is ever persisted directly -- `input_context_hash` is the persisted,
integrity-checkable proxy for the built context (D11), consistent with
the existing "never re-persist raw prompt context a second time" rule.

*`AnalystGenerationResult`* is the normalized result of one successful
provider call, **narrower than `AnalystOutput`** (D6) and minting no
domain identity or persistence metadata: no `output_id`, no
`segment_id`s, no `schema_version`, no `should_abstain`/
`abstention_reason_codes`/`uncertainty_lower`/`uncertainty_upper` --
those four are never provider-produced at all (D6 already establishes
they are "copied verbatim from the source `HumanReviewPacket`... never
recomputed or re-derived by the agent **or provider**"; `AnalystAgent`
sets them directly from the packet it already holds, so the provider is
never given a chance to alter them). `finish_reason`/
`provider_request_id`/token-usage/`latency_ms` are normalized,
provider-neutral primitives -- a real provider's SDK-specific
stop-reason enum or usage object is mapped into these plain
`str | None`/`int | None` fields entirely inside that provider's own
adapter module; no SDK-specific type ever appears here.

**Hydration ownership:** `AnalystAgent` (Task 6E) alone turns an
`AnalystGenerationResult` into the final, persisted `AnalystOutput` --
minting `output_id` and each `AnalystNarrativeSegment.segment_id` (via
the injected `id_factory`, D2's identifier/timestamp ownership note
above), assigning `sequence_index` from each draft's tuple position,
copying `should_abstain`/`abstention_reason_codes`/`uncertainty_lower`/
`uncertainty_upper` from the source packet, and attaching
`schema_version`, `attempt_id`, `input_context_hash`, and every other
`AnalystOutput`-only field. The provider never constructs an
`AnalystOutput`, an `AnalystNarrativeSegment`, or any persisted domain
entity -- only the transient `AnalystGenerationResult`/
`AnalystNarrativeSegmentDraft` pair.

**Validation layering (three independent layers, none substitutes for
another):**

1. **Provider adapter validation** -- can the provider's raw response be
   decoded and normalized into `AnalystGenerationResult`/
   `AnalystNarrativeSegmentDraft` at all? Failure here (malformed,
   unparseable, or schema-non-conforming provider output) is the
   existing `FailureCategory.PROVIDER_RESPONSE_INVALID` (D7) --
   `AnalystProviderResponseInvalidError` -- never a partially-normalized
   or best-effort result.
2. **Domain construction validation** -- normalizing a response into
   `AnalystGenerationResult`/`AnalystNarrativeSegmentDraft`, and later
   hydrating into `AnalystOutput`, still runs every normal Pydantic/
   domain validator at each step (`NonActionableText`/
   `reject_real_data_indicators`-derived checks on `text`, `extra="forbid"`,
   enum membership, field bounds). Provider-side parsing/normalization
   never bypasses these -- a provider that successfully decodes its own
   response format can still fail domain construction validation exactly
   like any other input would.
3. **Deterministic verification** -- `GroundingVerifier` (D8) runs only
   after a valid, fully-hydrated `AnalystOutput` exists, and is wholly
   independent of both layers above. No provider ever declares its own
   output grounded, safe, or verified; that authority belongs to
   `GroundingVerifier` alone.

**Raw-response boundary (restates D11):** a provider's raw SDK response
object, raw HTTP body, or any other provider-native representation is
transient, adapter-local material only -- it is never a field on
`AnalystGenerationResult`, `AnalystNarrativeSegmentDraft`, `AnalystOutput`,
or `GenerationAttempt`, and is never persisted anywhere. When parsing
fails, the adapter raises the typed `PROVIDER_RESPONSE_INVALID` failure;
the caller persists only the approved structured `GenerationAttempt`
record (D7's lifecycle table), with `failure_detail` populated
exclusively through D6's diagnostic-message construction contract --
never the raw malformed content itself.

**Provider conformance:** `DeterministicTemplateAnalystProvider` (D3)
implements this exact same `async` contract and constructs
`AnalystGenerationResult`/`AnalystNarrativeSegmentDraft` directly --
it does not simulate or pass through any Anthropic-native shape, which
is what lets provider-independent orchestration tests (Task 6B/6E)
exercise the full pipeline without credentials or network access.
`AnthropicAnalystProvider` (D4, Task 6F) may use whatever
structured-output/tool-use mechanism Anthropic's API supports at
implementation time to produce well-formed segment drafts, but that
provider-native schema/API shape stays confined entirely inside its own
adapter module -- the rest of the application only ever sees
`AnalystGenerationRequest -> AnalystModelProvider -> AnalystGenerationResult`.
No core architecture depends on a particular Anthropic SDK response
shape.

**Identifier and timestamp ownership (resolves test-auditor finding
F-1):** `AnalystGenerationRequest`/`AnalystGenerationResult` never carry
`output_id`, `segment_id`, `attempt_id`, or `created_at` -- those are
persisted-record identifiers, not provider-call values, and assigning
them inside a provider would make `DeterministicTemplateAnalystProvider`'s
fixture tests unreproducible. This project's established `Clock`/
`id_factory` pattern (`app/clock.py`'s `Clock`/`FixedClock` Protocol; the
explicit `id_factory: Callable[[], UUID]` parameter threaded through
`app.claims.citation.build_citation`/`app.services.claims`) governs
identity assignment instead: `AnalystAgent` (Task 6E's orchestration
layer) is constructed with an injected `Clock` and `id_factory`, calls
the provider to obtain an `AnalystGenerationResult` (ids/timestamps
absent), and only then hydrates the persisted `GenerationAttempt`/
`AnalystOutput`/`AnalystNarrativeSegment` records by minting
`attempt_id`/`output_id`/`segment_id` and reading `created_at` from the
injected `Clock`. A deterministic-provider fixture test therefore
supplies a `FixedClock` and a fixed `id_factory` to `AnalystAgent`, never
to the provider, and gets a byte-for-byte reproducible persisted
`AnalystOutput`.

### D3 -- Deterministic provider is the permanent, credential-free default

`DeterministicTemplateAnalystProvider` (`provider_id = "deterministic"`)
implements `AnalystModelProvider` with no network call, no credential, and
no randomness: it restates the packet's already-existing
`AnalysisClaim`/`EvidenceCitation` records through fixed, checked-in
templates (the same fixed-template discipline `app.claims.templates`
already uses). It is the default provider (`ANALYST_PROVIDER` unset or
`"deterministic"`) and remains the only provider required for normal
development, unit testing, CI, and a fully credential-free
demonstration path. The repository must boot, test, and demonstrate
successfully with this provider and no external credential of any kind.

### D4 -- Optional Anthropic provider boundary

`AnthropicAnalystProvider` (`provider_id = "anthropic"`, **not implemented
by this ADR** -- deferred to Task 6F) is the first designed real provider.
Governing boundary:

- Selected only via `ANALYST_PROVIDER=anthropic`, explicit opt-in, never
  inferred from the presence of `ANTHROPIC_API_KEY` alone (mirroring
  `REPOSITORY_BACKEND`'s existing "never silently flip modes on a stray
  environment variable" rule, `app/config.py`).
- `ANTHROPIC_API_KEY` has no default, is optional for the repository as a
  whole, is required only when `ANALYST_PROVIDER=anthropic` and a live
  invocation is attempted, is never committed, never logged, and never
  persisted into any domain or audit record.
- `ANALYST_MODEL_ID` has no default and is required when
  `ANALYST_PROVIDER=anthropic` -- explicit configuration is preferred over
  a hard-coded, silently-moving default model identifier. Not required for
  the deterministic provider.
- The `anthropic` SDK is an optional dependency (a new, explicitly reviewed
  `pyproject.toml` extra, not a core dependency) imported only inside
  `app/analyst/providers/anthropic.py`; no other module imports it.
- Missing credential/model-id when `anthropic` is selected fails
  construction immediately with a typed, bounded error (`D8`) -- never a
  silent runtime fallback to the deterministic provider.
- Per-invocation transient failures (timeout, rate limit, malformed/
  unparseable response) are caught inside this module and returned as
  typed `AnalystProviderError` subtypes -- never a raw SDK exception past
  this boundary.

### D5 -- Environment configuration

| Variable | Default | Required when |
|---|---|---|
| `ANALYST_PROVIDER` | `deterministic` | never (validated against `{deterministic, anthropic}`) |
| `ANTHROPIC_API_KEY` | none | `ANALYST_PROVIDER=anthropic` and a live call is attempted |
| `ANALYST_MODEL_ID` | none | `ANALYST_PROVIDER=anthropic` |
| `ANALYST_PROMPT_TEMPLATE_PATH` | `backend/app/analyst/prompts/analyst_v1.txt` | never (overridable, but must resolve within the checked-in `backend/app/analyst/prompts/` directory -- arbitrary/untrusted prompt-file loading is never permitted, and the resolved file's content must still match a registered `prompt_id`/`prompt_version` entry, D-PROMPT) |

Configuration validation raises a typed, bounded error (never a generic
exception, never a silent default substitution) for: an unknown
`ANALYST_PROVIDER` value; `anthropic` selected without
`ANTHROPIC_API_KEY`; `anthropic` selected without `ANALYST_MODEL_ID`; a
missing or out-of-allowlisted-directory prompt template path; an
unsupported/unregistered prompt version. All new functions live in
`app/config.py` beside `get_repository_backend`/`get_database_url`/
`get_artifact_root`, following that module's existing fail-loud,
no-silent-default style exactly.

### D6 -- AnalystOutput: structured, provider-independent, segment-cited

```python
class AnalystNarrativeSegment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    segment_id: UUID
    sequence_index: int = Field(ge=0)
    segment_kind: AnalystSegmentKind
    # SUPPORTING_SYNTHESIS | CONTRADICTING_SYNTHESIS | UNCERTAINTY_STATEMENT
    # | ABSTENTION_STATEMENT | LIMITATION_STATEMENT
    text: AnalystNarrativeText
    # NonActionableText + reject_real_data_indicators, mirroring AnalysisClaimText
    cited_citation_ids: tuple[UUID, ...] = Field(default_factory=tuple)
    # required non-empty for SUPPORTING_SYNTHESIS / CONTRADICTING_SYNTHESIS


class AnalystOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    output_id: UUID
    schema_version: str
    human_review_packet_id: UUID
    attempt_id: UUID
    segments: tuple[AnalystNarrativeSegment, ...]
    should_abstain: bool
    abstention_reason_codes: tuple[str, ...] = Field(default_factory=tuple)
    uncertainty_lower: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    uncertainty_upper: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    # all four copied verbatim from the source HumanReviewPacket -- never
    # recomputed or re-derived by the agent or provider
    provider_id: str
    provider_adapter_version: str
    provider_model_id: str
    prompt_id: str
    prompt_version: str
    context_builder_version: str
    generator_id: str = "analyst_agent"
    generator_version: str
    input_context_hash: str
    normalized_output_hash: str
    finish_reason: str | None = None
    provider_request_id: str | None = None
    token_usage_prompt: int | None = Field(default=None, ge=0)
    token_usage_completion: int | None = Field(default=None, ge=0)
    token_usage_total: int | None = Field(default=None, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)
    diagnostic_excerpt: AnalystDiagnosticText | None = Field(default=None, max_length=500)
    is_synthetic: Literal[True] = True
    provenance: Provenance
    created_at: UtcDatetime
    disclosure: str = Field(min_length=1)
    checksum: str
```

`AnalystDiagnosticText = Annotated[NonActionableText,
AfterValidator(reject_real_data_indicators)]` -- the same composed type
`AnalysisClaimText`/`AnalystNarrativeText` already use, applied here as
**defense-in-depth only**; see the diagnostic-message construction
contract immediately below for the primary control. `output_id` and
every `AnalystNarrativeSegment.segment_id`, plus `created_at`, are
assigned only at the 6E orchestration boundary via the injected `Clock`/
`id_factory` described in D2's identifier/timestamp ownership note
(resolves F-1) -- never inside a provider.

Segment-level citation grounding (rather than one narrative blob) is what
makes the verifier's per-sentence checks mechanically possible.
`diagnostic_excerpt` is capped at 500 characters -- bounded debugging/audit
context, never the authoritative representation of what the provider
returned (D11 governs what may and may not appear here). `created_at`/
`disclosure`/`diagnostic_excerpt` sit outside the checksum envelope,
mirroring every prior Phase 5A schema's identical exclusion.

**Diagnostic-message construction contract (resolves
security-governance-reviewer finding SEC-1):** this ADR distinguishes
three categories of information about a generation attempt, only the
first two of which may ever be persisted:

1. **Structured failure category** (`FailureCategory`, D7) -- the
   primary, always-present, machine-readable diagnosis.
2. **First-party diagnostic message** (`diagnostic_excerpt` here;
   `failure_detail` in D7) -- a bounded, human-readable elaboration,
   but *constructed exclusively* by a small, checked-in diagnostics
   module (`backend/app/analyst/diagnostics.py`, or the closest
   repository-consistent equivalent) whose fixed message-template
   registry (one template per `FailureCategory`/`finish_reason` family,
   mirroring `app.claims.templates`'s construction discipline) accepts
   only numeric/enum/bounded-string substitution values (e.g. elapsed
   milliseconds, an HTTP status code, a byte count) -- never
   string-concatenated from, or truncated out of, any raw provider or
   exception text. `AnalystDiagnosticText`'s
   `NonActionableText`/`reject_real_data_indicators` typing above is
   applied as defense-in-depth on top of this construction contract, not
   as the primary control. This contract binds only `diagnostics.py`'s
   own builder function taken in isolation unless every real call site
   that can populate a `FAILED` `GenerationAttempt` -- Task 6E's
   `AnalystAgent` orchestration and Task 6F's `AnthropicAnalystProvider`
   error-mapping path in particular -- is itself restricted to calling
   that builder, never constructing `diagnostic_excerpt`/`failure_detail`
   by any other means (e.g. `str(exc)[:500]`); Tasks 6E and 6F must
   therefore both state, and test, that `diagnostics.py`'s builder is the
   *only* code path in the whole codebase permitted to populate these two
   fields, and that every persisted value for them is a member of the
   builder's registered template outputs -- not merely "a string under
   500 characters that happens to pass the validator."
3. **Raw provider/exception content** -- complete raw SDK response
   objects, complete raw HTTP response bodies, exception messages or
   stack traces taken verbatim, and hidden reasoning/unrestricted
   chain-of-thought -- **never persisted anywhere in Phase 6** (D11).
   `diagnostic_excerpt`/`failure_detail` are the two fields in this
   schema family closest to this boundary, and this construction
   contract exists specifically so they never become its loophole.

### D7 -- GenerationAttempt and the four-stage lifecycle

The ADR distinguishes four distinct concepts that must never be collapsed
into one another:

1. **Provider invocation attempt** (`GenerationAttempt`) -- one record per
   call to `AnalystModelProvider.generate_narrative`, success or failure.
2. **Structured `AnalystOutput`** -- produced only when an attempt
   succeeds and parses against the schema in D6.
3. **Deterministic `VerificationResult`** -- produced only when an
   `AnalystOutput` exists; independently assesses it.
4. **Human-facing composition eligibility** -- a presentation-layer
   decision, never a persistence decision: only an `AnalystOutput` whose
   `VerificationResult.overall_status` is `PASSED` or
   `PASSED_WITH_UNVERIFIED_PROPERTIES` is composed into the default
   human-review view; everything else is persisted in full but shown as
   `AGENT_NARRATIVE_UNAVAILABLE`.

```python
class AttemptStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class FailureCategory(str, Enum):
    CREDENTIAL_MISSING = "credential_missing"
    MODEL_ID_MISSING = "model_id_missing"
    CONTEXT_BUDGET_EXCEEDED = "context_budget_exceeded"
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_RATE_LIMITED = "provider_rate_limited"
    PROVIDER_RESPONSE_INVALID = "provider_response_invalid"
    UNKNOWN_PROVIDER_ERROR = "unknown_provider_error"
    # No VERIFICATION_FAILED member (resolves the finding recorded at
    # remediation time as "§24-1"): verification failing is never an
    # attempt-invocation failure -- see the lifecycle table below.
    # MODEL_ID_MISSING added (resolves "§24-5") so every AnalystProviderError
    # subtype (D4) has exactly one matching category, mirroring
    # CredentialMissing/Timeout/RateLimit/ResponseInvalid's existing 1:1 shape.


class GenerationAttempt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    attempt_id: UUID
    human_review_packet_id: UUID
    provider_id: str
    provider_adapter_version: str
    provider_model_id: str | None = None  # None when failure occurs pre-call
    prompt_id: str | None = None
    prompt_version: str | None = None
    context_builder_version: str
    input_context_hash: str
    status: AttemptStatus
    failure_category: FailureCategory | None = None  # required iff status == FAILED
    failure_detail: AnalystDiagnosticText | None = Field(default=None, max_length=500)
    # governed identically to D6's diagnostic_excerpt -- see that section's
    # diagnostic-message construction contract (resolves SEC-1); never a raw
    # provider/exception string
    provider_request_id: str | None = None
    token_usage_prompt: int | None = Field(default=None, ge=0)
    token_usage_completion: int | None = Field(default=None, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)
    analyst_output_id: UUID | None = None
    verification_id: UUID | None = None
    is_synthetic: Literal[True] = True
    provenance: Provenance
    created_at: UtcDatetime
    disclosure: str = Field(min_length=1)
    checksum: str

    @model_validator(mode="after")
    def _check_failure_category_required_iff_failed(self) -> Self:
        if self.status is AttemptStatus.FAILED and self.failure_category is None:
            raise ValueError("failure_category is required when status == FAILED")
        if self.status is AttemptStatus.SUCCEEDED and self.failure_category is not None:
            raise ValueError("failure_category must be None when status == SUCCEEDED")
        return self
```

Failed attempts and failed verifications are persisted in full as
structured records -- never silently deleted, never masqueraded as a
successfully verified `AnalystOutput` -- and remain queryable for audit/
debugging while being excluded from the default human-facing composition
(point 4 above).

**`GenerationAttempt.status` reflects only the provider-invocation
outcome, never the verification outcome (resolves the finding recorded
at remediation time as "§24-1").** `status=SUCCEEDED` whenever the
provider call succeeded and produced a structurally valid `AnalystOutput`
-- regardless of what `GroundingVerifier` later decides. A verification
failure is recorded exclusively in the separate `VerificationResult
.overall_status=FAILED`; it never retroactively changes an already-decided
`GenerationAttempt.status`, and no `FailureCategory` member represents it.
This keeps every write to `generation_attempts` a single, final,
never-revisited fact, consistent with its database-level append-only
trigger (D11) -- there is never a case where a `GenerationAttempt` row
needs to be updated after insert.

**Pipeline ordering and transaction boundary:** `AnalystAgent` (Task 6E)
executes five stages, strictly in this order, entirely in memory before
persisting anything: (1) mint `attempt_id` and build context (D10) --
this step needs no provider credential and always runs first, so
`context_builder_version`/`input_context_hash` are always known by the
time any later stage could fail, including a `CONTEXT_BUDGET_EXCEEDED`
abstention (D10); (2) construct/validate the configured
`AnalystModelProvider` -- this is where a `CREDENTIAL_MISSING`/
`MODEL_ID_MISSING` failure occurs, and it happens *after* step 1, per
invocation, inside `AnalystAgent`'s own orchestration -- never once at
application-startup/DI-wiring time, precisely so any resulting `FAILED`
`GenerationAttempt` can still legally populate its required
`context_builder_version`/`input_context_hash` fields ("injected
`AnalystModelProvider`" refers to which provider *class* configuration
selects, not to a singleton instance constructed and credential-checked
before any specific packet is known); (3) call the provider; (4) hydrate
`AnalystOutput`; (5) run `GroundingVerifier.verify()`. Every identifier
(`attempt_id`, `output_id`, each `segment_id`, `verification_id`) is
pre-minted via the injected `id_factory` before any database write. Every identifier (`attempt_id`, `output_id`, each
`segment_id`, `verification_id`) is pre-minted via the injected
`id_factory` (D2, F-1) before any database write, so every row's final,
complete shape is known before insertion begins. All rows for one
generation are then written in a single database transaction, in an
order that satisfies every declared foreign key (D11): `generation_attempts`
first (its own foreign key is only to `human_review_packets`, already
persisted; its `analyst_output_id`/`verification_id` fields are
deliberately **not** declared as foreign keys, precisely so this row can
carry those pre-minted values before the rows they name exist yet, both
becoming valid by the end of the same transaction) -- then `analyst_outputs`
-- then `analyst_narrative_segments` -- then `verification_results` --
then `verification_checks`. A pre-verification failure (any
`FailureCategory` member) short-circuits after step one: only the
`generation_attempts` row is ever written, with `analyst_output_id`/
`verification_id` left `None`, in its own single-row transaction.

**Lifecycle table (every permitted path):**

| Input/event | `GenerationAttempt.status` | `AnalystOutput` persisted? | `VerificationResult` persisted? | Human-facing eligible? | Audit event(s) | Fallback/result | Transaction behavior |
|---|---|---|---|---|---|---|---|
| Provider success, verifier `PASSED` | `SUCCEEDED` | Yes | Yes (`PASSED`) | Yes -- composed | attempt + verification | Narrative shown | 1 transaction, 5 tables, attempt row first |
| Provider success, verifier `PASSED_WITH_UNVERIFIED_PROPERTIES` | `SUCCEEDED` | Yes | Yes (`PASSED_WITH_UNVERIFIED_PROPERTIES`) | Yes -- composed with limitation disclosure | attempt + verification | Narrative shown with caveat | same |
| Provider success, verifier `FAILED` | `SUCCEEDED` | Yes | Yes (`FAILED`) | No | attempt + verification | `AGENT_NARRATIVE_UNAVAILABLE` | same |
| `CREDENTIAL_MISSING` | `FAILED` | No | No | No | attempt only | `AGENT_NARRATIVE_UNAVAILABLE` | 1 transaction, `generation_attempts` only |
| `MODEL_ID_MISSING` | `FAILED` | No | No | No | attempt only | `AGENT_NARRATIVE_UNAVAILABLE` | same |
| `CONTEXT_BUDGET_EXCEEDED` | `FAILED` | No | No | No | attempt only | `AGENT_NARRATIVE_UNAVAILABLE` | same (no provider call made, D10) |
| `PROVIDER_TIMEOUT` | `FAILED` | No | No | No | attempt only | `AGENT_NARRATIVE_UNAVAILABLE` | same |
| `PROVIDER_RATE_LIMITED` | `FAILED` | No | No | No | attempt only | `AGENT_NARRATIVE_UNAVAILABLE` | same |
| `PROVIDER_RESPONSE_INVALID` | `FAILED` | No | No | No | attempt only | `AGENT_NARRATIVE_UNAVAILABLE` | same |
| `UNKNOWN_PROVIDER_ERROR` | `FAILED` | No | No | No | attempt only | `AGENT_NARRATIVE_UNAVAILABLE` | same |

This table is the complete, closed set of permitted paths -- no other
`GenerationAttempt`/`AnalystOutput`/`VerificationResult` combination is
authorized, and Task 6E's implementation must not invent one.

### D8 -- Deterministic verifier: nineteen machine-checkable invariants, explicit limitation representation

`GroundingVerifier.verify(output, packet_bundle) -> VerificationResult`
(`app/analyst/verifier.py`) is a pure function: no I/O, no model call, no
open-ended semantic reasoning that would itself require a generative
model.

| `check_id` | What it mechanically proves | `is_deterministically_checkable` |
|---|---|---|
| `SCHEMA_VERSION_SUPPORTED` | `output.schema_version` is a member of the registered, currently-supported `AnalystOutput` schema-version set (renamed/redefined from the prior draft's `SCHEMA_VALID` -- see below) | `True` |
| `CITATION_EXISTENCE` | every `cited_citation_ids` entry exists in the packet's citation set | `True` |
| `CITATION_MEMBERSHIP` | every cited citation belongs to the same `evidence_bundle_id` as the packet | `True` |
| `EVIDENCE_BUNDLE_OWNERSHIP` | referenced `evidence_bundle_id`/`explanation_id` match the packet's own | `True` |
| `SNAPSHOT_SCENARIO_CONSISTENCY` | claim/citation `dataset_snapshot_id`/`scenario_id` agree with the packet's | `True` |
| `CLAIM_CITATION_LINKAGE` | any referenced claim has >=1 citation via `ClaimEvidenceLink` | `True` |
| `UNSUPPORTED_CLAIM_DETECTION` | flags any `SUPPORTING_SYNTHESIS`/`CONTRADICTING_SYNTHESIS` segment with zero citations (mechanically determinable subset only -- see limitation below) | `False` |
| `REQUIRED_CITATION_PRESENCE` | at least one segment cites the packet's highest-support claim | `True` |
| `UNCERTAINTY_PRESERVATION` | `output.uncertainty_lower/upper` exactly equal the packet's | `True` |
| `ABSTENTION_PRESERVATION` | `output.should_abstain`/`abstention_reason_codes` exactly equal the packet's | `True` |
| `PROHIBITED_FIELD_CHECK` | no `EVALUATION_ONLY_FIELD_NAMES` entry appears as a text-level substring match anywhere in the serialized output (a leak-in-text search, not a literal-field-name check -- `extra="forbid"` already makes a literal-field-name violation impossible to construct) | `True` |
| `PROHIBITED_LANGUAGE_CHECK` | every segment passes `content_safety.reject_operational_language` (reused, not reinvented) | `True` |
| `ENTITY_VOCABULARY_CONSISTENCY` | every candidate entity-like lexical sequence detected by the deterministic extraction rule below is present in the trusted vocabulary deterministically derived from the packet's own cited claims/citations -- see the dedicated subsection below for its exact mechanism and, critically, what it does and does not prove | `True` (the check's own pass/fail logic is fully deterministic; the underlying extraction heuristic's imprecision is a documented limitation of what it can detect, not of whether it is deterministic) |
| `OUTPUT_BOUNDS` | segment count / text length within the configured `AnalystContextBudget` | `True` |
| `PROVENANCE_PRESENCE` | `provenance`/`is_synthetic`/`created_at` populated | `True` |
| `MODEL_PROVIDER_VERSION_LINKAGE` | `provider_id`/`provider_model_id` populated and allowlisted | `True` |
| `PROMPT_VERSION_LINKAGE` | `prompt_id`/`prompt_version` resolve to a registered template | `True` |
| `SYNTHETIC_DISCLOSURE_PRESENCE` | `disclosure` populated and non-empty | `True` |
| `HUMAN_AUTHORITY_DISCLOSURE_PRESENCE` | disclosure text includes the fixed human-authority clause | `True` |

**`SCHEMA_VERSION_SUPPORTED` (resolves test-auditor finding F-2):**
structural Pydantic/schema validation (`frozen=True`, `extra="forbid"`,
every `model_validator`) occurs before `GroundingVerifier` ever receives
an `AnalystOutput` instance -- by construction, any object reaching
`verify()` already satisfies it. A provider response that fails to parse
is represented upstream, before an `AnalystOutput` exists at all, as
`FailureCategory.PROVIDER_RESPONSE_INVALID` (D7); `GroundingVerifier`
does not, and cannot, redundantly re-prove structural validity. This
check is instead a narrower, genuinely independent defense-in-depth
check: `output.schema_version` (a plain `str` field Pydantic does not
itself constrain to a specific value) must be a member of a small,
explicit, checked-in registry of currently-supported `AnalystOutput`
schema versions, mirroring `resolve_feature_set`/
`UnknownFeatureSetVersionError`'s existing pattern. A fixture carrying a
structurally valid `AnalystOutput` with an unregistered `schema_version`
value is a genuine, constructible negative test case -- proving this
check's negative test is real, not tautological (the defect the prior
`SCHEMA_VALID` name/definition had).

**`ENTITY_VOCABULARY_CONSISTENCY` (resolves security-governance-reviewer
finding SEC-2 -- this project's runtime-safeguard response to ADR-0006's
forward-looking requirement: "This changes if a future phase introduces
LLM-based narrative generation -- that would require new runtime
safeguards"):**

*What this check means, exactly, and nothing more:* candidate
entity-like lexical sequences detected by a deterministic, documented
extraction rule must be present in an allow-listed vocabulary
deterministically derived from the packet's own trusted content.

*Trusted vocabulary source (explicit, not "concatenate all packet
text"):*

```python
def build_trusted_entity_vocabulary(
    claims: tuple[AnalysisClaim, ...],
    citations: tuple[EvidenceCitation, ...],
) -> str:
    """Deterministically concatenates exactly two trusted text sources
    belonging to the packet under verification -- every AnalysisClaim
    .claim_text and every EvidenceCitation.quoted_excerpt -- ordered by
    claim_id/citation_id ascending for reproducibility, into one
    normalized text blob used only for this check's substring matching.
    Never reads RetrievalGroundTruthLabel, raw evidence-chunk full text
    beyond what is actually cited (quoted_excerpt only), or any Phase 6
    (AnalystOutput/GenerationAttempt) field."""
```

*Normalization:* Unicode NFC normalization; internal whitespace
collapsed to a single space; leading/trailing punctuation (quotes,
commas, periods, parentheses) stripped from each token; internal
apostrophes and hyphens within a token are preserved. Matching is
case-insensitive (both the candidate and the vocabulary blob are
lowercased for comparison) -- casing differences alone never cause a
false failure.

*Extraction rule (candidate detection, applied to
`AnalystNarrativeSegment.text` only -- never to `provider_id`/
`provider_model_id`/`prompt_id` or any other structured metadata field;
those are never mentioned in narrative text by design, so no
special-case allowlisting of provider/model names exists -- one
appearing in narrative text is treated like any other candidate and can
fail the check, since allowlisting them would itself be exactly the kind
of loophole this check exists to prevent):* a candidate is a maximal run
of one or more consecutive tokens, each matching `^[A-Z][a-zA-Z']*$`
after punctuation-stripping, joined by single spaces, OR a hyphenated
compound where each hyphen-segment independently matches that pattern
(treated as one single-token candidate, e.g. `Kestrel-Vantage`).
Multi-word runs (e.g. `Kestrel Strait Command`) are extracted as one
candidate and matched as a whole contiguous phrase -- never split into
independently-matched words, which would let two independently-cited
words falsely validate a novel combination. A single capitalized token
in sentence-initial position (segment start, or immediately after
`.`/`!`/`?`) is excluded from candidacy *unless* it is followed by
another capitalized token (making it part of a multi-word run) -- a
documented, deliberately conservative heuristic tradeoff that avoids
flagging ordinary sentence-initial capitalization as a false positive,
at the disclosed cost of a false-negative gap for a wholly novel
*single-word* entity appearing only in sentence-initial position (see
limitation below). Duplicate candidates (case-insensitive, normalized)
within one output are deduplicated before matching; the check's `detail`
lists each unique unmatched candidate once, regardless of occurrence
count.

*Matching rule:* a candidate matches if its normalized form appears as a
contiguous substring of the normalized, concatenated trusted-vocabulary
blob built by `build_trusted_entity_vocabulary` above.

*Pass condition:* every extracted candidate matches. *Fail condition:*
at least one extracted candidate does not match.

*Fail-closed behavior:* a `FAILED` result on this check is
deterministically-checkable (`is_deterministically_checkable=True`) and
therefore always drives `overall_status=FAILED` (never
`PASSED_WITH_UNVERIFIED_PROPERTIES`), routing the narrative to
`AGENT_NARRATIVE_UNAVAILABLE` per D7 point 4 -- never silently passed
through.

*Explicit limitation (required framing):* passing
`ENTITY_VOCABULARY_CONSISTENCY` proves only that candidate lexical
references detected by this deterministic heuristic are consistent with
the trusted vocabulary. **It does not prove:** exhaustive named-entity
detection (the extraction rule is a capitalization heuristic, not a
named-entity recognizer); semantic identity (a matched string is not
proven to mean the same real-world-vs-fictional thing in every context);
non-reality of every string (a string absent from this project's
real-data-indicator patterns is not thereby proven fictional); absence
of undetected lowercase or rephrased entities (a novel entity introduced
in lowercase, or as a paraphrase producing no capitalized token run, is
not detected); or full semantic safety of generated prose (this check is
one layer of defense among several -- `PROHIBITED_LANGUAGE_CHECK`,
`UNSUPPORTED_CLAIM_DETECTION` -- not a complete safety proof on its own).
This limitation is carried in the check's own
`VerificationCheckResult.detail` text on every invocation, pass or fail,
not only on failure; the mandatory human-facing disclosure/verification
metadata must never imply a stronger guarantee than this paragraph
states.

This check introduces **no LLM, no external NER service, and no new
runtime dependency** -- pure Python (`re`, `unicodedata`), matching this
project's existing dependency-free, inspectable-over-powerful precedent
(BM25's own identical constraint, ADR-0013).

```python
class VerificationCheckResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    check_id: VerificationCheckId
    passed: bool
    is_deterministically_checkable: bool
    detail: str


class VerificationStatus(str, Enum):
    PASSED = "passed"
    PASSED_WITH_UNVERIFIED_PROPERTIES = "passed_with_unverified_properties"
    FAILED = "failed"


class VerificationResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    verification_id: UUID
    analyst_output_id: UUID
    verifier_id: str = "grounding_verifier"
    verifier_version: str
    checks: tuple[VerificationCheckResult, ...]
    overall_status: VerificationStatus
    is_synthetic: Literal[True] = True
    provenance: Provenance
    created_at: UtcDatetime
    disclosure: str = Field(min_length=1)
    checksum: str
```

`overall_status` is `FAILED` if any deterministically-checkable check
fails. It is `PASSED_WITH_UNVERIFIED_PROPERTIES` -- the expected steady
state, never treated as a plain `PASSED` -- whenever every deterministic
check passes but at least one check (`UNSUPPORTED_CLAIM_DETECTION` in
particular) is marked `is_deterministically_checkable=False`: the verifier
can prove a segment cites *no* citation or cites one from the wrong
bundle, but it cannot prove a cited sentence's paraphrase is faithful to
the excerpt's meaning. That limitation is represented explicitly on the
schema itself, never silently treated as proven.

### D9 -- Prompt/version ownership

`app/analyst/prompts.py` defines `AnalystPromptTemplate(prompt_id,
prompt_version, template_text, required_placeholders)`, resolved via
`resolve_prompt_template(prompt_id, prompt_version)` /
`UnsupportedPromptVersionError`, mirroring `resolve_feature_set`/
`UnknownFeatureSetVersionError`. Templates are checked-in, hand-authored,
never generated, and live under the allowlisted `backend/app/analyst/
prompts/` directory (D5). The registry additionally verifies the loaded
file's content against a registered checksum per `prompt_id`/
`prompt_version` -- the same belt-and-suspenders pattern
`TrustedArtifactLoader` already applies (path confinement plus content
verification), so an on-disk edit to a "version-controlled" template
cannot silently masquerade as an already-reviewed version. Every
`AnalystOutput`/`GenerationAttempt` records exactly which `prompt_id`/
`prompt_version` produced it.

### D10 -- Context-builder and budget policy

Philosophy: favor completeness over minimum token cost, but enforce hard,
deterministic ceilings -- never adaptive, never LLM-controlled.

```python
class AnalystContextBudget(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    budget_version: str
    max_claims: int = Field(default=12, ge=1, le=50)
    max_segments: int = Field(default=24, ge=1, le=100)
    max_output_tokens: int = Field(default=2048, ge=256, le=8192)
```

Initial Phase 6 defaults -- `max_claims=12`, `max_segments=24`,
`max_output_tokens=2048` -- are maximum ceilings, not target usage, and
are configuration constants with the bounded override ranges shown above,
not unrestricted arbitrary integers. The context builder assembles
`AnalystGenerationRequest` deterministically, in this fixed priority
order:

1. core assessment/inference context (risk score/tier or probability,
   `explanation_kind`)
2. abstention and uncertainty fields
3. `HumanReviewPacket` identity/provenance
4. bounded claims (selected by `support_level` descending, then citation
   count descending, then `claim_id` ascending as a deterministic
   tie-break -- never database row order, never the LLM's choice, never
   random)
5. their linked citations
6. required warnings/limitations (including a fixed-template note stating
   how many claims were omitted, if any were)
7. the human-authority disclosure

Nothing is dropped silently: if truncation to `max_claims` occurs, the
omission is itself a disclosed `LIMITATION_STATEMENT`-equivalent context
entry. If the *minimum* required context (points 1-3 and 7, which are
small and fixed) cannot fit even before any claim is added, the context
builder does not ask the LLM what to drop, does not truncate arbitrarily,
and does not proceed: it returns a typed `ContextBudgetExceededError`,
the caller records a `FAILED`/`CONTEXT_BUDGET_EXCEEDED` `GenerationAttempt`
(D7), and no provider call is made. **`input_context_hash` in this
specific failure path is computed over exactly the minimum required
context (points 1-3 and 7)** -- the same fixed, small set the builder
always assembles and measures *before* attempting to add any claim,
regardless of whether the budget check ultimately passes or fails, so
the hash is always deterministically computable even when the check
fails immediately (resolves a gap test-auditor identified while closing
finding "§24-1": neither this paragraph nor D7's pipeline-ordering text
previously stated what a `CONTEXT_BUDGET_EXCEEDED` attempt's
`input_context_hash` covers). Adaptive, LLM-controlled context budgeting
is explicitly out of scope for Phase 6.

### D11 -- Persistence boundary

A new sibling bundle, `AnalystRepositoryBundle`/`AnalystPostgresUnitOfWork`
(`app/repositories/analyst_bundle.py`,
`app/adapters/{memory_analyst,postgres/analyst_*}.py`) -- never merged
into `RetrievalRepositoryBundle` or any other existing bundle, for the
same reason every prior sibling-bundle decision gave: Phase 6 writes are
triggered out-of-band (CLI/service), not per-HTTP-request, so a sibling
bundle keeps every existing bundle's blast radius at zero. Tables:
`generation_attempts`, `analyst_outputs`, `analyst_narrative_segments`,
`verification_results`, `verification_checks`. No Phase 6 component ever
writes to a Phase 2/3A/4A/4B/5A table; `HumanReviewPacket`/
`AnalysisClaim`/`EvidenceCitation`/`ClaimEvidenceLink` are read-only
inputs. `generation_attempts.human_review_packet_id` carries a real
foreign key to `human_review_packets.packet_id` (resolves
architecture-reviewer finding AR-1) -- a genuine single-parent-aggregate
relationship, consistent with this codebase's actual convention of
enforcing such relationships with real foreign keys (e.g.
`human_review_packets.explanation_id`/`.evidence_bundle_id`,
`explanation_runs.assessment_id`, and the Training<->Evaluation
cross-bundle foreign keys), all sharing one unnamespaced Postgres schema.
This is the only foreign key any Phase 6 table holds into a Phase 5A
table; it constrains only the new table and requires no change to
`human_review_packets` itself. `generation_attempts.analyst_output_id`/
`.verification_id` are deliberately **not** declared as foreign keys --
this is what makes D7's single-transaction, attempt-row-first insert
order legal (see D7's "Pipeline ordering and transaction boundary"). (The
prior draft's justification for
omitting this foreign key -- "matching how `ExplanationPacket`/
`AnalysisClaim` reference ids across bundles without a cross-bundle FK"
-- was factually incorrect: those types are properties of the same
`RetrievalRepositoryBundle`, not separate bundles, and are not an
instance of the pattern that sentence claimed.)

**`generation_attempts`/`verification_results` are database-level
append-only** (resolves test-auditor finding F-3): a `BEFORE UPDATE OR
DELETE FOR EACH ROW` trigger and a `BEFORE TRUNCATE FOR EACH STATEMENT`
trigger, both calling one PL/pgSQL function that unconditionally raises
-- rejecting the mutation regardless of which role issues it -- installed
by the Phase 6 Alembic migration on at least these two tables, mirroring
`f67b4e782d5f_audit_immutability.py`/`d692b4727a28_model_lifecycle_immutability.py`'s
identical mechanism exactly. This is a real database-level guarantee, not
merely the absence of an update/delete repository method (an
application-layer convention this codebase does not treat as sufficient
on its own for any comparable append-only, per-parent-repeated
event/attempt log -- `audit_events` and `model_lifecycle_events` are the
two existing precedents). `analyst_outputs`/`analyst_narrative_segments`/
`verification_checks` are not required to carry this trigger by this
ADR; a future task may extend it to them if warranted.

**What may be persisted** (per `AnalystOutput`/`GenerationAttempt`, D6/D7):
provider identifier, provider adapter version, model identifier, prompt
identifier/version, context-builder version, structured output segments,
citations/references through the approved schema, uncertainty/abstention
fields, provider request identifier where safely available, finish/stop
reason, input/output/total token counts where available, latency metadata,
a deterministic input-context hash, a normalized-output hash, provenance,
creation timestamp, the synthetic-only disclosure, and
`diagnostic_excerpt`/`failure_detail` (resolves SEC-1) -- both restricted
to D6's diagnostic-message construction contract (fixed template
registry, bounded allow-listed substitution, never raw provider/exception
content), capped at 500 characters, and typed through the existing
non-actionable/real-data-indicator validation pipeline as defense-in-depth.
Neither field is exposed by any Task 6E `GET` route's response DTO by
default.

**What must never be persisted:** API keys, authorization headers,
complete raw HTTP bodies, complete raw SDK response objects,
provider-internal debug structures, exception messages or stack traces
taken verbatim, hidden reasoning or unrestricted chain-of-thought, an
arbitrary adapter-supplied diagnostic string of any kind (i.e. anything
bypassing D6's construction contract), or arbitrary raw prompt context
duplicated from existing persisted Phase 5A aggregates (the context is
reconstructible from `input_context_hash` plus the already-persisted
Phase 5A records it was built from -- it is not re-persisted a second
time). `diagnostic_excerpt`/`failure_detail` are the only two fields in
the entire Phase 6 schema family positioned near this boundary, and D6's
construction contract exists specifically to keep them from becoming its
loophole.

### D12 -- Audit boundary

New named wrappers on the existing append-only `audit/service.py`
(`record_analyst_generation_attempt_event`, `record_verification_event`),
following the project's existing named-wrapper convention. Audit entries
carry identifiers and metadata (provider, model/adapter version, prompt
id/version, `overall_status`, `failure_category` where applicable, token
usage, latency) -- never the narrative text itself, which lives once in
`analyst_outputs` and is referenced by id. Every attempt, successful or
failed, and every verification, passed or failed, is audited with no
exception.

### D13 -- Human-in-the-loop boundary

Neither `AnalystAgent` nor `GroundingVerifier` may approve an assessment,
execute an operational action, select a target, recommend weapons
employment, initiate surveillance, initiate a response, override
abstention, hide uncertainty, or convert model output into autonomous
action. `AnalystOutput`/`VerificationResult` are additive, read-only
fields composed alongside the existing, unmodified Phase 2 review workflow
and Phase 5A `HumanReviewPacket` -- the human reviewer's
approve/modify/reject/escalate authority is completely untouched. Output
is decision support for a human, never a decision.

### D-LLM-BOUNDARY -- what stays deterministic, what becomes model-assisted

Scoring (rule-based and trained logistic regression), feature extraction,
labeling, calibration/threshold/abstention, BM25 retrieval, claim/citation
construction, and every evaluation metric remain fully deterministic and
unchanged by Phase 6 -- none of these is replaced by an LLM. The only
model-assisted operation this phase introduces is narrative synthesis: a
presentation/synthesis layer over already-computed, already-grounded
deterministic output, never a new decision-making step, never a new score,
and never a new claim not already backed by an existing citation.

### API and CLI boundary

Narrative generation is CLI-only, mirroring Phase 5A's decision W.5: no
HTTP endpoint accepts a document, triggers narrative generation, or
mutates `AnalystRepositoryBundle` state. The API adds only bounded,
`GET`-only routes over already-generated `AnalystOutput`/
`VerificationResult`/`GenerationAttempt` records.

### Evaluation-truth isolation

Neither `AnalystAgent` nor `AnalystModelProvider` nor `GroundingVerifier`
ever reads `RetrievalGroundTruthLabel` -- the context builder's input is
exhaustively enumerated in D10 and that schema is not among them. The
`app/analyst_evaluation/` benchmark package built in Task 6G is, as with
every prior evaluation surface, the only component structurally permitted
to read retrieval-evaluation or analyst-evaluation ground truth, and it is
never supplied to the agent as ordinary context.

### Explicitly out of scope for all of Phase 6

A second LLM-based critic/verifier (D1); cloud-hosted, local, or
enclave-compatible providers beyond the interface itself; any bounded POST
endpoint that triggers narrative generation over HTTP; an operator
dashboard; authentication/authorization; deployment packaging; a general
agent-orchestration framework; tool-using agent capability (retrieval, DB,
or filesystem access from inside `AnalystAgent`); adaptive/LLM-controlled
context budgeting; committed recordings of real Anthropic API responses
(see the companion plan's test strategy) -- each requiring its own future
ADR if ever pursued.

## Consequences

- `docs/roadmap.md` gains a Phase 6 row once this ADR and its plan clear
  review and are accepted; not updated by this ADR alone.
- This project's first optional external network dependency and first
  optional external credential are introduced; `docs/safety-and-scope.md`
  should be reaffirmed to state explicitly that LLM-generated narrative
  output is decision support, not fact, exactly like every other
  model-generated output already covered there.
- `app/analyst/` sits beside `app/explanation/`, `app/claims/`, and
  `app/retrieval/` as a new sibling package family, never imported by
  `app.evaluation`/`app.training`/`app.retrieval`, extending the acyclic
  dependency direction ADR-0009/0011/0012/0013 already established.
  `app/analyst_evaluation/` sits beside `app/retrieval_evaluation/` under
  the same zero-`app.services`/zero-`app.repositories`-import purity rule.
- Any future task that introduces a second LLM verifier, a real provider
  beyond Anthropic, tool-using agent capability, or an HTTP endpoint that
  mutates `AnalystRepositoryBundle` state requires its own ADR and is not
  authorized by this one.
- Every `AnalystOutput`/`VerificationResult`/evaluation report carries a
  mandatory synthetic-only, decision-support-not-fact disclosure, mirroring
  every prior phase's identical requirement.
- This ADR authorizes drafting the companion Phase 6 plan and subjecting
  both to review. It does not itself authorize any
  task; each of Tasks 6A-6G requires its own
  approved plan before it starts, exactly as
  ADR-0013 required for Phase 5A's tasks.
