"""Phase 7 Task 7D -- tests for ``app.analyst_evaluation.benchmark``
(ADR-0015 D1/D4/D5/D6).

Reuses ``test_metrics.py``'s existing ``make_generation_attempt``/
``make_analyst_output``/``make_check_result``/``make_verification_result``/
``make_observation``/``make_narrative_segment`` fixture builders rather than
hand-rolling a third, divergent copy (plan J.20).

A handful of tests need a real, end-to-end deterministic-provider
``AnalystAgent`` run over the checked-in Phase 7B case set -- those import
this package's own CLI composition root
(``scripts.run_analyst_benchmark``)'s three private stand-in repositories
directly, rather than duplicating that construction a third time. Every
other test either calls ``compute_result_hash``/``run_benchmark`` directly
against hand-built observations, or drives ``run_benchmark`` against a
small scripted fake agent -- neither of which needs the real pipeline.
"""

import ast
import dataclasses
import json
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import get_type_hints
from uuid import UUID, uuid4

import pytest

import app.analyst_evaluation as analyst_evaluation_package
from app.analyst.agent import AnalystAgent, AnalystAgentResult
from app.analyst.context_builder import CONTEXT_BUILDER_VERSION
from app.analyst.providers.deterministic_template import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    PROVIDER_MODEL_ID,
    DeterministicTemplateAnalystProvider,
)
from app.analyst.verifier import GROUNDING_VERIFIER_VERSION
from app.analyst_evaluation import benchmark as benchmark_module
from app.analyst_evaluation.benchmark import (
    BENCHMARK_SCHEMA_VERSION,
    AnalystBenchmarkManifest,
    compute_result_hash,
    run_benchmark,
)
from app.analyst_evaluation.cases import (
    CASE_SET_ID,
    CASE_SET_VERSION,
    DEFAULT_SEED,
    AnalystEvaluationCaseSeed,
    build_case_set,
)
from app.analyst_evaluation.metrics import (
    AnalystEvaluationCaseObservation,
    abstention_preservation_rate,
    groundedness_rate,
    uncertainty_preservation_rate,
    unsupported_segment_rate,
    verifier_fail_rate,
    verifier_limitation_rate,
    verifier_pass_rate,
)
from app.clock import SystemClock
from app.evaluation.metrics import MetricValue
from app.repositories.errors import RecordNotFoundError
from app.schemas.analyst import (
    ANALYST_DISCLOSURE_TEXT,
    AnalystOutput,
    AnalystSegmentKind,
    AttemptStatus,
    FailureCategory,
    GenerationAttempt,
    VerificationCheckId,
    VerificationResult,
    VerificationStatus,
)
from app.services.analyst import (
    DEFAULT_ANALYST_PROMPT_ID,
    DEFAULT_ANALYST_PROMPT_VERSION,
    default_analyst_context_budget,
)
from scripts.run_analyst_benchmark import (
    _SeededEvidenceBundleRepository,
    _SeededExplanationRepository,
    _SeededHumanReviewPacketRepository,
)
from tests.unit.analyst_evaluation.test_metrics import (
    make_analyst_output,
    make_check_result,
    make_generation_attempt,
    make_narrative_segment,
    make_observation,
    make_verification_result,
)

_RATE_METRIC_FUNCTIONS = (
    groundedness_rate,
    unsupported_segment_rate,
    verifier_pass_rate,
    verifier_fail_rate,
    verifier_limitation_rate,
    abstention_preservation_rate,
    uncertainty_preservation_rate,
)

_APPROVED_METRIC_NAMES = frozenset(
    {
        "groundedness_rate",
        "unsupported_segment_rate",
        "verifier_pass_rate",
        "verifier_fail_rate",
        "verifier_limitation_rate",
        "abstention_preservation_rate",
        "uncertainty_preservation_rate",
        "generation_latency_ms_mean",
        "generation_latency_ms_median",
        "generation_latency_ms_p95",
        "token_usage_total_mean",
        "token_usage_total_median",
        "token_usage_total_p95",
    }
)


# --- shared helpers ---------------------------------------------------------


