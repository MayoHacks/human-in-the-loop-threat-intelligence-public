"""Phase 7 Task 7C -- analyst-evaluation metrics (ADR-0015 D6).

Thirteen pure metric functions, each ``Sequence[AnalystEvaluationCaseObservation]
-> app.evaluation.metrics.MetricValue``, computed directly from a completed
benchmark run's collected pipeline output. Reuses ``MetricValue``'s existing
``value``/``undefined_reason`` XOR convention exactly as
``app.retrieval_evaluation.metrics`` already does -- a mathematically
undefined case (zero-denominator/no-eligible-population) always reports
``MetricValue(value=None, undefined_reason=...)``, never a fabricated
``0.0``.

``AnalystEvaluationCaseObservation`` carries no evaluation-truth field of
any kind: every field is exactly what ``AnalystAgent.generate()`` already
produced for one case (``GenerationAttempt``/``AnalystOutput``/
``VerificationResult``), never a separately authored expected value
(ADR-0015 D2). It is field-for-field identical to
``app.analyst.agent.AnalystAgentResult``, defined locally here so this
module never imports ``app.analyst`` at all (see ADR-0015 D1's per-module
import table: ``metrics.py`` may import only ``app.schemas.analyst`` and
``app.evaluation.metrics.MetricValue``, and must never import
``app.analyst.*`` -- including ``app.analyst.verifier``/``app.analyst.agent``
-- ``app.services.*``, ``app.repositories.*``, ``app.db.*``,
``app.adapters.*``, ``app.training.*``, any provider adapter, or
``app.schemas.retrieval_evaluation``).

No metric formula in this module ever branches on ``provider_id``/
``provider_adapter_version``/``provider_model_id`` -- every formula reads
only segment/check/latency/token-usage fields that exist identically
regardless of which provider produced them.

**``verifier_pass_rate`` is expected to read ``0.0`` on every run built
from a real ``GroundingVerifier.verify()`` call, not a defect.**
``_check_unsupported_claim_detection`` (``app/analyst/verifier.py``)
unconditionally sets ``is_deterministically_checkable=False``, so
``_compute_overall_status`` can never resolve to plain ``PASSED`` for any
output the real verifier produces -- only ``PASSED_WITH_UNVERIFIED_
PROPERTIES`` or ``FAILED``. This module's own tests exercise this metric's
positive branch only via a hand-constructed ``VerificationResult`` fixture,
never a real ``verify()`` call, which cannot produce one -- this is a
self-documenting guard against ever mistaking a synthetic test fixture for
real verifier output or "fixing" ``GroundingVerifier`` to make this metric
look healthier.

No ``Decimal``, no rounding anywhere in this module -- ordinary Python
``float`` arithmetic throughout, mirroring ``app.evaluation.metrics``/
``app.retrieval_evaluation.metrics``'s identical existing precedent.
"""

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from app.evaluation.metrics import MetricValue
from app.schemas.analyst import (
    AnalystOutput,
    AnalystSegmentKind,
    AttemptStatus,
    GenerationAttempt,
    VerificationCheckId,
    VerificationResult,
    VerificationStatus,
)

_CITABLE_SEGMENT_KINDS = frozenset(
    {AnalystSegmentKind.SUPPORTING_SYNTHESIS, AnalystSegmentKind.CONTRADICTING_SYNTHESIS}
)

# The four exact undefined_reason strings ADR-0015 D6 specifies, reused
# verbatim by every metric that shares one of these populations -- no
# metric in this module invents its own wording.
_NO_CITABLE_SEGMENTS_REASON = "no citable-kind segments in this run"
_NO_SUCCESSFUL_ATTEMPTS_REASON = "no successful generation attempts in this run"
_NO_LATENCY_REASON = "no attempts recorded latency"
_NO_TOKEN_USAGE_REASON = "no attempts recorded token usage"


