"""Phase 7 Task 7C -- known-answer, zero-denominator, missing-data,
ordering-independence, and provider-neutrality tests for
``app.analyst_evaluation.metrics`` (ADR-0015 D6, plan section I.7).

Every fixture below is a directly-constructed ``GenerationAttempt``/
``AnalystOutput``/``AnalystNarrativeSegment``/``VerificationResult``/
``VerificationCheckResult``/``AnalystEvaluationCaseObservation`` -- no test
in this file calls ``build_case_set()`` or runs a real
``GroundingVerifier.verify()``. Every literal expected value is computed by
hand (a comment makes the arithmetic inspectable), never by calling the
function under test a second time as the only assertion.

Narrative-segment ``text`` values reuse ``verifier_fixtures.
_DEFAULT_SEGMENT_TEXT`` (a generic, trivial, non-narrative placeholder) --
defense in depth on top of the existing ``AnalystNarrativeText`` ->
``reject_operational_language``/``reject_real_data_indicators`` validator
backstop, which already mechanically rejects operational/real-data-shaped
content at construction time regardless.

**Plan I.7 items 22-24 (not separate automated tests, per the plan's own
text):** item 22 (``MetricValue``'s XOR validator) is implicitly proven by
every test below successfully constructing a ``MetricValue`` result at all
-- the validator would raise otherwise. Item 23 (no DB/network/provider
import anywhere in this file or in ``metrics.py``) is a manual,
non-CI-enforced check performed at implementation time by direct
inspection of both files' import statements -- not a dedicated test, per
the plan's own explicit framing ("weaker than the other 24 items ...
called out as such"). Item 24 (``metrics.py``'s own import boundary) is
covered by ``test_architecture_boundary.py``'s existing package-wide AST
scan, which already includes ``metrics.py`` among the files it walks --
not duplicated here.
"""

import ast
import inspect
from typing import Any
from uuid import uuid4

import pytest

from app.analyst_evaluation import metrics as metrics_module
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
from app.schemas.analyst import (
    ANALYST_DISCLOSURE_TEXT,
    AnalystNarrativeSegment,
    AnalystOutput,
    AnalystSegmentKind,
    AttemptStatus,
    FailureCategory,
    GenerationAttempt,
    VerificationCheckId,
    VerificationCheckResult,
    VerificationResult,
    VerificationStatus,
)
from tests.fixtures.analyst.packet_fixtures import FIXTURE_TIME, make_provenance
from tests.fixtures.analyst.verifier_fixtures import _DEFAULT_SEGMENT_TEXT

_PLACEHOLDER_CHECKSUM = "0" * 64

# --- local fixture factories (mirrors tests/fixtures/analyst/*.py's own
# make_*(**overrides) convention) -------------------------------------------


def make_narrative_segment(**overrides: Any) -> AnalystNarrativeSegment:
    defaults: dict[str, Any] = {
        "segment_id": uuid4(),
        "sequence_index": 0,
        "segment_kind": AnalystSegmentKind.SUPPORTING_SYNTHESIS,
        "text": _DEFAULT_SEGMENT_TEXT,
        "cited_citation_ids": (),
    }
    defaults.update(overrides)
    return AnalystNarrativeSegment(**defaults)


def make_generation_attempt(**overrides: Any) -> GenerationAttempt:
    defaults: dict[str, Any] = {
        "attempt_id": uuid4(),
        "human_review_packet_id": uuid4(),
        "provider_id": "deterministic",
        "provider_adapter_version": "deterministic-provider-v1",
        "provider_model_id": "deterministic-template-v1",
        "prompt_id": "analyst_v1",
        "prompt_version": "1.0",
        "context_builder_version": "context-builder-v1",
        "input_context_hash": "fixture-input-context-hash",
        "status": AttemptStatus.SUCCEEDED,
        "failure_category": None,
        "failure_detail": None,
        "provider_request_id": None,
        "token_usage_prompt": None,
        "token_usage_completion": None,
        "latency_ms": None,
        "analyst_output_id": None,
        "verification_id": None,
        "is_synthetic": True,
        "provenance": make_provenance(),
        "created_at": FIXTURE_TIME,
        "disclosure": ANALYST_DISCLOSURE_TEXT,
        "checksum": _PLACEHOLDER_CHECKSUM,
    }
    defaults.update(overrides)
    return GenerationAttempt(**defaults)


