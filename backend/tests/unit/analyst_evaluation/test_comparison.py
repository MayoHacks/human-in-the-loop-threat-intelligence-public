"""Phase 7 Task 7F -- unit tests for
``app.analyst_evaluation.comparison.compare_benchmark_manifests`` (ADR-0015).

Pure, no-network, no-``app.analyst``-import tests over hand-built
``AnalystBenchmarkManifest``/``AnalystBenchmarkCaseSummary`` fixtures -- this
file never constructs a provider, an ``AnalystAgent``, or a repository, and
never imports ``app.analyst`` or ``scripts.run_analyst_benchmark``.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.analyst_evaluation.benchmark import AnalystBenchmarkCaseSummary, AnalystBenchmarkManifest
from app.analyst_evaluation.comparison import (
    AnalystBenchmarkComparison,
    AnalystCaseComparison,
    AnalystMetricComparison,
    ComparisonLimitation,
    IncompatibleBenchmarkComparisonError,
    compare_benchmark_manifests,
)
from app.evaluation.metrics import MetricValue
from app.schemas.analyst import AttemptStatus, VerificationStatus

_METRIC_KEYS = (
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
)

_GENERATED_AT = datetime(2026, 8, 21, 12, 0, 0, tzinfo=UTC)
_DISCLOSURE = "Synthetic benchmark output. Not evaluation truth. No autonomous action taken."


def _case_id(n: int) -> UUID:
    return UUID(int=n)


def _case_summary(case_id: UUID, **overrides: object) -> AnalystBenchmarkCaseSummary:
    defaults: dict[str, object] = {
        "case_id": case_id,
        "attempt_status": AttemptStatus.SUCCEEDED,
        "failure_category": None,
        "verification_status": VerificationStatus.PASSED,
        "segment_count": 2,
        "cited_segment_count": 2,
        "latency_ms": 120,
        "token_usage_total": 500,
    }
    defaults.update(overrides)
    return AnalystBenchmarkCaseSummary(**defaults)  # type: ignore[arg-type]


def _metric_value(value: float | None, undefined_reason: str | None = None) -> MetricValue:
    return MetricValue(value=value, undefined_reason=undefined_reason)


def _metrics(overrides: dict[str, MetricValue] | None = None) -> dict[str, MetricValue]:
    metrics = {key: _metric_value(0.5) for key in _METRIC_KEYS}
    if overrides:
        metrics.update(overrides)
    return metrics


def _manifest(
    *,
    metric_overrides: dict[str, MetricValue] | None = None,
    metrics: dict[str, MetricValue] | None = None,
    case_ids: tuple[UUID, ...] = (_case_id(1), _case_id(2)),
    **overrides: object,
) -> AnalystBenchmarkManifest:
    resolved_metrics = metrics if metrics is not None else _metrics(metric_overrides)
    defaults: dict[str, object] = {
        "schema_version": "1",
        "run_id": uuid4(),
        "case_set_id": "phase7-analyst-evaluation-core-v1",
        "case_set_version": "1",
        "seed": 7000,
        "source_revision": None,
        "provider_id": "deterministic",
        "provider_adapter_version": "deterministic-provider-v1",
        "provider_model_id": "deterministic-template-v1",
        "prompt_id": "analyst_v1",
        "prompt_version": "1.0",
        "context_builder_version": "context-builder-v1",
        "verifier_version": "grounding-verifier-v1",
        "generated_at": _GENERATED_AT,
        "result_hash": "a" * 64,
        "metrics": resolved_metrics,
        "cases": tuple(_case_summary(cid) for cid in case_ids),
        "disclosure": _DISCLOSURE,
    }
    defaults.update(overrides)
    return AnalystBenchmarkManifest(**defaults)  # type: ignore[arg-type]


def _compare(
    deterministic_run: AnalystBenchmarkManifest, anthropic_run: AnalystBenchmarkManifest
) -> AnalystBenchmarkComparison:
    return compare_benchmark_manifests(
        deterministic_run=deterministic_run,
        anthropic_run=anthropic_run,
        comparison_id=uuid4(),
        generated_at=_GENERATED_AT,
        disclosure=_DISCLOSURE,
    )


# --- both-defined delta arithmetic (asymmetric, non-round fixture values) --


def test_both_defined_delta_is_signed_anthropic_minus_deterministic() -> None:
    det = _manifest(metric_overrides={"groundedness_rate": _metric_value(0.30)})
    anth = _manifest(metric_overrides={"groundedness_rate": _metric_value(0.55)})

    comparison = _compare(det, anth)

    metric = next(m for m in comparison.metric_comparisons if m.metric_name == "groundedness_rate")
    assert metric.delta == pytest.approx(0.25)
    assert metric.delta_undefined_reason is None
    assert metric.deterministic.value == pytest.approx(0.30)
    assert metric.anthropic.value == pytest.approx(0.55)


# --- undefined-metric handling: three distinct sub-cases --------------------


def test_deterministic_side_undefined_only() -> None:
    det = _manifest(
        metric_overrides={"groundedness_rate": _metric_value(None, "no positive predictions")}
    )
    anth = _manifest(metric_overrides={"groundedness_rate": _metric_value(0.4)})

    comparison = _compare(det, anth)

    metric = next(m for m in comparison.metric_comparisons if m.metric_name == "groundedness_rate")
    assert metric.delta is None
    assert (
        metric.delta_undefined_reason
        == "deterministic metric undefined: no positive predictions"
    )


def test_anthropic_side_undefined_only() -> None:
    det = _manifest(metric_overrides={"groundedness_rate": _metric_value(0.4)})
    anth = _manifest(
        metric_overrides={"groundedness_rate": _metric_value(None, "no non-abstained cases")}
    )

    comparison = _compare(det, anth)

    metric = next(m for m in comparison.metric_comparisons if m.metric_name == "groundedness_rate")
    assert metric.delta is None
    assert metric.delta_undefined_reason == "anthropic metric undefined: no non-abstained cases"


def test_both_sides_undefined() -> None:
    det = _manifest(
        metric_overrides={"groundedness_rate": _metric_value(None, "det reason")}
    )
    anth = _manifest(
        metric_overrides={"groundedness_rate": _metric_value(None, "anth reason")}
    )

    comparison = _compare(det, anth)

    metric = next(m for m in comparison.metric_comparisons if m.metric_name == "groundedness_rate")
    assert metric.delta is None
    assert metric.delta_undefined_reason == "both metrics undefined: deterministic=det reason; anthropic=anth reason"  # noqa: E501


# --- exact 13-metric-key coverage -------------------------------------------


def test_metric_comparisons_cover_exactly_the_fixed_thirteen_keys() -> None:
    comparison = _compare(_manifest(), _manifest())
    assert {m.metric_name for m in comparison.metric_comparisons} == set(_METRIC_KEYS)
    assert len(comparison.metric_comparisons) == 13


# --- case-id alignment -------------------------------------------------------


def test_case_comparisons_cover_every_case_id_exactly_once() -> None:
    case_ids = (_case_id(10), _case_id(20), _case_id(30))
    det = _manifest(case_ids=case_ids)
    anth = _manifest(case_ids=case_ids)

    comparison = _compare(det, anth)

    assert {c.case_id for c in comparison.case_comparisons} == set(case_ids)
    assert len(comparison.case_comparisons) == len(case_ids)
    for case_comparison in comparison.case_comparisons:
        assert case_comparison.deterministic.case_id == case_comparison.case_id
        assert case_comparison.anthropic.case_id == case_comparison.case_id


# --- IncompatibleBenchmarkComparisonError: nine independent dimensions -----


def test_mismatched_case_set_id_raises() -> None:
    det = _manifest()
    anth = _manifest(case_set_id="a-different-case-set")
    with pytest.raises(IncompatibleBenchmarkComparisonError):
        _compare(det, anth)


def test_mismatched_case_set_version_raises() -> None:
    det = _manifest()
    anth = _manifest(case_set_version="2")
    with pytest.raises(IncompatibleBenchmarkComparisonError):
        _compare(det, anth)


def test_mismatched_seed_raises() -> None:
    det = _manifest()
    anth = _manifest(seed=7001)
    with pytest.raises(IncompatibleBenchmarkComparisonError):
        _compare(det, anth)


def test_mismatched_prompt_id_with_matching_prompt_version_raises() -> None:
    det = _manifest(prompt_id="analyst_v1", prompt_version="1.0")
    anth = _manifest(prompt_id="analyst_v2", prompt_version="1.0")
    with pytest.raises(IncompatibleBenchmarkComparisonError):
        _compare(det, anth)


def test_mismatched_prompt_version_with_matching_prompt_id_raises() -> None:
    det = _manifest(prompt_id="analyst_v1", prompt_version="1.0")
    anth = _manifest(prompt_id="analyst_v1", prompt_version="1.1")
    with pytest.raises(IncompatibleBenchmarkComparisonError):
        _compare(det, anth)


def test_mismatched_context_builder_version_raises() -> None:
    det = _manifest()
    anth = _manifest(context_builder_version="context-builder-v2")
    with pytest.raises(IncompatibleBenchmarkComparisonError):
        _compare(det, anth)


def test_mismatched_verifier_version_raises() -> None:
    det = _manifest()
    anth = _manifest(verifier_version="grounding-verifier-v2")
    with pytest.raises(IncompatibleBenchmarkComparisonError):
        _compare(det, anth)


def test_mismatched_case_id_sets_raises() -> None:
    det = _manifest(case_ids=(_case_id(1), _case_id(2)))
    anth = _manifest(case_ids=(_case_id(1), _case_id(3)))
    with pytest.raises(IncompatibleBenchmarkComparisonError):
        _compare(det, anth)


def test_mismatched_metric_key_sets_raises() -> None:
    det = _manifest()
    incomplete_metrics = _metrics()
    del incomplete_metrics["groundedness_rate"]
    anth = _manifest(metrics=incomplete_metrics)
    with pytest.raises(IncompatibleBenchmarkComparisonError):
        _compare(det, anth)


def test_incompatible_comparison_returns_no_partial_result() -> None:
    det = _manifest()
    anth = _manifest(case_set_id="a-different-case-set")
    try:
        result = compare_benchmark_manifests(
            deterministic_run=det,
            anthropic_run=anth,
            comparison_id=uuid4(),
            generated_at=_GENERATED_AT,
            disclosure=_DISCLOSURE,
        )
    except IncompatibleBenchmarkComparisonError:
        pass
    else:
        pytest.fail(f"expected IncompatibleBenchmarkComparisonError, got a result: {result!r}")


# --- no winner/ranking field anywhere ---------------------------------------


def test_no_winner_or_ranking_field_exists_on_any_type() -> None:
    forbidden_substrings = ("winner", "preferred_provider", "ranking", "score")
    for model_class in (AnalystBenchmarkComparison, AnalystMetricComparison, AnalystCaseComparison):
        field_names = set(model_class.model_fields)
        for forbidden in forbidden_substrings:
            offending = [name for name in field_names if forbidden in name.lower()]
            assert not offending, (
                f"{model_class.__name__} has field(s) {offending} matching forbidden "
                f"term {forbidden!r}"
            )


# --- fixed limitations / synthetic marker / disclosure ----------------------


def test_limitations_is_always_the_fixed_four_member_tuple() -> None:
    comparison = _compare(_manifest(), _manifest(provider_id="anthropic"))
    assert comparison.limitations == (
        ComparisonLimitation.LIVE_LLM_OUTPUT_NONDETERMINISTIC,
        ComparisonLimitation.LATENCY_ENVIRONMENT_DEPENDENT,
        ComparisonLimitation.TOKEN_USAGE_PROVIDER_SPECIFIC,
        ComparisonLimitation.NO_OPERATIONAL_VALIDITY_CLAIM,
    )


def test_is_synthetic_and_disclosure_are_populated() -> None:
    comparison = _compare(_manifest(), _manifest(provider_id="anthropic"))
    assert comparison.is_synthetic is True
    assert comparison.disclosure == _DISCLOSURE


# --- JSON round-trip ----------------------------------------------------------


def test_round_trips_through_model_dump_json_and_model_validate_json() -> None:
    comparison = _compare(_manifest(), _manifest(provider_id="anthropic"))
    serialized = comparison.model_dump_json()
    restored = AnalystBenchmarkComparison.model_validate_json(serialized)
    assert restored == comparison