def _build_real_agent(
    case_seeds: Sequence[AnalystEvaluationCaseSeed],
) -> AnalystAgent:
    """Builds a real ``AnalystAgent`` bound to the deterministic provider,
    seeded from ``case_seeds`` via this package's own CLI composition
    root's stand-in repositories -- reused here rather than duplicated a
    third time."""
    return AnalystAgent(
        human_review_packets=_SeededHumanReviewPacketRepository(case_seeds),
        explanations=_SeededExplanationRepository(case_seeds),
        evidence_bundles=_SeededEvidenceBundleRepository(case_seeds),
        clock=SystemClock(),
        id_factory=uuid4,
        provider_id=PROVIDER_ID,
        provider_adapter_version=PROVIDER_ADAPTER_VERSION,
        provider_factory=lambda: DeterministicTemplateAnalystProvider(),
        context_budget=default_analyst_context_budget(),
        prompt_id=DEFAULT_ANALYST_PROMPT_ID,
        prompt_version=DEFAULT_ANALYST_PROMPT_VERSION,
    )


async def _run_benchmark_with_case_seeds(
    case_seeds: Sequence[AnalystEvaluationCaseSeed],
    *,
    agent: object | None = None,
    seed: int = DEFAULT_SEED,
    run_id: UUID | None = None,
    generated_at: datetime | None = None,
    source_revision: str | None = None,
) -> AnalystBenchmarkManifest:
    resolved_agent = agent if agent is not None else _build_real_agent(case_seeds)
    return await run_benchmark(
        agent=resolved_agent,  # type: ignore[arg-type]
        case_seeds=case_seeds,
        run_id=run_id if run_id is not None else uuid4(),
        seed=seed,
        provider_id=PROVIDER_ID,
        provider_adapter_version=PROVIDER_ADAPTER_VERSION,
        provider_model_id=PROVIDER_MODEL_ID,
        prompt_id=DEFAULT_ANALYST_PROMPT_ID,
        prompt_version=DEFAULT_ANALYST_PROMPT_VERSION,
        context_builder_version=CONTEXT_BUILDER_VERSION,
        verifier_version=GROUNDING_VERIFIER_VERSION,
        generated_at=generated_at if generated_at is not None else SystemClock().now(),
        source_revision=source_revision,
        disclosure=ANALYST_DISCLOSURE_TEXT,
    )


async def _run_real_benchmark(*, seed: int = DEFAULT_SEED) -> AnalystBenchmarkManifest:
    case_seeds = build_case_set(seed=seed)
    return await _run_benchmark_with_case_seeds(case_seeds, seed=seed)


def _hash_kwargs(
    observations_by_case_id: Mapping[UUID, AnalystEvaluationCaseObservation],
) -> dict[str, object]:
    return {
        "schema_version": BENCHMARK_SCHEMA_VERSION,
        "case_set_id": "fixture-case-set",
        "case_set_version": "1",
        "seed": DEFAULT_SEED,
        "provider_id": PROVIDER_ID,
        "provider_adapter_version": PROVIDER_ADAPTER_VERSION,
        "provider_model_id": PROVIDER_MODEL_ID,
        "prompt_id": DEFAULT_ANALYST_PROMPT_ID,
        "prompt_version": DEFAULT_ANALYST_PROMPT_VERSION,
        "context_builder_version": CONTEXT_BUILDER_VERSION,
        "verifier_version": GROUNDING_VERIFIER_VERSION,
        "observations_by_case_id": observations_by_case_id,
    }


def _base_observation() -> AnalystEvaluationCaseObservation:
    output = make_analyst_output(
        segments=(
            make_narrative_segment(
                sequence_index=0,
                segment_kind=AnalystSegmentKind.SUPPORTING_SYNTHESIS,
                text="Fixture narrative text for hash tampering tests.",
                cited_citation_ids=(uuid4(),),
            ),
        )
    )
    verification = make_verification_result(
        checks=(
            make_check_result(
                check_id=VerificationCheckId.SCHEMA_VERSION_SUPPORTED, passed=True
            ),
        ),
        overall_status=VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES,
    )
    return make_observation(output=output, verification=verification)


@dataclasses.dataclass(frozen=True)
class _ScriptedResult:
    attempt: GenerationAttempt
    output: AnalystOutput | None
    verification: VerificationResult | None


class _ScriptedAgent:
    """A minimal, hand-scripted ``_AnalystAgentLike``-conforming fake --
    returns a pre-built result per ``human_review_packet_id``, never runs
    the real pipeline."""

    def __init__(self, results_by_packet_id: Mapping[UUID, _ScriptedResult]) -> None:
        self._results_by_packet_id = results_by_packet_id

    async def generate(self, human_review_packet_id: UUID) -> _ScriptedResult:
        return self._results_by_packet_id[human_review_packet_id]