def make_analyst_output(**overrides: Any) -> AnalystOutput:
    defaults: dict[str, Any] = {
        "output_id": uuid4(),
        "schema_version": "1.0",
        "human_review_packet_id": uuid4(),
        "attempt_id": uuid4(),
        "segments": (),
        "should_abstain": False,
        "abstention_reason_codes": (),
        "uncertainty_lower": None,
        "uncertainty_upper": None,
        "provider_id": "deterministic",
        "provider_adapter_version": "deterministic-provider-v1",
        "provider_model_id": "deterministic-template-v1",
        "prompt_id": "analyst_v1",
        "prompt_version": "1.0",
        "context_builder_version": "context-builder-v1",
        "generator_version": "analyst-agent-v1",
        "input_context_hash": "fixture-input-context-hash",
        "normalized_output_hash": "fixture-normalized-output-hash",
        "finish_reason": "deterministic_complete",
        "token_usage_prompt": None,
        "token_usage_completion": None,
        "token_usage_total": None,
        "latency_ms": None,
        "diagnostic_excerpt": None,
        "is_synthetic": True,
        "provenance": make_provenance(),
        "created_at": FIXTURE_TIME,
        "disclosure": ANALYST_DISCLOSURE_TEXT,
        "checksum": _PLACEHOLDER_CHECKSUM,
    }
    defaults.update(overrides)
    return AnalystOutput(**defaults)


def make_check_result(**overrides: Any) -> VerificationCheckResult:
    defaults: dict[str, Any] = {
        "check_id": VerificationCheckId.SCHEMA_VERSION_SUPPORTED,
        "passed": True,
        "is_deterministically_checkable": True,
        "detail": "fixture check detail",
    }
    defaults.update(overrides)
    return VerificationCheckResult(**defaults)


def make_verification_result(**overrides: Any) -> VerificationResult:
    defaults: dict[str, Any] = {
        "verification_id": uuid4(),
        "analyst_output_id": uuid4(),
        "verifier_id": "grounding_verifier",
        "verifier_version": "grounding-verifier-v1",
        "checks": (),
        "overall_status": VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES,
        "is_synthetic": True,
        "provenance": make_provenance(),
        "created_at": FIXTURE_TIME,
        "disclosure": ANALYST_DISCLOSURE_TEXT,
        "checksum": _PLACEHOLDER_CHECKSUM,
    }
    defaults.update(overrides)
    return VerificationResult(**defaults)


def make_observation(**overrides: Any) -> AnalystEvaluationCaseObservation:
    defaults: dict[str, Any] = {
        "attempt": make_generation_attempt(),
        "output": None,
        "verification": None,
    }
    defaults.update(overrides)
    return AnalystEvaluationCaseObservation(**defaults)


# --- shared fixture builders (reused by more than one test, per I.7) ------


