"""Retrieval-evaluation metric functions (ADR-0013, Task 5A-5, plan section
K).

Implements exactly the ten metrics section K names -- Recall@K, Precision@K,
MRR, nDCG, relevant-evidence coverage, contradicting-evidence recall,
citation precision, citation recall, unsupported-claim count,
evidence-source diversity (count + entropy) -- plus retrieval latency
(best-effort, explicitly non-reproducible, never treated as a correctness
metric). No other metric is added.

Every function returns ``app.evaluation.metrics.MetricValue`` -- reused
directly rather than redefined, since it is already the exact XOR
``value``/``undefined_reason`` convention this module mirrors, and importing
it introduces no ``app.services``/``app.repositories`` dependency (it is a
pure, zero-I/O type in ``app.evaluation``). A metric reports
``MetricValue(value=None, undefined_reason=...)`` for a mathematically
undefined case (e.g. no ground-truth-relevant labels for a scenario, or an
empty retrieved-items list for a fixed-denominator metric like Precision@K)
-- never a fabricated ``0.0``. Where a metric's mathematical definition
already assigns a genuine ``0.0`` for "nothing relevant retrieved" (Recall@K,
MRR, relevant-evidence coverage, contradicting-evidence recall), that ``0.0``
is a real computed value, not "cannot be computed" -- only reported as
undefined when the denominator itself is zero (no relevant/contradicting
ground truth exists for the scenario at all).
"""

import math
from collections import Counter
from uuid import UUID

from app.evaluation.metrics import MetricValue
from app.schemas.claims import AnalysisClaim

DEFAULT_K_VALUES: tuple[int, ...] = (5, 10)
DEFAULT_NDCG_K: int = 10


def _defined(value: float) -> MetricValue:
    return MetricValue(value=value)


def _undefined(reason: str) -> MetricValue:
    return MetricValue(value=None, undefined_reason=reason)


def recall_at_k(retrieved_ids_ordered: list[UUID], relevant_ids: set[UUID], k: int) -> MetricValue:
    if not relevant_ids:
        return _undefined("no relevant ground-truth labels for this scenario")
    top_k = retrieved_ids_ordered[:k]
    hits = sum(1 for chunk_id in top_k if chunk_id in relevant_ids)
    return _defined(hits / len(relevant_ids))


def precision_at_k(
    retrieved_ids_ordered: list[UUID], relevant_ids: set[UUID], k: int
) -> MetricValue:
    if not retrieved_ids_ordered:
        return _undefined("no retrieved items")
    top_k = retrieved_ids_ordered[:k]
    hits = sum(1 for chunk_id in top_k if chunk_id in relevant_ids)
    return _defined(hits / k)


def mean_reciprocal_rank(
    retrieved_ids_ordered: list[UUID], relevant_ids: set[UUID]
) -> MetricValue:
    if not relevant_ids:
        return _undefined("no relevant ground-truth labels for this scenario")
    for rank, chunk_id in enumerate(retrieved_ids_ordered, start=1):
        if chunk_id in relevant_ids:
            return _defined(1.0 / rank)
    return _defined(0.0)


def ndcg_at_k(retrieved_ids_ordered: list[UUID], relevant_ids: set[UUID], k: int) -> MetricValue:
    if not relevant_ids:
        return _undefined("no relevant ground-truth labels for this scenario")
    top_k = retrieved_ids_ordered[:k]
    dcg = sum(
        1.0 / math.log2(position + 2)
        for position, chunk_id in enumerate(top_k)
        if chunk_id in relevant_ids
    )
    ideal_hit_count = min(len(relevant_ids), k)
    idcg = sum(1.0 / math.log2(position + 2) for position in range(ideal_hit_count))
    if idcg == 0:
        return _undefined("ideal DCG is zero")
    return _defined(dcg / idcg)


def relevant_evidence_coverage(retrieved_ids: set[UUID], relevant_ids: set[UUID]) -> MetricValue:
    if not relevant_ids:
        return _undefined("no relevant ground-truth labels for this scenario")
    hits = len(retrieved_ids & relevant_ids)
    return _defined(hits / len(relevant_ids))


def contradicting_evidence_recall(
    retrieved_ids: set[UUID], contradicting_ids: set[UUID]
) -> MetricValue:
    if not contradicting_ids:
        return _undefined("no contradicting ground-truth labels for this scenario")
    hits = len(retrieved_ids & contradicting_ids)
    return _defined(hits / len(contradicting_ids))


def citation_precision(cited_chunk_ids: set[UUID], relevant_ids: set[UUID]) -> MetricValue:
    if not cited_chunk_ids:
        return _undefined("no citations available for this scenario")
    hits = len(cited_chunk_ids & relevant_ids)
    return _defined(hits / len(cited_chunk_ids))


def citation_recall(cited_chunk_ids: set[UUID], relevant_ids: set[UUID]) -> MetricValue:
    if not relevant_ids:
        return _undefined("no relevant ground-truth labels for this scenario")
    hits = len(cited_chunk_ids & relevant_ids)
    return _defined(hits / len(relevant_ids))


def unsupported_claim_count(claims: list[AnalysisClaim]) -> MetricValue:
    """Always defined -- a count of zero is a genuine, computed answer, not
    an undefined case."""
    return _defined(float(sum(1 for claim in claims if not claim.has_sufficient_support)))


def evidence_source_diversity_count(source_categories: list[str]) -> MetricValue:
    """Always defined -- zero distinct sources (an empty retrieval) is a
    genuine, computed answer, not an undefined case."""
    return _defined(float(len(set(source_categories))))


def evidence_source_diversity_entropy(source_categories: list[str]) -> MetricValue:
    if not source_categories:
        return _undefined("no retrieved items to compute source diversity over")
    counts = Counter(source_categories)
    total = len(source_categories)
    entropy = -sum(
        (count / total) * math.log2(count / total) for count in counts.values()
    )
    return _defined(entropy)


def retrieval_latency(latency_ms: float | None) -> MetricValue:
    """Best-effort, environment-dependent wall-clock latency -- explicitly
    excluded from any reproducibility/correctness assertion (plan section K).
    ``None`` means latency was not measured at this call site."""
    if latency_ms is None:
        return _undefined("latency not measured")
    return _defined(latency_ms)
