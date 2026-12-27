"""Phase 7 Task 7D -- deterministic-provider benchmark runner (ADR-0015 D1/
D4/D5).

``run_benchmark`` is the orchestration seam this module owns: it accepts an
**already-constructed** analyst-agent-shaped object (see ``_AnalystAgentLike``
below) and an ordered sequence of ``AnalystEvaluationCaseSeed`` values, runs
one ``generate()`` call per case, serially (never ``asyncio.gather``/
``TaskGroup``), and assembles a versioned, hashable
``AnalystBenchmarkManifest``. It never constructs a repository, a provider,
or an ``AnalystAgent`` itself -- that composition happens exclusively in
``backend/scripts/run_analyst_benchmark.py`` (ADR-0015's Task 7D CLI), which
this module has no import-time dependency on.

**Zero ``app.analyst`` import, by construction, not by exception.** ADR-0015
D1's import table lists this module's allowed imports as exactly
``app.analyst_evaluation.{cases,metrics}``, ``app.schemas.analyst``, and
stdlib -- ``app.analyst.agent`` is deliberately absent. The only way to
"accept an already-constructed ``AnalystAgent``" while never importing
``app.analyst.agent`` is structural typing: ``_GenerationResultLike``/
``_AnalystAgentLike`` are local ``Protocol`` definitions describing exactly
the shape this module needs (three ``app.schemas.analyst`` fields; one
async method taking a ``UUID`` and returning something shaped like the
first Protocol). A real ``app.analyst.agent.AnalystAgent`` instance
satisfies ``_AnalystAgentLike`` structurally at runtime and under mypy's
structural-Protocol checking, with no nominal import required on this
side. See ``test_benchmark_module_imports_no_app_analyst_submodule`` for the
regression guard.

Every provenance value (``provider_*``/``prompt_*``/``context_builder_version``/
``verifier_version``/``seed``/``disclosure``) is supplied by the caller, never
derived from whichever case happened to succeed -- so the manifest's
provenance fields stay populated even in a hypothetical all-cases-failed run.

``compute_result_hash`` reimplements the same canonical-JSON
(``json.dumps(sort_keys=True, separators=(",", ":"))``) + SHA-256 idiom
``app.analyst.agent``/``app.analyst.context_builder``/``app.analyst.verifier``
already use elsewhere in this codebase, using only ``json``/``hashlib`` from
stdlib -- this module cannot import any of those modules' private helpers
(it imports no ``app.analyst`` submodule at all), so the idiom is
reimplemented locally rather than shared. Excluded from the hash: ``run_id``,
``generated_at``, ``source_revision``, every minted id, every ``latency_ms``,
every token-usage field, and ``metrics`` (not hashed at any granularity --
the seven rate metrics are pure functions of already-hashed per-case fields,
so hash-equality already implies their equality as a provable corollary; the
six latency/token metrics are excluded because their source fields are
themselves excluded from the per-case hash payload).
"""

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.analyst_evaluation.cases import AnalystEvaluationCaseSeed
from app.analyst_evaluation.metrics import (
    AnalystEvaluationCaseObservation,
    abstention_preservation_rate,
    generation_latency_ms_mean,
    generation_latency_ms_median,
    generation_latency_ms_p95,
    groundedness_rate,
    token_usage_total_mean,
    token_usage_total_median,
    token_usage_total_p95,
    uncertainty_preservation_rate,
    unsupported_segment_rate,
    verifier_fail_rate,
    verifier_limitation_rate,
    verifier_pass_rate,
)
from app.evaluation.metrics import MetricValue
from app.schemas.analyst import (
    AnalystOutput,
    AttemptStatus,
    FailureCategory,
    GenerationAttempt,
    VerificationResult,
    VerificationStatus,
)

BENCHMARK_SCHEMA_VERSION = "1"


# --- structural seam (J.26): no app.analyst import anywhere in this file --