def _groundedness_known_answer_observations() -> list[AnalystEvaluationCaseObservation]:
    """4 citable-kind segments across 2 observations, 3 cited (plan I.7 item
    1): output A has 3 citable segments (2 cited, 1 uncited) plus 1
    UNCERTAINTY_STATEMENT segment (non-citable, must be excluded from the
    denominator); output B has 1 citable segment (cited).

    Hand-computed: citable population = {A-supporting-cited, A-
    contradicting-cited, A-supporting-uncited, B-supporting-cited} = 4.
    Cited (>=1 citation): {A-supporting-cited, A-contradicting-cited,
    B-supporting-cited} = 3. groundedness_rate = 3/4 = 0.75.
    unsupported_segment_rate = 1/4 = 0.25.
    """
    output_a = make_analyst_output(
        segments=(
            make_narrative_segment(
                sequence_index=0,
                segment_kind=AnalystSegmentKind.SUPPORTING_SYNTHESIS,
                cited_citation_ids=(uuid4(),),
            ),
            make_narrative_segment(
                sequence_index=1,
                segment_kind=AnalystSegmentKind.CONTRADICTING_SYNTHESIS,
                cited_citation_ids=(uuid4(),),
            ),
            make_narrative_segment(
                sequence_index=2,
                segment_kind=AnalystSegmentKind.SUPPORTING_SYNTHESIS,
                cited_citation_ids=(),
            ),
            make_narrative_segment(
                sequence_index=3,
                segment_kind=AnalystSegmentKind.UNCERTAINTY_STATEMENT,
                cited_citation_ids=(),
            ),
        )
    )
    output_b = make_analyst_output(
        segments=(
            make_narrative_segment(
                sequence_index=0,
                segment_kind=AnalystSegmentKind.SUPPORTING_SYNTHESIS,
                cited_citation_ids=(uuid4(),),
            ),
        )
    )
    return [make_observation(output=output_a), make_observation(output=output_b)]


def _verifier_pass_fail_observations() -> list[AnalystEvaluationCaseObservation]:
    """2 eligible observations: one ``PASSED`` (hand-built with an
    all-``is_deterministically_checkable=True`` check tuple -- no real
    ``verify()`` call can produce plain ``PASSED``, see module docstring on
    ``verifier_pass_rate``), one ``FAILED``."""
    verification_pass = make_verification_result(
        overall_status=VerificationStatus.PASSED,
        checks=(
            make_check_result(
                check_id=VerificationCheckId.SCHEMA_VERSION_SUPPORTED,
                passed=True,
                is_deterministically_checkable=True,
            ),
            make_check_result(
                check_id=VerificationCheckId.CITATION_EXISTENCE,
                passed=True,
                is_deterministically_checkable=True,
            ),
        ),
    )
    verification_fail = make_verification_result(
        overall_status=VerificationStatus.FAILED,
        checks=(
            make_check_result(
                check_id=VerificationCheckId.CITATION_EXISTENCE,
                passed=False,
                is_deterministically_checkable=True,
            ),
        ),
    )
    return [
        make_observation(verification=verification_pass),
        make_observation(verification=verification_fail),
    ]


# --- 1/2/3: groundedness_rate / unsupported_segment_rate -------------------


def test_groundedness_rate_known_answer() -> None:
    observations = _groundedness_known_answer_observations()
    result = groundedness_rate(observations)
    assert result.value == 0.75
    assert result.undefined_reason is None


def test_groundedness_and_unsupported_segment_rate_zero_denominator() -> None:
    only_non_citable = make_observation(
        output=make_analyst_output(
            segments=(
                make_narrative_segment(segment_kind=AnalystSegmentKind.ABSTENTION_STATEMENT),
            )
        )
    )
    no_output = make_observation(output=None)
    observations = [only_non_citable, no_output]

    groundedness_result = groundedness_rate(observations)
    assert groundedness_result.value is None
    assert groundedness_result.undefined_reason == "no citable-kind segments in this run"

    unsupported_result = unsupported_segment_rate(observations)
    assert unsupported_result.value is None
    assert unsupported_result.undefined_reason == "no citable-kind segments in this run"


def test_unsupported_segment_rate_known_answer_and_complement_of_groundedness() -> None:
    observations = _groundedness_known_answer_observations()
    unsupported_result = unsupported_segment_rate(observations)
    assert unsupported_result.value == 0.25
    assert unsupported_result.undefined_reason is None

    groundedness_result = groundedness_rate(observations)
    assert groundedness_result.value is not None
    assert unsupported_result.value is not None
    # Independently-computed sanity check (both metrics computed their own
    # numerator/denominator directly, never derived from one another) --
    # not a tautological assertion.
    assert groundedness_result.value + unsupported_result.value == 1.0