@dataclass(frozen=True)
class AnalystEvaluationCaseObservation:
    """One case's collected pipeline output for metric computation.

    Field-for-field identical to ``app.analyst.agent.AnalystAgentResult``,
    defined locally so this module never imports ``app.analyst`` (see
    module docstring). A plain frozen ``dataclass``, not a Pydantic model --
    a transient, in-memory-only aggregation type, never serialized, never
    persisted. Carries no evaluation-truth field of any kind.

    Every metric function below takes ``Sequence[AnalystEvaluationCase
    Observation]`` (not a bare ``Iterable``): each function fully consumes
    its input once, and a caller computing multiple metrics over the same
    run's collected results must materialize a ``tuple``/``list`` once, not
    a one-shot generator/iterator.
    """

    attempt: GenerationAttempt
    output: AnalystOutput | None
    verification: VerificationResult | None


# --- private shared helpers ------------------------------------------------


def _rate(numerator: int, denominator: int, undefined_reason: str) -> MetricValue:
    """Shared zero-denominator idiom for every one of the seven rate
    metrics below -- written and tested exactly once."""
    if denominator == 0:
        return MetricValue(value=None, undefined_reason=undefined_reason)
    return MetricValue(value=numerator / denominator)


def _p95(sorted_values: Sequence[float]) -> float:
    """Nearest-rank p95 (ADR-0015 D6 / plan I.5, exact formula). ``sorted_
    values`` must already be sorted ascending -- ``_aggregate`` below always
    sorts before calling this. For small ``n`` this frequently returns the
    population maximum -- a documented property of nearest-rank p95 at
    small sample sizes, not a bug."""
    n = len(sorted_values)
    index = max(0, min(n - 1, math.ceil(0.95 * n) - 1))
    return sorted_values[index]


def _aggregate(
    values: Sequence[float], missing_reason: str
) -> tuple[MetricValue, MetricValue, MetricValue]:
    """Shared mean/median/p95 aggregation for every one of the six numeric
    metrics below -- the "no eligible values" branch and the three formulas
    are each written once. Returns ``(mean, median, p95)``, in that order."""
    if not values:
        undefined = MetricValue(value=None, undefined_reason=missing_reason)
        return undefined, undefined, undefined
    sorted_values = sorted(values)
    mean_value = sum(sorted_values) / len(sorted_values)
    median_value = statistics.median(sorted_values)
    p95_value = _p95(sorted_values)
    return (
        MetricValue(value=mean_value),
        MetricValue(value=median_value),
        MetricValue(value=p95_value),
    )


def _eligible_verifications(
    observations: Sequence[AnalystEvaluationCaseObservation],
) -> list[VerificationResult]:
    """The eligible population shared by ``verifier_pass_rate``/``_fail_
    rate``/``_limitation_rate``/``abstention_preservation_rate``/
    ``uncertainty_preservation_rate``: every observation whose ``verification
    is not None`` (equivalently, ``attempt.status == AttemptStatus.
    SUCCEEDED`` per ADR-0014 D7's lifecycle table -- implemented as the
    ``verification is not None`` check directly, since this module makes no
    assumption about an invariant enforced elsewhere)."""
    return [obs.verification for obs in observations if obs.verification is not None]


def _check_passed(verification: VerificationResult, check_id: VerificationCheckId) -> bool:
    """Whether ``verification.checks`` contains an entry for ``check_id``
    with ``passed is True``. Builds a ``{check_id: check}`` lookup per call;
    if the check_id is absent (should never occur given
    ``GroundingVerifier.verify()``'s own fixed 19-entry-tuple invariant, but
    a hand-built test fixture could omit it), this returns ``False`` --
    excluded from a numerator, never treated as an error."""
    checks_by_id = {check.check_id: check for check in verification.checks}
    check = checks_by_id.get(check_id)
    return check is not None and check.passed is True


def _latency_values(observations: Sequence[AnalystEvaluationCaseObservation]) -> list[float]:
    """Population for the three ``generation_latency_ms_*`` metrics: every
    attempt's ``latency_ms``, filtered to not-``None`` -- all attempts,
    ``SUCCEEDED`` or ``FAILED``, that recorded a latency (ADR-0015 D6:
    explicitly not restricted to successful/verified cases)."""
    return [
        float(observation.attempt.latency_ms)
        for observation in observations
        if observation.attempt.latency_ms is not None
    ]