class _RepositoryLessAgent:
    """A hand-scripted ``_AnalystAgentLike``-conforming fake that always
    raises ``RecordNotFoundError`` -- used to prove a genuine infrastructure
    error propagates out of ``run_benchmark`` rather than being recorded as
    a case failure."""

    async def generate(self, human_review_packet_id: UUID) -> AnalystAgentResult:
        raise RecordNotFoundError(f"HumanReviewPacket {human_review_packet_id} not found.")


# --- 1: one summary per case ------------------------------------------------


async def test_run_benchmark_produces_one_summary_per_case() -> None:
    case_seeds = build_case_set(seed=DEFAULT_SEED)
    manifest = await _run_benchmark_with_case_seeds(case_seeds)

    assert len(manifest.cases) == len(case_seeds)
    manifest_case_ids = [summary.case_id for summary in manifest.cases]
    expected_case_ids = {case_seed.case.case_id for case_seed in case_seeds}
    assert set(manifest_case_ids) == expected_case_ids
    assert len(manifest_case_ids) == len(set(manifest_case_ids))


# --- 2: exactly the thirteen approved metric keys ---------------------------


async def test_manifest_metrics_has_exactly_the_thirteen_approved_keys() -> None:
    approved_names_on_package = set(analyst_evaluation_package.__all__) & _APPROVED_METRIC_NAMES
    assert approved_names_on_package == _APPROVED_METRIC_NAMES, (
        "expected app.analyst_evaluation.__all__ to contain exactly these 13 metric names"
    )

    manifest = await _run_real_benchmark()
    assert set(manifest.metrics.keys()) == _APPROVED_METRIC_NAMES


# --- 3: MetricValue round trip ----------------------------------------------


def test_metric_value_serialization_round_trips_defined_and_undefined() -> None:
    defined = MetricValue(value=0.5)
    undefined = MetricValue(value=None, undefined_reason="fixture undefined reason")
    for original in (defined, undefined):
        restored = MetricValue.model_validate(original.model_dump(mode="json"))
        assert restored == original


# --- 4: case ordering is case_id ascending regardless of input order -------


async def test_case_ordering_is_case_id_ascending() -> None:
    case_seeds = list(build_case_set(seed=DEFAULT_SEED))
    shuffled_case_seeds = list(reversed(case_seeds))
    assert [case_seed.case.case_id for case_seed in shuffled_case_seeds] != [
        case_seed.case.case_id for case_seed in case_seeds
    ]

    manifest = await _run_benchmark_with_case_seeds(
        shuffled_case_seeds, agent=_build_real_agent(shuffled_case_seeds)
    )
    case_ids = [summary.case_id for summary in manifest.cases]
    assert case_ids == sorted(case_ids, key=str)


# --- 5: D4 repeatability -- two independent real executions ----------------


async def test_deterministic_repeatability_same_seed_same_hash() -> None:
    case_seeds = build_case_set(seed=DEFAULT_SEED)
    clock = SystemClock()

    manifest_one = await _run_benchmark_with_case_seeds(
        case_seeds, run_id=uuid4(), generated_at=clock.now()
    )
    time.sleep(0.01)
    manifest_two = await _run_benchmark_with_case_seeds(
        case_seeds, run_id=uuid4(), generated_at=clock.now()
    )

    assert manifest_one.result_hash == manifest_two.result_hash
    assert manifest_one.run_id != manifest_two.run_id
    assert manifest_one.generated_at != manifest_two.generated_at
    for field_name in (
        "schema_version",
        "case_set_id",
        "case_set_version",
        "seed",
        "provider_id",
        "provider_adapter_version",
        "provider_model_id",
        "prompt_id",
        "prompt_version",
        "context_builder_version",
        "verifier_version",
        "cases",
        "metrics",
    ):
        assert getattr(manifest_one, field_name) == getattr(manifest_two, field_name)


# --- 6: four focused tamper cases change the hash ---------------------------