# --- 4/5/6: verifier_pass_rate / _fail_rate / _limitation_rate -------------


def test_verifier_pass_rate_positive_branch() -> None:
    observations = _verifier_pass_fail_observations()
    result = verifier_pass_rate(observations)
    assert result.value == 0.5
    assert result.undefined_reason is None


def test_verifier_fail_rate_known_answer() -> None:
    observations = _verifier_pass_fail_observations()
    result = verifier_fail_rate(observations)
    assert result.value == 0.5
    assert result.undefined_reason is None


def test_verifier_limitation_rate_three_way_partition_sums_to_one() -> None:
    verification_pass = make_verification_result(
        overall_status=VerificationStatus.PASSED,
        checks=(
            make_check_result(
                check_id=VerificationCheckId.SCHEMA_VERSION_SUPPORTED,
                passed=True,
                is_deterministically_checkable=True,
            ),
        ),
    )
    verification_fail = make_verification_result(
        overall_status=VerificationStatus.FAILED,
        checks=(
            make_check_result(
                check_id=VerificationCheckId.CITATION_EXISTENCE,
                passed=False,
                is_deterministically_checkable=True,
            ),
        ),
    )
    verification_limitation = make_verification_result(
        overall_status=VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES,
        checks=(
            make_check_result(
                check_id=VerificationCheckId.UNSUPPORTED_CLAIM_DETECTION,
                passed=True,
                is_deterministically_checkable=False,
            ),
        ),
    )
    observations = [
        make_observation(verification=verification_pass),
        make_observation(verification=verification_fail),
        make_observation(verification=verification_limitation),
    ]

    pass_result = verifier_pass_rate(observations)
    fail_result = verifier_fail_rate(observations)
    limitation_result = verifier_limitation_rate(observations)

    # 1/3 each, hand-computed over the literal 3-observation fixture above.
    assert pass_result.value == 1 / 3
    assert fail_result.value == 1 / 3
    assert limitation_result.value == 1 / 3
    assert pass_result.value is not None
    assert fail_result.value is not None
    assert limitation_result.value is not None
    total = pass_result.value + fail_result.value + limitation_result.value
    assert total == pytest.approx(1.0)


# --- 9/10: abstention_preservation_rate / uncertainty_preservation_rate ---


def test_abstention_preservation_rate_success_branch() -> None:
    verification_passed = make_verification_result(
        checks=(
            make_check_result(
                check_id=VerificationCheckId.ABSTENTION_PRESERVATION,
                passed=True,
                is_deterministically_checkable=True,
            ),
        ),
    )
    verification_failed = make_verification_result(
        checks=(
            make_check_result(
                check_id=VerificationCheckId.ABSTENTION_PRESERVATION,
                passed=False,
                is_deterministically_checkable=True,
            ),
        ),
    )
    observations = [
        make_observation(verification=verification_passed),
        make_observation(verification=verification_failed),
    ]
    result = abstention_preservation_rate(observations)
    assert result.value == 0.5
    assert result.undefined_reason is None


def test_uncertainty_preservation_rate_failure_branch_is_a_real_defined_zero() -> None:
    verification_1 = make_verification_result(
        checks=(
            make_check_result(
                check_id=VerificationCheckId.UNCERTAINTY_PRESERVATION,
                passed=False,
                is_deterministically_checkable=True,
            ),
        ),
    )
    verification_2 = make_verification_result(
        checks=(
            make_check_result(
                check_id=VerificationCheckId.UNCERTAINTY_PRESERVATION,
                passed=False,
                is_deterministically_checkable=True,
            ),
        ),
    )
    observations = [
        make_observation(verification=verification_1),
        make_observation(verification=verification_2),
    ]
    result = uncertainty_preservation_rate(observations)
    # A real, defined zero -- the population is nonzero, so this is not
    # "undefined."
    assert result.value == 0.0
    assert result.undefined_reason is None


