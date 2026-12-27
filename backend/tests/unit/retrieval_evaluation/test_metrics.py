"""Hand-computed fixture tests for every metric in
``app.retrieval_evaluation.metrics`` (ADR-0013, Task 5A-5, plan section K/S).

Every expected value below is computed independently, by hand, against each
metric's own mathematical definition -- never by calling the production
function under test to produce its own expected value. Also asserts the
typed empty-query/no-matching-evidence undefined-case behavior (never a
fabricated ``0.0``) named explicitly in plan section S.
"""

import math
from uuid import uuid4

from app.evaluation.metrics import MetricValue
from app.retrieval_evaluation import metrics
from tests.unit.schemas.factories import make_analysis_claim

_CHUNK_A = uuid4()
_CHUNK_B = uuid4()
_CHUNK_C = uuid4()


def test_recall_at_k_hand_computed() -> None:
    relevant_ids = {_CHUNK_A}
    retrieved = [_CHUNK_A, _CHUNK_C, _CHUNK_B]
    # 1 of 1 relevant chunk retrieved within top 5 -> recall = 1/1 = 1.0.
    assert metrics.recall_at_k(retrieved, relevant_ids, k=5) == MetricValue(value=1.0)


def test_recall_at_k_partial_hand_computed() -> None:
    relevant_ids = {_CHUNK_A, _CHUNK_B}
    retrieved = [_CHUNK_C, _CHUNK_A]
    # 1 of 2 relevant chunks retrieved -> recall = 1/2 = 0.5.
    assert metrics.recall_at_k(retrieved, relevant_ids, k=5) == MetricValue(value=0.5)


def test_recall_at_k_undefined_when_no_relevant_labels() -> None:
    result = metrics.recall_at_k([_CHUNK_A], set(), k=5)
    assert result.value is None
    assert result.undefined_reason


def test_precision_at_k_hand_computed() -> None:
    relevant_ids = {_CHUNK_A}
    retrieved = [_CHUNK_A, _CHUNK_C, _CHUNK_B]
    # 1 relevant hit among the top 5 (divisor is k, mirroring Phase 4A's own
    # precision_at_k convention) -> precision = 1/5 = 0.2.
    assert metrics.precision_at_k(retrieved, relevant_ids, k=5) == MetricValue(value=0.2)


def test_precision_at_k_undefined_on_empty_retrieved_items() -> None:
    """The empty-query/no-retrieved-items behavior named in plan section S:
    metrics report ``MetricValue(value=None, undefined_reason=...)`` rather
    than fabricating ``0.0``."""
    result = metrics.precision_at_k([], {_CHUNK_A}, k=5)
    assert result == MetricValue(value=None, undefined_reason=result.undefined_reason)
    assert result.value is None
    assert result.undefined_reason


def test_mean_reciprocal_rank_hand_computed() -> None:
    relevant_ids = {_CHUNK_A}
    retrieved = [_CHUNK_C, _CHUNK_A, _CHUNK_B]
    # First relevant chunk found at rank position 2 -> reciprocal rank = 1/2.
    assert metrics.mean_reciprocal_rank(retrieved, relevant_ids) == MetricValue(value=0.5)


def test_mean_reciprocal_rank_zero_when_nothing_relevant_retrieved() -> None:
    # A genuine, computed 0.0 -- ground truth exists, but nothing relevant
    # was retrieved -- distinct from the "no ground truth at all" undefined
    # case below.
    result = metrics.mean_reciprocal_rank([_CHUNK_C], {_CHUNK_A})
    assert result == MetricValue(value=0.0)


def test_mean_reciprocal_rank_undefined_when_no_relevant_labels() -> None:
    result = metrics.mean_reciprocal_rank([_CHUNK_A], set())
    assert result.value is None
    assert result.undefined_reason


def test_ndcg_at_k_hand_computed() -> None:
    relevant_ids = {_CHUNK_A, _CHUNK_B}
    retrieved = [_CHUNK_C, _CHUNK_A, _CHUNK_B]
    # DCG: hit at position 1 (0-indexed) -> 1/log2(3); hit at position 2 ->
    # 1/log2(4). IDCG (2 relevant, k=10): 1/log2(2) + 1/log2(3).
    expected_dcg = 1.0 / math.log2(3) + 1.0 / math.log2(4)
    expected_idcg = 1.0 / math.log2(2) + 1.0 / math.log2(3)
    expected = expected_dcg / expected_idcg
    result = metrics.ndcg_at_k(retrieved, relevant_ids, k=10)
    assert result.value is not None
    assert math.isclose(result.value, expected, rel_tol=1e-9)


def test_ndcg_at_k_undefined_when_no_relevant_labels() -> None:
    result = metrics.ndcg_at_k([_CHUNK_A], set(), k=10)
    assert result.value is None
    assert result.undefined_reason