def test_changed_semantic_field_changes_hash() -> None:
    case_id = uuid4()
    base = _base_observation()
    assert base.output is not None
    assert base.verification is not None
    base_hash = compute_result_hash(**_hash_kwargs({case_id: base}))  # type: ignore[arg-type]

    changed_text_output = base.output.model_copy(
        update={
            "segments": (
                base.output.segments[0].model_copy(update={"text": "A materially different text."}),
            )
        }
    )
    hash_with_changed_text = compute_result_hash(
        **_hash_kwargs(  # type: ignore[arg-type]
            {case_id: make_observation(output=changed_text_output, verification=base.verification)}
        )
    )
    assert hash_with_changed_text != base_hash

    changed_citation_output = base.output.model_copy(
        update={
            "segments": (
                base.output.segments[0].model_copy(update={"cited_citation_ids": (uuid4(),)}),
            )
        }
    )
    hash_with_changed_citation = compute_result_hash(
        **_hash_kwargs(  # type: ignore[arg-type]
            {
                case_id: make_observation(
                    output=changed_citation_output, verification=base.verification
                )
            }
        )
    )
    assert hash_with_changed_citation != base_hash

    flipped_check_verification = base.verification.model_copy(
        update={"checks": (base.verification.checks[0].model_copy(update={"passed": False}),)}
    )
    hash_with_flipped_check = compute_result_hash(
        **_hash_kwargs(  # type: ignore[arg-type]
            {case_id: make_observation(output=base.output, verification=flipped_check_verification)}
        )
    )
    assert hash_with_flipped_check != base_hash

    flipped_status_attempt = base.attempt.model_copy(
        update={
            "status": AttemptStatus.FAILED,
            "failure_category": FailureCategory.UNKNOWN_PROVIDER_ERROR,
        }
    )
    hash_with_flipped_status = compute_result_hash(
        **_hash_kwargs(  # type: ignore[arg-type]
            {
                case_id: make_observation(
                    attempt=flipped_status_attempt,
                    output=base.output,
                    verification=base.verification,
                )
            }
        )
    )
    assert hash_with_flipped_status != base_hash


# --- 7: generated_at/run_id excluded from the hash --------------------------


def _build_fixture_manifest(
    *, run_id: UUID, generated_at: datetime, result_hash: str
) -> AnalystBenchmarkManifest:
    return AnalystBenchmarkManifest(
        schema_version=BENCHMARK_SCHEMA_VERSION,
        run_id=run_id,
        case_set_id="fixture-case-set",
        case_set_version="1",
        seed=DEFAULT_SEED,
        source_revision=None,
        provider_id=PROVIDER_ID,
        provider_adapter_version=PROVIDER_ADAPTER_VERSION,
        provider_model_id=PROVIDER_MODEL_ID,
        prompt_id=DEFAULT_ANALYST_PROMPT_ID,
        prompt_version=DEFAULT_ANALYST_PROMPT_VERSION,
        context_builder_version=CONTEXT_BUILDER_VERSION,
        verifier_version=GROUNDING_VERIFIER_VERSION,
        generated_at=generated_at,
        result_hash=result_hash,
        metrics={},
        cases=(),
        disclosure=ANALYST_DISCLOSURE_TEXT,
    )


def test_generated_at_and_run_id_excluded_from_hash() -> None:
    case_id = uuid4()
    observation = _base_observation()
    result_hash = compute_result_hash(**_hash_kwargs({case_id: observation}))  # type: ignore[arg-type]

    manifest_one = _build_fixture_manifest(
        run_id=uuid4(), generated_at=datetime(2026, 1, 1, tzinfo=UTC), result_hash=result_hash
    )
    manifest_two = _build_fixture_manifest(
        run_id=uuid4(), generated_at=datetime(2026, 6, 1, tzinfo=UTC), result_hash=result_hash
    )

    assert manifest_one.result_hash == manifest_two.result_hash
    assert manifest_one.run_id != manifest_two.run_id
    assert manifest_one.generated_at != manifest_two.generated_at


# --- 8/8a: latency/token fields excluded from the hash; rate metrics follow -


def _latency_and_base_observation_pair() -> tuple[
    AnalystEvaluationCaseObservation, AnalystEvaluationCaseObservation
]:
    base = _base_observation()
    with_latency_and_tokens = make_observation(
        attempt=base.attempt.model_copy(
            update={
                "latency_ms": 4200,
                "token_usage_prompt": 11,
                "token_usage_completion": 22,
            }
        ),
        output=base.output,
        verification=base.verification,
    )
    return base, with_latency_and_tokens


def test_latency_and_token_fields_excluded_from_hash() -> None:
    case_id = uuid4()
    base, with_latency_and_tokens = _latency_and_base_observation_pair()

    hash_base = compute_result_hash(**_hash_kwargs({case_id: base}))  # type: ignore[arg-type]
    hash_with_latency = compute_result_hash(
        **_hash_kwargs({case_id: with_latency_and_tokens})  # type: ignore[arg-type]
    )
    assert hash_base == hash_with_latency