# --- 11/12: shared zero-denominator population across five metrics --------


def test_all_five_shared_population_metrics_are_undefined_with_no_verified_attempts() -> None:
    failed_attempt_1 = make_generation_attempt(
        status=AttemptStatus.FAILED, failure_category=FailureCategory.CREDENTIAL_MISSING
    )
    failed_attempt_2 = make_generation_attempt(
        status=AttemptStatus.FAILED, failure_category=FailureCategory.PROVIDER_TIMEOUT
    )
    observations = [
        make_observation(attempt=failed_attempt_1, output=None, verification=None),
        make_observation(attempt=failed_attempt_2, output=None, verification=None),
    ]

    expected_reason = "no successful generation attempts in this run"
    for metric_function in (
        verifier_pass_rate,
        verifier_fail_rate,
        verifier_limitation_rate,
        abstention_preservation_rate,
        uncertainty_preservation_rate,
    ):
        result = metric_function(observations)
        assert result.value is None, metric_function.__name__
        assert result.undefined_reason == expected_reason, metric_function.__name__


# --- 13/14/15/19: generation_latency_ms_mean / _median / _p95 -------------


def test_generation_latency_metrics_single_value() -> None:
    observation = make_observation(attempt=make_generation_attempt(latency_ms=100))
    observations = [observation]
    assert generation_latency_ms_mean(observations).value == 100.0
    assert generation_latency_ms_median(observations).value == 100.0
    assert generation_latency_ms_p95(observations).value == 100.0


def test_generation_latency_metrics_multiple_values() -> None:
    observations = [
        make_observation(attempt=make_generation_attempt(latency_ms=value))
        for value in (10, 20, 30, 40)
    ]
    # mean = (10+20+30+40)/4 = 25.0
    assert generation_latency_ms_mean(observations).value == 25.0
    # median (stdlib even-count average of the two middle values 20, 30) = 25.0
    assert generation_latency_ms_median(observations).value == 25.0
    # p95 nearest-rank: n=4, index=max(0, min(3, ceil(0.95*4)-1))
    #                        =max(0, min(3, ceil(3.8)-1))=max(0, min(3,3))=3
    # sorted_values[3] == 40.0 -- the population max, a documented property
    # of nearest-rank p95 at small n, not a bug.
    assert generation_latency_ms_p95(observations).value == 40.0


def test_generation_latency_metrics_missing_data() -> None:
    observations = [make_observation(), make_observation()]
    expected_reason = "no attempts recorded latency"
    assert generation_latency_ms_mean(observations).undefined_reason == expected_reason
    assert generation_latency_ms_median(observations).undefined_reason == expected_reason
    assert generation_latency_ms_p95(observations).undefined_reason == expected_reason
    assert generation_latency_ms_mean(observations).value is None
    assert generation_latency_ms_median(observations).value is None
    assert generation_latency_ms_p95(observations).value is None


def test_failed_attempt_is_eligible_for_latency() -> None:
    """Failed-attempt eligibility, positive branch (contrast with test
    ``test_failed_attempt_eligibility_contrast_latency_vs_token_usage``
    below): a FAILED attempt with a populated ``latency_ms`` counts toward
    ``generation_latency_ms_*``'s population -- not excluded."""
    failed_observation = make_observation(
        attempt=make_generation_attempt(
            status=AttemptStatus.FAILED,
            failure_category=FailureCategory.PROVIDER_TIMEOUT,
            latency_ms=250,
        )
    )
    observations = [failed_observation]
    assert generation_latency_ms_mean(observations).value == 250.0
    assert generation_latency_ms_median(observations).value == 250.0
    assert generation_latency_ms_p95(observations).value == 250.0


# --- 16/17/18: token_usage_total_mean / _median / _p95 --------------------


