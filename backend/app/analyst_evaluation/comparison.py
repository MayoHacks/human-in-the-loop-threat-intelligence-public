"""Phase 7 Task 7F -- deterministic-vs-Anthropic benchmark comparison
(ADR-0015).

``compare_benchmark_manifests`` is a pure, provider-neutral function over
two already-built ``AnalystBenchmarkManifest`` values (Task 7D's
``app.analyst_evaluation.benchmark``) -- it never constructs a provider, an
``AnalystAgent``, or a repository, and never runs a benchmark itself.
Composing the two manifests it compares (one deterministic, one Anthropic)
is exclusively ``backend/scripts/run_analyst_benchmark.py``'s job (its own
``--compare-anthropic`` CLI branch); this module has no import-time
dependency on that script or on ``app.analyst`` at all.

**Zero ``app.analyst``/``app.services``/``app.repositories``/``app.adapters``/
``app.db`` import, by construction.** This module imports only
``app.analyst_evaluation.benchmark`` (same package),
``app.evaluation.metrics.MetricValue`` (the one named exact-module exception
the architecture-boundary test already grants), ``pydantic``, and stdlib --
covered automatically by the existing, unmodified
``test_analyst_evaluation_package_imports_zero_services_repositories_db``.

**Comparability is fail-closed.** ``compare_benchmark_manifests`` raises
``IncompatibleBenchmarkComparisonError`` *before* computing any delta if the
two manifests do not share identical ``case_set_id``/``case_set_version``/
``seed``/``prompt_id``/``prompt_version``/``context_builder_version``/
``verifier_version``, the same ``case_id`` set, and the same metric-key set
-- never silently comparing only the intersection.

**No winner, anywhere.** Neither ``AnalystBenchmarkComparison`` nor any of
its nested types carries a ``winner``/``preferred_provider``/ranking/score
field, and this module computes no aggregate score across metrics --
directionality (higher/lower-is-better per metric) is left entirely to the
human reading the raw values and signed deltas embedded here. A metric that
is undefined on either side is never coerced to ``0.0``: ``delta`` is
``None`` and ``delta_undefined_reason`` explains why, built only from each
side's own already-bounded ``MetricValue.undefined_reason`` string.

**No new raw-response/narrative/credential surface.** Both embedded
manifests are already the bounded, safe representation Task 7D's own
docstring guarantees (no raw provider response, chain-of-thought,
unrestricted prompt payload, credential, or evaluation-truth data) -- this
module adds no new field that could carry any of those.
"""

from datetime import datetime
from enum import StrEnum
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, model_validator

from app.analyst_evaluation.benchmark import AnalystBenchmarkCaseSummary, AnalystBenchmarkManifest
from app.evaluation.metrics import MetricValue

COMPARISON_SCHEMA_VERSION = "1"


class ComparisonLimitation(StrEnum):
    """Fixed, closed-vocabulary caveats every ``AnalystBenchmarkComparison``
    carries verbatim -- never computed, never conditional on the comparison's
    own content."""

    LIVE_LLM_OUTPUT_NONDETERMINISTIC = "live_llm_output_nondeterministic"
    LATENCY_ENVIRONMENT_DEPENDENT = "latency_environment_dependent"
    TOKEN_USAGE_PROVIDER_SPECIFIC = "token_usage_provider_specific"
    NO_OPERATIONAL_VALIDITY_CLAIM = "no_operational_validity_claim"


_FIXED_LIMITATIONS: tuple[ComparisonLimitation, ...] = (
    ComparisonLimitation.LIVE_LLM_OUTPUT_NONDETERMINISTIC,
    ComparisonLimitation.LATENCY_ENVIRONMENT_DEPENDENT,
    ComparisonLimitation.TOKEN_USAGE_PROVIDER_SPECIFIC,
    ComparisonLimitation.NO_OPERATIONAL_VALIDITY_CLAIM,
)