def test_rate_metrics_are_hash_equal_whenever_result_hash_is_equal() -> None:
    case_id = uuid4()
    base, with_latency_and_tokens = _latency_and_base_observation_pair()

    hash_base = compute_result_hash(**_hash_kwargs({case_id: base}))  # type: ignore[arg-type]
    hash_with_latency = compute_result_hash(
        **_hash_kwargs({case_id: with_latency_and_tokens})  # type: ignore[arg-type]
    )
    assert hash_base == hash_with_latency

    observations_base = [base]
    observations_with_latency = [with_latency_and_tokens]
    for metric_function in _RATE_METRIC_FUNCTIONS:
        assert metric_function(observations_base) == metric_function(observations_with_latency)


# --- 9: case failure (CONTEXT_BUDGET_EXCEEDED) is recorded, not raised -----


async def test_case_failure_is_recorded_not_raised() -> None:
    """A test-local, hand-built case seed whose packet's minimum-required
    context (per ``app.analyst.context_builder``'s own budget-enforcement
    rule) is deliberately inflated to exceed the smallest schema-permitted
    ``max_output_tokens`` (256) -- never touching 7B's committed fixture set
    (plan J.18). ``AnalystContextBudget.max_output_tokens`` has a schema
    floor of 256 (``ge=256``), and every real committed case's own minimum
    required context is well under that floor, so a real committed case can
    never itself trigger ``CONTEXT_BUDGET_EXCEEDED`` -- only a deliberately
    inflated packet, as built here, can."""
    from app.schemas.analyst import AnalystContextBudget

    base_case_seed = build_case_set(seed=DEFAULT_SEED)[0]
    inflated_packet = base_case_seed.human_review_packet.model_copy(
        update={
            "abstention_reason_codes": tuple(
                f"synthetic_context_budget_test_reason_{index}" for index in range(120)
            )
        }
    )
    inflated_case_seed = base_case_seed.model_copy(
        update={"human_review_packet": inflated_packet}
    )
    case_seeds = (inflated_case_seed,)

    tiny_budget_agent = AnalystAgent(
        human_review_packets=_SeededHumanReviewPacketRepository(case_seeds),
        explanations=_SeededExplanationRepository(case_seeds),
        evidence_bundles=_SeededEvidenceBundleRepository(case_seeds),
        clock=SystemClock(),
        id_factory=uuid4,
        provider_id=PROVIDER_ID,
        provider_adapter_version=PROVIDER_ADAPTER_VERSION,
        provider_factory=lambda: DeterministicTemplateAnalystProvider(),
        context_budget=AnalystContextBudget(budget_version="budget-test-v1", max_output_tokens=256),
        prompt_id=DEFAULT_ANALYST_PROMPT_ID,
        prompt_version=DEFAULT_ANALYST_PROMPT_VERSION,
    )

    manifest = await _run_benchmark_with_case_seeds(case_seeds, agent=tiny_budget_agent)

    assert len(manifest.cases) == 1
    summary = manifest.cases[0]
    assert summary.attempt_status == AttemptStatus.FAILED
    assert summary.failure_category == FailureCategory.CONTEXT_BUDGET_EXCEEDED
    assert summary.verification_status is None
    assert summary.segment_count == 0
    assert summary.cited_segment_count == 0


# --- 10: infrastructure error propagates ------------------------------------


async def test_infrastructure_error_propagates() -> None:
    case_seeds = build_case_set(seed=DEFAULT_SEED)
    with pytest.raises(RecordNotFoundError):
        await _run_benchmark_with_case_seeds(case_seeds, agent=_RepositoryLessAgent())


# --- 11: no raw provider response or prompt anywhere in the manifest -------


async def test_no_raw_provider_response_or_prompt_in_manifest() -> None:
    manifest = await _run_real_benchmark()
    manifest_json = json.dumps(manifest.model_dump(mode="json"))
    for forbidden in ("rendered_prompt", "AnalystGenerationResult", "AnalystGenerationRequest"):
        assert forbidden not in manifest_json


# --- 12: observation bridge field parity (drift guard) ---------------------


def _field_annotations(cls: type) -> dict[str, str]:
    """Normalizes both sides via ``typing.get_type_hints`` (resolving any
    string/forward-reference annotation to a real runtime type object first)
    before stringifying -- so this comparison holds regardless of whether
    either module happens to use ``from __future__ import annotations``."""
    hints = get_type_hints(cls)
    return {field.name: str(hints[field.name]) for field in dataclasses.fields(cls)}