def test_token_usage_metrics_two_source_fallback() -> None:
    sum_path_observation = make_observation(
        attempt=make_generation_attempt(token_usage_prompt=100, token_usage_completion=50),
        output=None,
    )
    fallback_path_observation = make_observation(
        attempt=make_generation_attempt(
            status=AttemptStatus.SUCCEEDED, token_usage_prompt=None, token_usage_completion=None
        ),
        output=make_analyst_output(token_usage_total=200),
    )
    observations = [sum_path_observation, fallback_path_observation]

    # values = [100+50, 200] = [150, 200]
    # mean = (150+200)/2 = 175.0
    assert token_usage_total_mean(observations).value == 175.0
    # median (stdlib even-count average of 150, 200) = 175.0
    assert token_usage_total_median(observations).value == 175.0
    # p95 nearest-rank: n=2, index=max(0, min(1, ceil(0.95*2)-1))
    #                        =max(0, min(1, ceil(1.9)-1))=max(0, min(1,1))=1
    # sorted_values[1] == 200.0
    assert token_usage_total_p95(observations).value == 200.0


def test_token_usage_metrics_missing_data() -> None:
    no_token_observation = make_observation(attempt=make_generation_attempt(), output=None)
    failed_no_token_observation = make_observation(
        attempt=make_generation_attempt(
            status=AttemptStatus.FAILED, failure_category=FailureCategory.CONTEXT_BUDGET_EXCEEDED
        ),
        output=None,
    )
    observations = [no_token_observation, failed_no_token_observation]
    expected_reason = "no attempts recorded token usage"
    assert token_usage_total_mean(observations).undefined_reason == expected_reason
    assert token_usage_total_median(observations).undefined_reason == expected_reason
    assert token_usage_total_p95(observations).undefined_reason == expected_reason
    assert token_usage_total_mean(observations).value is None
    assert token_usage_total_median(observations).value is None
    assert token_usage_total_p95(observations).value is None


# --- 18a: zero-segment AnalystOutput ---------------------------------------


def test_zero_segment_output_contributes_nothing_to_groundedness_population() -> None:
    zero_segment_observation = make_observation(output=make_analyst_output(segments=()))
    baseline_observations = _groundedness_known_answer_observations()
    observations = [*baseline_observations, zero_segment_observation]

    result = groundedness_rate(observations)
    baseline_result = groundedness_rate(baseline_observations)
    # Literal value unchanged from test 1's fixture (0.75) ...
    assert result.value == 0.75
    # ... and equal to a second, independent call over the baseline fixture
    # alone -- a secondary confirmation, not the only assertion in this test.
    assert result == baseline_result

    unsupported_result = unsupported_segment_rate(observations)
    assert unsupported_result.value == 0.25


# --- 19: failed-attempt eligibility contrast (latency vs. token usage) ----


def test_failed_attempt_eligibility_contrast_latency_vs_token_usage() -> None:
    failed_observation = make_observation(
        attempt=make_generation_attempt(
            status=AttemptStatus.FAILED,
            failure_category=FailureCategory.PROVIDER_TIMEOUT,
            latency_ms=300,
        ),
        output=None,
    )
    observations = [failed_observation]

    # Counted toward latency's population ...
    assert generation_latency_ms_mean(observations).value == 300.0
    # ... but excluded (not zeroed) from every token metric.
    assert token_usage_total_mean(observations).value is None
    assert (
        token_usage_total_mean(observations).undefined_reason
        == "no attempts recorded token usage"
    )
    assert token_usage_total_median(observations).value is None
    assert token_usage_total_p95(observations).value is None


# --- 20: provider-neutral equivalence --------------------------------------