class IncompatibleBenchmarkComparisonError(Exception):
    """Raised by ``compare_benchmark_manifests`` when the two manifests do
    not share comparable provenance (same case set/seed/prompt/context-
    builder-version/verifier-version, the same case-id set, and the same
    metric-key set). A comparison-infrastructure failure, never a
    provider/analyst outcome -- no partial ``AnalystBenchmarkComparison`` is
    ever returned when this is raised."""


class AnalystMetricComparison(BaseModel):
    """One metric's raw values from both runs plus a signed delta -- never a
    winner. ``delta`` is ``None`` if and only if ``delta_undefined_reason``
    is a non-empty string, mirroring ``MetricValue``'s own invariant."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metric_name: str
    deterministic: MetricValue
    anthropic: MetricValue
    delta: float | None
    delta_undefined_reason: str | None

    @model_validator(mode="after")
    def _check_delta_matches_reason(self) -> Self:
        if self.delta is None and not self.delta_undefined_reason:
            raise ValueError(
                "delta_undefined_reason must be a non-empty string when delta is None"
            )
        if self.delta is not None and self.delta_undefined_reason is not None:
            raise ValueError("delta_undefined_reason must be None when delta is not None")
        return self


class AnalystCaseComparison(BaseModel):
    """One case's already-bounded per-run summary from both sides, paired by
    ``case_id`` -- reuses ``AnalystBenchmarkCaseSummary`` verbatim per side
    rather than inventing new scalar fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: UUID
    deterministic: AnalystBenchmarkCaseSummary
    anthropic: AnalystBenchmarkCaseSummary


