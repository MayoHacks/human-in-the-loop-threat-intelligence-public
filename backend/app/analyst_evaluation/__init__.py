"""Phase 7 Task 7B -- evaluation contracts and deterministic synthetic
case construction (ADR-0015). See ``cases.py`` for the full design
rationale and the evaluation/production isolation boundary this package
maintains."""

from app.analyst_evaluation.benchmark import (
    BENCHMARK_SCHEMA_VERSION,
    AnalystBenchmarkCaseSummary,
    AnalystBenchmarkManifest,
    compute_result_hash,
    run_benchmark,
)
from app.analyst_evaluation.cases import (
    CASE_SET_ID,
    CASE_SET_VERSION,
    DEFAULT_SEED,
    AnalystEvaluationCase,
    AnalystEvaluationCaseSeed,
    build_case_set,
    iter_cases,
)
from app.analyst_evaluation.comparison import (
    COMPARISON_SCHEMA_VERSION,
    AnalystBenchmarkComparison,
    AnalystCaseComparison,
    AnalystMetricComparison,
    ComparisonLimitation,
    IncompatibleBenchmarkComparisonError,
    compare_benchmark_manifests,
)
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

__all__ = [
    "BENCHMARK_SCHEMA_VERSION",
    "AnalystBenchmarkCaseSummary",
    "AnalystBenchmarkManifest",
    "compute_result_hash",
    "run_benchmark",
    "COMPARISON_SCHEMA_VERSION",
    "AnalystBenchmarkComparison",
    "AnalystCaseComparison",
    "AnalystMetricComparison",
    "ComparisonLimitation",
    "IncompatibleBenchmarkComparisonError",
    "compare_benchmark_manifests",
    "CASE_SET_ID",
    "CASE_SET_VERSION",
    "DEFAULT_SEED",
    "AnalystEvaluationCase",
    "AnalystEvaluationCaseSeed",
    "build_case_set",
    "iter_cases",
    "AnalystEvaluationCaseObservation",
    "abstention_preservation_rate",
    "generation_latency_ms_mean",
    "generation_latency_ms_median",
    "generation_latency_ms_p95",
    "groundedness_rate",
    "token_usage_total_mean",
    "token_usage_total_median",
    "token_usage_total_p95",
    "uncertainty_preservation_rate",
    "unsupported_segment_rate",
    "verifier_fail_rate",
    "verifier_limitation_rate",
    "verifier_pass_rate",
]