def test_relevant_evidence_coverage_hand_computed() -> None:
    relevant_ids = {_CHUNK_A, _CHUNK_B}
    retrieved_ids = {_CHUNK_A, _CHUNK_C}
    # 1 of 2 relevant chunks appear anywhere in the retrieved set -> 0.5.
    assert metrics.relevant_evidence_coverage(retrieved_ids, relevant_ids) == MetricValue(
        value=0.5
    )


def test_relevant_evidence_coverage_undefined_when_no_relevant_labels() -> None:
    result = metrics.relevant_evidence_coverage({_CHUNK_A}, set())
    assert result.value is None
    assert result.undefined_reason


def test_contradicting_evidence_recall_hand_computed() -> None:
    contradicting_ids = {_CHUNK_B}
    retrieved_ids = {_CHUNK_A, _CHUNK_B}
    assert metrics.contradicting_evidence_recall(retrieved_ids, contradicting_ids) == MetricValue(
        value=1.0
    )


def test_contradicting_evidence_recall_undefined_when_no_contradicting_labels() -> None:
    result = metrics.contradicting_evidence_recall({_CHUNK_A}, set())
    assert result.value is None
    assert result.undefined_reason


def test_citation_precision_hand_computed() -> None:
    relevant_ids = {_CHUNK_A}
    cited_ids = {_CHUNK_A, _CHUNK_C}
    # 1 of 2 cited chunks is relevant -> 0.5.
    assert metrics.citation_precision(cited_ids, relevant_ids) == MetricValue(value=0.5)


def test_citation_precision_undefined_when_no_citations() -> None:
    result = metrics.citation_precision(set(), {_CHUNK_A})
    assert result.value is None
    assert result.undefined_reason


def test_citation_recall_hand_computed() -> None:
    relevant_ids = {_CHUNK_A, _CHUNK_B}
    cited_ids = {_CHUNK_A}
    assert metrics.citation_recall(cited_ids, relevant_ids) == MetricValue(value=0.5)


def test_citation_recall_undefined_when_no_relevant_labels() -> None:
    result = metrics.citation_recall({_CHUNK_A}, set())
    assert result.value is None
    assert result.undefined_reason


def test_unsupported_claim_count_hand_computed() -> None:
    claims = [
        make_analysis_claim(has_sufficient_support=True, insufficient_support_reason=None),
        make_analysis_claim(
            has_sufficient_support=False,
            insufficient_support_reason="fixture: not enough evidence",
            supporting_citation_ids=[],
        ),
    ]
    assert metrics.unsupported_claim_count(claims) == MetricValue(value=1.0)


def test_unsupported_claim_count_zero_is_defined_not_undefined() -> None:
    """A zero count is a genuine computed answer, never fabricated -- and
    never reported as undefined."""
    assert metrics.unsupported_claim_count([]) == MetricValue(value=0.0)


def test_evidence_source_diversity_count_hand_computed() -> None:
    categories = ["field_sensor_network", "liaison_reporting", "field_sensor_network"]
    assert metrics.evidence_source_diversity_count(categories) == MetricValue(value=2.0)


def test_evidence_source_diversity_count_zero_is_defined_not_undefined() -> None:
    assert metrics.evidence_source_diversity_count([]) == MetricValue(value=0.0)


def test_evidence_source_diversity_entropy_hand_computed() -> None:
    categories = ["field_sensor_network", "liaison_reporting", "field_sensor_network"]
    # Shannon entropy, computed independently against the raw formula:
    # -(2/3 * log2(2/3) + 1/3 * log2(1/3)).
    expected = -((2 / 3) * math.log2(2 / 3) + (1 / 3) * math.log2(1 / 3))
    result = metrics.evidence_source_diversity_entropy(categories)
    assert result.value is not None
    assert math.isclose(result.value, expected, rel_tol=1e-9)


def test_evidence_source_diversity_entropy_undefined_when_no_matching_evidence() -> None:
    """The no-matching-evidence behavior named in plan section S."""
    result = metrics.evidence_source_diversity_entropy([])
    assert result.value is None
    assert result.undefined_reason


def test_retrieval_latency_defined_when_measured() -> None:
    assert metrics.retrieval_latency(123.4) == MetricValue(value=123.4)


def test_retrieval_latency_undefined_when_not_measured() -> None:
    result = metrics.retrieval_latency(None)
    assert result.value is None
    assert result.undefined_reason


def test_retrieval_latency_never_asserted_as_a_specific_reproducible_value() -> None:
    """Retrieval latency is explicitly best-effort/non-reproducible (plan
    section K) -- this test only confirms it is present and non-negative
    when measured, never a specific expected value."""
    result = metrics.retrieval_latency(5.0)
    assert result.value is not None
    assert result.value >= 0.0