class AnalystBenchmarkComparison(BaseModel):
    """The complete, versioned output of one deterministic-vs-Anthropic
    comparison (ADR-0015 Task 7F). Embeds both full
    ``AnalystBenchmarkManifest`` values rather than a narrower parallel
    summary type -- every provenance field a report needs (case set, seed,
    both providers' ``provider_id``/``provider_adapter_version``/
    ``provider_model_id``, prompt id/version, context-builder/verifier
    version, ``generated_at``, per-run ``result_hash``) already exists on
    each embedded manifest. No new hash field is introduced: each manifest
    keeps its own already-existing ``result_hash``; the Anthropic side's
    reproducibility across separate live runs is never asserted anywhere.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    comparison_schema_version: str
    comparison_id: UUID
    deterministic_run: AnalystBenchmarkManifest
    anthropic_run: AnalystBenchmarkManifest
    metric_comparisons: tuple[AnalystMetricComparison, ...]
    case_comparisons: tuple[AnalystCaseComparison, ...]
    generated_at: datetime
    limitations: tuple[ComparisonLimitation, ...]
    is_synthetic: Literal[True] = True
    disclosure: str


_COMPARABILITY_SCALAR_FIELDS: tuple[str, ...] = (
    "case_set_id",
    "case_set_version",
    "seed",
    "prompt_id",
    "prompt_version",
    "context_builder_version",
    "verifier_version",
)


def _validate_comparable(
    deterministic_run: AnalystBenchmarkManifest, anthropic_run: AnalystBenchmarkManifest
) -> None:
    """Raises ``IncompatibleBenchmarkComparisonError`` on the first of the
    nine independent comparability dimensions (ADR-0015 Task 7F) that
    differ between the two manifests -- before any delta is computed."""
    for field_name in _COMPARABILITY_SCALAR_FIELDS:
        deterministic_value = getattr(deterministic_run, field_name)
        anthropic_value = getattr(anthropic_run, field_name)
        if deterministic_value != anthropic_value:
            raise IncompatibleBenchmarkComparisonError(
                f"{field_name} differs between runs: "
                f"deterministic={deterministic_value!r}, anthropic={anthropic_value!r}"
            )

    deterministic_case_ids = {case.case_id for case in deterministic_run.cases}
    anthropic_case_ids = {case.case_id for case in anthropic_run.cases}
    if deterministic_case_ids != anthropic_case_ids:
        raise IncompatibleBenchmarkComparisonError(
            "case_id sets differ between runs: "
            f"deterministic_only={sorted(str(cid) for cid in deterministic_case_ids - anthropic_case_ids)}, "  # noqa: E501
            f"anthropic_only={sorted(str(cid) for cid in anthropic_case_ids - deterministic_case_ids)}"  # noqa: E501
        )

    deterministic_metric_keys = set(deterministic_run.metrics)
    anthropic_metric_keys = set(anthropic_run.metrics)
    if deterministic_metric_keys != anthropic_metric_keys:
        raise IncompatibleBenchmarkComparisonError(
            "metric key sets differ between runs: "
            f"deterministic_only={sorted(deterministic_metric_keys - anthropic_metric_keys)}, "
            f"anthropic_only={sorted(anthropic_metric_keys - deterministic_metric_keys)}"
        )


def _compare_metric(
    metric_name: str, deterministic: MetricValue, anthropic: MetricValue
) -> AnalystMetricComparison:
    if deterministic.value is not None and anthropic.value is not None:
        return AnalystMetricComparison(
            metric_name=metric_name,
            deterministic=deterministic,
            anthropic=anthropic,
            delta=anthropic.value - deterministic.value,
            delta_undefined_reason=None,
        )

    if deterministic.value is None and anthropic.value is not None:
        reason = f"deterministic metric undefined: {deterministic.undefined_reason}"
    elif deterministic.value is not None and anthropic.value is None:
        reason = f"anthropic metric undefined: {anthropic.undefined_reason}"
    else:
        reason = (
            f"both metrics undefined: deterministic={deterministic.undefined_reason}; "
            f"anthropic={anthropic.undefined_reason}"
        )

    return AnalystMetricComparison(
        metric_name=metric_name,
        deterministic=deterministic,
        anthropic=anthropic,
        delta=None,
        delta_undefined_reason=reason,
    )


def compare_benchmark_manifests(
    *,
    deterministic_run: AnalystBenchmarkManifest,
    anthropic_run: AnalystBenchmarkManifest,
    comparison_id: UUID,
    generated_at: datetime,
    disclosure: str,
) -> AnalystBenchmarkComparison:
    """Compares two already-built ``AnalystBenchmarkManifest`` values --
    raw values plus signed deltas only, never a winner. Raises
    ``IncompatibleBenchmarkComparisonError`` (no partial result) if the two
    manifests do not share comparable provenance; see
    ``_validate_comparable``."""
    _validate_comparable(deterministic_run, anthropic_run)

    metric_comparisons = tuple(
        _compare_metric(name, deterministic_run.metrics[name], anthropic_run.metrics[name])
        for name in sorted(deterministic_run.metrics)
    )

    deterministic_cases_by_id: dict[UUID, AnalystBenchmarkCaseSummary] = {
        case.case_id: case for case in deterministic_run.cases
    }
    anthropic_cases_by_id: dict[UUID, AnalystBenchmarkCaseSummary] = {
        case.case_id: case for case in anthropic_run.cases
    }
    case_comparisons = tuple(
        AnalystCaseComparison(
            case_id=case_id,
            deterministic=deterministic_cases_by_id[case_id],
            anthropic=anthropic_cases_by_id[case_id],
        )
        for case_id in sorted(deterministic_cases_by_id, key=str)
    )

    return AnalystBenchmarkComparison(
        comparison_schema_version=COMPARISON_SCHEMA_VERSION,
        comparison_id=comparison_id,
        deterministic_run=deterministic_run,
        anthropic_run=anthropic_run,
        metric_comparisons=metric_comparisons,
        case_comparisons=case_comparisons,
        generated_at=generated_at,
        limitations=_FIXED_LIMITATIONS,
        disclosure=disclosure,
    )