def _token_usage_value(observation: AnalystEvaluationCaseObservation) -> float | None:
    """One observation's token-usage total, per ADR-0015 D6's exact
    two-source fallback: the sum of ``attempt.token_usage_prompt``/
    ``token_usage_completion`` when both are populated; otherwise, for a
    ``SUCCEEDED`` attempt with an ``AnalystOutput``, falls back to
    ``output.token_usage_total`` when populated; otherwise ``None`` (the
    observation contributes no value -- excluded, never zeroed)."""
    prompt = observation.attempt.token_usage_prompt
    completion = observation.attempt.token_usage_completion
    if prompt is not None and completion is not None:
        return float(prompt + completion)
    if (
        observation.attempt.status == AttemptStatus.SUCCEEDED
        and observation.output is not None
        and observation.output.token_usage_total is not None
    ):
        return float(observation.output.token_usage_total)
    return None


def _token_usage_values(observations: Sequence[AnalystEvaluationCaseObservation]) -> list[float]:
    """Population for the three ``token_usage_total_*`` metrics: every
    observation's ``_token_usage_value``, filtered to not-``None``."""
    values: list[float] = []
    for observation in observations:
        value = _token_usage_value(observation)
        if value is not None:
            values.append(value)
    return values


# --- rate metrics (ADR-0015 D6) --------------------------------------------


def groundedness_rate(observations: Sequence[AnalystEvaluationCaseObservation]) -> MetricValue:
    """Fraction of ``SUPPORTING_SYNTHESIS``/``CONTRADICTING_SYNTHESIS``
    narrative segments that carry at least one citation. **Does not mean**:
    that the citation is semantically correct, that the cited excerpt
    actually supports the claim's meaning, or anything about
    ``UNCERTAINTY_STATEMENT``/``ABSTENTION_STATEMENT``/``LIMITATION_
    STATEMENT`` segments (never required to cite, per ADR-0014 D6, so never
    in this population)."""
    citable_segments = [
        segment
        for observation in observations
        if observation.output is not None
        for segment in observation.output.segments
        if segment.segment_kind in _CITABLE_SEGMENT_KINDS
    ]
    numerator = sum(1 for segment in citable_segments if len(segment.cited_citation_ids) >= 1)
    return _rate(numerator, len(citable_segments), _NO_CITABLE_SEGMENTS_REASON)


def unsupported_segment_rate(
    observations: Sequence[AnalystEvaluationCaseObservation],
) -> MetricValue:
    """Fraction of the identical ``groundedness_rate`` population that
    carries zero citations -- the exact mathematical complement of
    ``groundedness_rate`` whenever both are defined, but implemented as an
    independent formula (own numerator computed directly, not derived by
    subtracting ``groundedness_rate``'s result) so that complement
    relationship is a provable sanity check in tests, not a tautological
    one."""
    citable_segments = [
        segment
        for observation in observations
        if observation.output is not None
        for segment in observation.output.segments
        if segment.segment_kind in _CITABLE_SEGMENT_KINDS
    ]
    numerator = sum(1 for segment in citable_segments if len(segment.cited_citation_ids) == 0)
    return _rate(numerator, len(citable_segments), _NO_CITABLE_SEGMENTS_REASON)


def verifier_pass_rate(observations: Sequence[AnalystEvaluationCaseObservation]) -> MetricValue:
    """Fraction of verified cases whose ``VerificationResult.overall_status
    == PASSED``. See module docstring: structurally ``0.0`` on every run
    built from a real ``verify()`` call, not a defect."""
    verifications = _eligible_verifications(observations)
    numerator = sum(
        1
        for verification in verifications
        if verification.overall_status == VerificationStatus.PASSED
    )
    return _rate(numerator, len(verifications), _NO_SUCCESSFUL_ATTEMPTS_REASON)


def verifier_fail_rate(observations: Sequence[AnalystEvaluationCaseObservation]) -> MetricValue:
    """Fraction of verified cases whose ``overall_status == FAILED``."""
    verifications = _eligible_verifications(observations)
    numerator = sum(
        1
        for verification in verifications
        if verification.overall_status == VerificationStatus.FAILED
    )
    return _rate(numerator, len(verifications), _NO_SUCCESSFUL_ATTEMPTS_REASON)