class _GenerationResultLike(Protocol):
    """The exact shape ``run_benchmark`` needs from one
    ``AnalystAgent.generate()`` call's return value -- satisfied
    structurally by the real ``app.analyst.agent.AnalystAgentResult``
    without this module ever importing ``app.analyst.agent``.

    Declared via read-only ``@property`` members, not plain mutable
    attribute annotations: ``AnalystAgentResult`` is a frozen ``dataclass``,
    whose fields are structurally read-only, so a plain ``attr: Type``
    Protocol member (which mypy treats as requiring a *settable* attribute)
    would reject it even though the shapes genuinely match."""

    @property
    def attempt(self) -> GenerationAttempt: ...

    @property
    def output(self) -> AnalystOutput | None: ...

    @property
    def verification(self) -> VerificationResult | None: ...


class _AnalystAgentLike(Protocol):
    """The exact shape ``run_benchmark`` needs from an already-constructed
    analyst agent -- satisfied structurally by a real
    ``app.analyst.agent.AnalystAgent`` instance, which the CLI composition
    root (``backend/scripts/run_analyst_benchmark.py``) constructs and
    passes in."""

    async def generate(self, human_review_packet_id: UUID) -> _GenerationResultLike: ...


def _to_observation(result: _GenerationResultLike) -> AnalystEvaluationCaseObservation:
    """Plain attribute-copy bridge from one ``generate()`` result into this
    package's own observation type -- see
    ``test_analyst_agent_result_and_observation_stay_field_compatible`` for
    the drift guard proving the two shapes stay field-compatible."""
    return AnalystEvaluationCaseObservation(
        attempt=result.attempt, output=result.output, verification=result.verification
    )


# --- manifest schema (ADR-0015 D5) ----------------------------------------


class AnalystBenchmarkCaseSummary(BaseModel):
    """One case's display summary within an ``AnalystBenchmarkManifest``
    (ADR-0015 D5). ``segment_count``/``cited_segment_count`` are display
    conveniences, not hashed (D4's hash payload independently reduces
    ``output.segments``/``verification.checks`` to their own fields, never
    through this summary type). ``latency_ms``/``token_usage_total`` are
    likewise excluded from the hash (D4)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: UUID
    attempt_status: AttemptStatus
    failure_category: FailureCategory | None
    verification_status: VerificationStatus | None
    segment_count: int
    cited_segment_count: int
    latency_ms: int | None
    token_usage_total: int | None


class AnalystBenchmarkManifest(BaseModel):
    """The complete, versioned output of one benchmark run (ADR-0015 D5).
    Never contains a raw provider response, chain-of-thought, an
    unrestricted prompt payload, a credential, or evaluation-truth data --
    only the bounded per-segment/per-check fields the schema already
    defines, reduced further per ``AnalystBenchmarkCaseSummary``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str
    run_id: UUID
    case_set_id: str
    case_set_version: str
    seed: int
    source_revision: str | None
    provider_id: str
    provider_adapter_version: str
    provider_model_id: str
    prompt_id: str
    prompt_version: str
    context_builder_version: str
    verifier_version: str
    generated_at: datetime
    result_hash: str
    metrics: dict[str, MetricValue]
    cases: tuple[AnalystBenchmarkCaseSummary, ...]
    is_synthetic: Literal[True] = True
    disclosure: str


# --- deterministic result hash (ADR-0015 D4) ------------------------------


def _case_hash_payload(
    case_id: UUID, observation: AnalystEvaluationCaseObservation
) -> dict[str, object]:
    """Builds one case's hash-material dict (D4's exact per-case payload).
    Excludes every minted id, every timestamp, every ``latency_ms``/
    token-usage field -- none of those can ever affect ``result_hash``."""
    payload: dict[str, object] = {
        "case_id": str(case_id),
        "attempt_status": observation.attempt.status.value,
        "failure_category": (
            observation.attempt.failure_category.value
            if observation.attempt.failure_category is not None
            else None
        ),
    }

    output = observation.output
    if output is not None:
        payload["should_abstain"] = output.should_abstain
        payload["abstention_reason_codes"] = list(output.abstention_reason_codes)
        payload["uncertainty_lower"] = output.uncertainty_lower
        payload["uncertainty_upper"] = output.uncertainty_upper
        payload["segments"] = [
            {
                "segment_kind": segment.segment_kind.value,
                "text": segment.text,
                "cited_citation_ids": sorted(str(cid) for cid in segment.cited_citation_ids),
            }
            for segment in sorted(output.segments, key=lambda segment: segment.sequence_index)
        ]

    verification = observation.verification
    if verification is not None:
        payload["overall_status"] = verification.overall_status.value
        payload["checks"] = [
            {
                "check_id": check.check_id.value,
                "passed": check.passed,
                "is_deterministically_checkable": check.is_deterministically_checkable,
            }
            for check in sorted(verification.checks, key=lambda check: check.check_id.value)
        ]

    return payload