def test_provider_neutral_equivalence_across_all_thirteen_metrics() -> None:
    citation_id = uuid4()
    segment_cited = make_narrative_segment(
        sequence_index=0,
        segment_kind=AnalystSegmentKind.SUPPORTING_SYNTHESIS,
        cited_citation_ids=(citation_id,),
    )
    segment_uncited = make_narrative_segment(
        sequence_index=1,
        segment_kind=AnalystSegmentKind.CONTRADICTING_SYNTHESIS,
        cited_citation_ids=(),
    )
    check_abstention = make_check_result(
        check_id=VerificationCheckId.ABSTENTION_PRESERVATION,
        passed=True,
        is_deterministically_checkable=True,
    )
    check_uncertainty = make_check_result(
        check_id=VerificationCheckId.UNCERTAINTY_PRESERVATION,
        passed=False,
        is_deterministically_checkable=True,
    )

    def build_variant(
        provider_id: str, provider_adapter_version: str, provider_model_id: str
    ) -> list[AnalystEvaluationCaseObservation]:
        output = make_analyst_output(
            segments=(segment_cited, segment_uncited),
            provider_id=provider_id,
            provider_adapter_version=provider_adapter_version,
            provider_model_id=provider_model_id,
        )
        attempt = make_generation_attempt(
            provider_id=provider_id,
            provider_adapter_version=provider_adapter_version,
            provider_model_id=provider_model_id,
            latency_ms=150,
            token_usage_prompt=80,
            token_usage_completion=40,
        )
        verification = make_verification_result(
            overall_status=VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES,
            checks=(check_abstention, check_uncertainty),
        )
        return [
            AnalystEvaluationCaseObservation(
                attempt=attempt, output=output, verification=verification
            )
        ]

    deterministic_observations = build_variant(
        "deterministic", "deterministic-provider-v1", "deterministic-template-v1"
    )
    anthropic_observations = build_variant(
        "anthropic", "anthropic-provider-v1", "claude-fixture-model"
    )

    metric_functions = (
        groundedness_rate,
        unsupported_segment_rate,
        verifier_pass_rate,
        verifier_fail_rate,
        verifier_limitation_rate,
        abstention_preservation_rate,
        uncertainty_preservation_rate,
        generation_latency_ms_mean,
        generation_latency_ms_median,
        generation_latency_ms_p95,
        token_usage_total_mean,
        token_usage_total_median,
        token_usage_total_p95,
    )
    for metric_function in metric_functions:
        assert metric_function(deterministic_observations) == metric_function(
            anthropic_observations
        ), metric_function.__name__


# --- 21: ordering independence ---------------------------------------------


def test_ordering_independence() -> None:
    groundedness_observations = _groundedness_known_answer_observations()
    assert groundedness_rate(groundedness_observations) == groundedness_rate(
        list(reversed(groundedness_observations))
    )

    verifier_observations = _verifier_pass_fail_observations()
    assert verifier_pass_rate(verifier_observations) == verifier_pass_rate(
        list(reversed(verifier_observations))
    )

    latency_observations = [
        make_observation(attempt=make_generation_attempt(latency_ms=value))
        for value in (10, 20, 30, 40)
    ]
    assert generation_latency_ms_median(latency_observations) == generation_latency_ms_median(
        list(reversed(latency_observations))
    )


# --- 25: retrieval-truth isolation -----------------------------------------


def test_metrics_module_never_references_retrieval_evaluation() -> None:
    """Mirrors ``test_isolation.py``'s AST-based technique for ``cases.py``:
    scans ``metrics.py``'s actual *imports* (not incidental prose -- this
    module's own docstring legitimately discusses the sibling
    ``app.retrieval_evaluation.metrics`` package by name, which is not an
    import and not a leak) for any ``retrieval_evaluation`` module, and
    scans the source for a literal ``RetrievalGroundTruthLabel`` reference,
    which never legitimately appears here at all."""
    source = inspect.getsource(metrics_module)
    assert "RetrievalGroundTruthLabel" not in source

    tree = ast.parse(source)
    imported_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported_names.add(node.module)
    assert not any("retrieval_evaluation" in name for name in imported_names)