def verifier_limitation_rate(
    observations: Sequence[AnalystEvaluationCaseObservation],
) -> MetricValue:
    """Fraction of verified cases whose ``overall_status ==
    PASSED_WITH_UNVERIFIED_PROPERTIES`` -- the expected steady state for a
    real ``verify()`` run (ADR-0014 D7)."""
    verifications = _eligible_verifications(observations)
    numerator = sum(
        1
        for verification in verifications
        if verification.overall_status == VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES
    )
    return _rate(numerator, len(verifications), _NO_SUCCESSFUL_ATTEMPTS_REASON)


def abstention_preservation_rate(
    observations: Sequence[AnalystEvaluationCaseObservation],
) -> MetricValue:
    """Fraction of verified cases whose ``ABSTENTION_PRESERVATION`` check
    passed -- aggregates an already-computed ``GroundingVerifier`` check
    result; never re-derives should-abstain truth itself and never reads a
    ``HumanReviewPacket``."""
    verifications = _eligible_verifications(observations)
    numerator = sum(
        1
        for verification in verifications
        if _check_passed(verification, VerificationCheckId.ABSTENTION_PRESERVATION)
    )
    return _rate(numerator, len(verifications), _NO_SUCCESSFUL_ATTEMPTS_REASON)


def uncertainty_preservation_rate(
    observations: Sequence[AnalystEvaluationCaseObservation],
) -> MetricValue:
    """Fraction of verified cases whose ``UNCERTAINTY_PRESERVATION`` check
    passed -- same pattern as ``abstention_preservation_rate``."""
    verifications = _eligible_verifications(observations)
    numerator = sum(
        1
        for verification in verifications
        if _check_passed(verification, VerificationCheckId.UNCERTAINTY_PRESERVATION)
    )
    return _rate(numerator, len(verifications), _NO_SUCCESSFUL_ATTEMPTS_REASON)


# --- numeric aggregation metrics (ADR-0015 D6) ------------------------------


def generation_latency_ms_mean(
    observations: Sequence[AnalystEvaluationCaseObservation],
) -> MetricValue:
    """Mean of ``GenerationAttempt.latency_ms`` across all attempts (success
    or failure) that recorded a latency. Never reproducibility/hash-asserted
    (ADR-0015 D4)."""
    mean_value, _median_value, _p95_value = _aggregate(
        _latency_values(observations), _NO_LATENCY_REASON
    )
    return mean_value


def generation_latency_ms_median(
    observations: Sequence[AnalystEvaluationCaseObservation],
) -> MetricValue:
    """Median of the same population as ``generation_latency_ms_mean``,
    via ``statistics.median``."""
    _mean_value, median_value, _p95_value = _aggregate(
        _latency_values(observations), _NO_LATENCY_REASON
    )
    return median_value


def generation_latency_ms_p95(
    observations: Sequence[AnalystEvaluationCaseObservation],
) -> MetricValue:
    """Nearest-rank p95 of the same population as ``generation_latency_ms_
    mean`` (see ``_p95``)."""
    _mean_value, _median_value, p95_value = _aggregate(
        _latency_values(observations), _NO_LATENCY_REASON
    )
    return p95_value


def token_usage_total_mean(
    observations: Sequence[AnalystEvaluationCaseObservation],
) -> MetricValue:
    """Mean of the per-observation token-usage total (see
    ``_token_usage_value`` for the exact two-source fallback rule). A
    ``FAILED`` attempt with neither source populated is excluded, never
    counted as zero."""
    mean_value, _median_value, _p95_value = _aggregate(
        _token_usage_values(observations), _NO_TOKEN_USAGE_REASON
    )
    return mean_value


def token_usage_total_median(
    observations: Sequence[AnalystEvaluationCaseObservation],
) -> MetricValue:
    """Median of the same population as ``token_usage_total_mean``."""
    _mean_value, median_value, _p95_value = _aggregate(
        _token_usage_values(observations), _NO_TOKEN_USAGE_REASON
    )
    return median_value


def token_usage_total_p95(
    observations: Sequence[AnalystEvaluationCaseObservation],
) -> MetricValue:
    """Nearest-rank p95 of the same population as ``token_usage_total_
    mean``."""
    _mean_value, _median_value, p95_value = _aggregate(
        _token_usage_values(observations), _NO_TOKEN_USAGE_REASON
    )
    return p95_value