def compute_result_hash(
    *,
    schema_version: str,
    case_set_id: str,
    case_set_version: str,
    seed: int,
    provider_id: str,
    provider_adapter_version: str,
    provider_model_id: str,
    prompt_id: str,
    prompt_version: str,
    context_builder_version: str,
    verifier_version: str,
    observations_by_case_id: Mapping[UUID, AnalystEvaluationCaseObservation],
) -> str:
    """SHA-256 hex digest over a canonical (sorted-key, compact-separator)
    JSON serialization of the eleven top-level provenance scalars plus a
    per-case hash payload, sorted by ``case_id`` ascending (ADR-0015 D4).
    Never takes ``metrics`` as a parameter -- ``metrics`` is not separately
    hashed at any granularity (see module docstring)."""
    payload = {
        "schema_version": schema_version,
        "case_set_id": case_set_id,
        "case_set_version": case_set_version,
        "seed": seed,
        "provider_id": provider_id,
        "provider_adapter_version": provider_adapter_version,
        "provider_model_id": provider_model_id,
        "prompt_id": prompt_id,
        "prompt_version": prompt_version,
        "context_builder_version": context_builder_version,
        "verifier_version": verifier_version,
        "cases": [
            _case_hash_payload(case_id, observations_by_case_id[case_id])
            for case_id in sorted(observations_by_case_id, key=str)
        ],
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


# --- metric execution (13 keys, fixed set, ADR-0015 D6) -------------------

_METRIC_FUNCTIONS: tuple[
    tuple[str, Callable[[Sequence[AnalystEvaluationCaseObservation]], MetricValue]], ...
] = (
    ("groundedness_rate", groundedness_rate),
    ("unsupported_segment_rate", unsupported_segment_rate),
    ("verifier_pass_rate", verifier_pass_rate),
    ("verifier_fail_rate", verifier_fail_rate),
    ("verifier_limitation_rate", verifier_limitation_rate),
    ("abstention_preservation_rate", abstention_preservation_rate),
    ("uncertainty_preservation_rate", uncertainty_preservation_rate),
    ("generation_latency_ms_mean", generation_latency_ms_mean),
    ("generation_latency_ms_median", generation_latency_ms_median),
    ("generation_latency_ms_p95", generation_latency_ms_p95),
    ("token_usage_total_mean", token_usage_total_mean),
    ("token_usage_total_median", token_usage_total_median),
    ("token_usage_total_p95", token_usage_total_p95),
)


# --- display-only summary formulas (not metric computation, J.11) --------


def _cited_segment_count(output: AnalystOutput | None) -> int:
    """Count of segments (any ``segment_kind``) with at least one citation
    -- a summary-only display field, not a D6 metric input extraction."""
    if output is None:
        return 0
    return sum(1 for segment in output.segments if len(segment.cited_citation_ids) >= 1)


def _token_usage_total(attempt: GenerationAttempt, output: AnalystOutput | None) -> int | None:
    """Mirrors ``metrics.py``'s private ``_token_usage_value`` two-source
    fallback rule exactly, for the summary's ``token_usage_total`` field
    only -- never used as a metric input (metrics are computed exclusively
    via ``metrics.py``'s own public functions)."""
    prompt = attempt.token_usage_prompt
    completion = attempt.token_usage_completion
    if prompt is not None and completion is not None:
        return prompt + completion
    if (
        attempt.status == AttemptStatus.SUCCEEDED
        and output is not None
        and output.token_usage_total is not None
    ):
        return output.token_usage_total
    return None


# --- public API ------------------------------------------------------------


async def run_benchmark(
    *,
    agent: _AnalystAgentLike,
    case_seeds: Sequence[AnalystEvaluationCaseSeed],
    run_id: UUID,
    seed: int,
    provider_id: str,
    provider_adapter_version: str,
    provider_model_id: str,
    prompt_id: str,
    prompt_version: str,
    context_builder_version: str,
    verifier_version: str,
    generated_at: datetime,
    source_revision: str | None,
    disclosure: str,
) -> AnalystBenchmarkManifest:
    """Runs one ``generate()`` call per case in ``case_seeds``, serially
    (no ``asyncio.gather``/``TaskGroup``), and assembles the complete
    ``AnalystBenchmarkManifest`` (ADR-0015 D1/D4/D5).

    ``run_id``/``seed``/every ``provider_*``/``prompt_*``/
    ``context_builder_version``/``verifier_version``/``generated_at``/
    ``source_revision``/``disclosure`` are all supplied by the caller (the
    CLI composition root) -- this function never reads a clock, an
    environment variable, or ``app.config``.

    A case recording ``AttemptStatus.FAILED`` (e.g.
    ``CONTEXT_BUDGET_EXCEEDED``) is a normal, successfully-returned result,
    not an exception -- it is recorded in the manifest like any other case.
    A genuine infrastructure error (e.g. a stub repository raising
    ``RecordNotFoundError``) propagates out of this function unchanged.
    """
    observations_by_case_id: dict[UUID, AnalystEvaluationCaseObservation] = {}
    summaries_by_case_id: dict[UUID, AnalystBenchmarkCaseSummary] = {}

    for case_seed in case_seeds:
        case = case_seed.case
        result = await agent.generate(case.human_review_packet_id)
        observation = _to_observation(result)
        observations_by_case_id[case.case_id] = observation

        summaries_by_case_id[case.case_id] = AnalystBenchmarkCaseSummary(
            case_id=case.case_id,
            attempt_status=observation.attempt.status,
            failure_category=observation.attempt.failure_category,
            verification_status=(
                observation.verification.overall_status
                if observation.verification is not None
                else None
            ),
            segment_count=(
                len(observation.output.segments) if observation.output is not None else 0
            ),
            cited_segment_count=_cited_segment_count(observation.output),
            latency_ms=observation.attempt.latency_ms,
            token_usage_total=_token_usage_total(observation.attempt, observation.output),
        )

    ordered_case_ids = sorted(observations_by_case_id, key=str)
    observations = [observations_by_case_id[case_id] for case_id in ordered_case_ids]
    cases = tuple(summaries_by_case_id[case_id] for case_id in ordered_case_ids)

    metrics = {name: metric_function(observations) for name, metric_function in _METRIC_FUNCTIONS}

    case_set_id = case_seeds[0].case.case_set_id
    case_set_version = case_seeds[0].case.case_set_version

    result_hash = compute_result_hash(
        schema_version=BENCHMARK_SCHEMA_VERSION,
        case_set_id=case_set_id,
        case_set_version=case_set_version,
        seed=seed,
        provider_id=provider_id,
        provider_adapter_version=provider_adapter_version,
        provider_model_id=provider_model_id,
        prompt_id=prompt_id,
        prompt_version=prompt_version,
        context_builder_version=context_builder_version,
        verifier_version=verifier_version,
        observations_by_case_id=observations_by_case_id,
    )

    return AnalystBenchmarkManifest(
        schema_version=BENCHMARK_SCHEMA_VERSION,
        run_id=run_id,
        case_set_id=case_set_id,
        case_set_version=case_set_version,
        seed=seed,
        source_revision=source_revision,
        provider_id=provider_id,
        provider_adapter_version=provider_adapter_version,
        provider_model_id=provider_model_id,
        prompt_id=prompt_id,
        prompt_version=prompt_version,
        context_builder_version=context_builder_version,
        verifier_version=verifier_version,
        generated_at=generated_at,
        result_hash=result_hash,
        metrics=metrics,
        cases=cases,
        disclosure=disclosure,
    )