def test_analyst_agent_result_and_observation_stay_field_compatible() -> None:
    agent_result_fields = _field_annotations(AnalystAgentResult)
    observation_fields = _field_annotations(AnalystEvaluationCaseObservation)
    assert agent_result_fields == observation_fields


# --- 13: BENCHMARK_SCHEMA_VERSION pinned literal ----------------------------


def test_benchmark_schema_version_constant() -> None:
    assert BENCHMARK_SCHEMA_VERSION == "1"


# --- 14: manifest JSON round trip + hash recomputation ----------------------


async def test_manifest_json_round_trip() -> None:
    case_seeds = build_case_set(seed=DEFAULT_SEED)
    results_by_packet_id = {
        case_seed.case.human_review_packet_id: _ScriptedResult(
            attempt=make_generation_attempt(
                human_review_packet_id=case_seed.case.human_review_packet_id
            ),
            output=None,
            verification=None,
        )
        for case_seed in case_seeds
    }
    agent = _ScriptedAgent(results_by_packet_id)
    manifest = await _run_benchmark_with_case_seeds(case_seeds, agent=agent)

    reloaded = AnalystBenchmarkManifest.model_validate_json(manifest.model_dump_json())
    assert reloaded == manifest

    observations_by_case_id = {
        case_seed.case.case_id: AnalystEvaluationCaseObservation(
            attempt=results_by_packet_id[case_seed.case.human_review_packet_id].attempt,
            output=None,
            verification=None,
        )
        for case_seed in case_seeds
    }
    recomputed_hash = compute_result_hash(
        schema_version=reloaded.schema_version,
        case_set_id=reloaded.case_set_id,
        case_set_version=reloaded.case_set_version,
        seed=reloaded.seed,
        provider_id=reloaded.provider_id,
        provider_adapter_version=reloaded.provider_adapter_version,
        provider_model_id=reloaded.provider_model_id,
        prompt_id=reloaded.prompt_id,
        prompt_version=reloaded.prompt_version,
        context_builder_version=reloaded.context_builder_version,
        verifier_version=reloaded.verifier_version,
        observations_by_case_id=observations_by_case_id,
    )
    assert recomputed_hash == reloaded.result_hash


# --- 15: pinned known-answer digest -----------------------------------------


async def test_result_hash_matches_pinned_known_answer_digest() -> None:
    """Pinned SHA-256 digest tied exactly to
    ``(BENCHMARK_SCHEMA_VERSION, cases.CASE_SET_ID, cases.CASE_SET_VERSION)``
    == ``("1", "phase7-analyst-evaluation-core-v1", "1")`` -- computed by
    actually running the real deterministic-provider pipeline over
    ``build_case_set(seed=cases.DEFAULT_SEED)`` once. Any deliberate change
    to case-set content, prompt version, context-builder version, verifier
    version, or the hash's own field list requires updating this literal by
    hand, never blindly (plan J.15a)."""
    assert BENCHMARK_SCHEMA_VERSION == "1"
    assert CASE_SET_ID == "phase7-analyst-evaluation-core-v1"
    assert CASE_SET_VERSION == "1"

    manifest = await _run_real_benchmark(seed=DEFAULT_SEED)

    pinned_digest = "b64472ec30f65a9bd7e2b89a363aa0138c7c6fdb63e77cddf2facabab32d70a6"
    assert manifest.result_hash == pinned_digest


# --- 16: benchmark.py imports no app.analyst submodule ----------------------


def test_benchmark_module_imports_no_app_analyst_submodule() -> None:
    """Explicit, benchmark.py-scoped source scan -- restates what the
    general package-wide architecture-boundary test already guarantees,
    named to this one file so a future edit reintroducing an ``app.analyst``
    import fails loudly and legibly (plan J.26). An AST-based import scan
    (mirroring ``test_architecture_boundary.py``'s own technique), not a
    plain substring search -- this module's own docstring legitimately
    mentions ``app.analyst`` in prose."""
    source_path = benchmark_module.__file__
    assert source_path is not None
    with open(source_path, encoding="utf-8") as handle:  # noqa: PTH123
        source = handle.read()

    tree = ast.parse(source)
    imported_module_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_module_names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported_module_names.add(node.module)

    offending = {
        name
        for name in imported_module_names
        if name == "app.analyst" or name.startswith("app.analyst.")
    }
    assert not offending, f"benchmark.py imports forbidden module(s): {offending}"
