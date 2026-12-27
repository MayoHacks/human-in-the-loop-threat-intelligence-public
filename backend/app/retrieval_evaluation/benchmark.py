"""Pure per-scenario metric orchestration (ADR-0013, Task 5A-5, plan
sections K/M).

``compute_scenario_metrics`` composes ``ground_truth.py``'s joins with
``metrics.py``'s ten metric functions into one flat ``metric_name ->
MetricValue`` map for a single scenario -- the exact shape
``app.services.retrieval_evaluation.RunRetrievalBenchmark`` flattens into
``RetrievalEvaluationResult`` rows, one per map entry. Pure and
deterministic given its inputs (except ``latency_ms``, which is explicitly
non-reproducible/environment-dependent -- see ``metrics.retrieval_latency``).

This module never calls ``RetrieveEvidenceForScenario`` or any repository
itself -- the caller resolves ranked items, ground-truth labels, chunk
source categories, and (optionally) claims/citations first, and passes
already-loaded values in here.
"""

from uuid import UUID

from app.evaluation.metrics import MetricValue
from app.retrieval_evaluation import ground_truth, metrics
from app.schemas.claims import AnalysisClaim, EvidenceCitation
from app.schemas.retrieval import RankedEvidenceItem
from app.schemas.retrieval_evaluation import RetrievalGroundTruthLabel


def compute_scenario_metrics(
    *,
    items: list[RankedEvidenceItem],
    labels: list[RetrievalGroundTruthLabel],
    source_categories_by_chunk: dict[UUID, str],
    claims: list[AnalysisClaim] | None = None,
    citations: list[EvidenceCitation] | None = None,
    latency_ms: float | None = None,
    k_values: tuple[int, ...] = metrics.DEFAULT_K_VALUES,
    ndcg_k: int = metrics.DEFAULT_NDCG_K,
) -> dict[str, MetricValue]:
    """Computes the full named-metric map for one scenario's ranked
    retrieval results against its registered ground-truth labels.

    ``items`` need not be pre-sorted -- this function sorts its own local
    copy by ``rank`` ascending before computing anything, mirroring
    ``recompute_bundle_checksum``'s identical "sort by rank internally"
    convention. ``claims``/``citations`` default to empty lists (citation
    precision/recall/unsupported-claim-count then report against zero
    citations/claims, per each function's own undefined-case handling) --
    ``RunRetrievalBenchmark`` does not inject a claim/citation lookup, per
    plan section M's pinned dependency list (``RetrieveEvidenceForScenario``'s
    own dependencies plus ``RetrievalGroundTruthRepository`` only).
    """
    claims = claims if claims is not None else []
    citations = citations if citations is not None else []

    ordered_items = sorted(items, key=lambda item: item.rank)
    retrieved_ids_ordered = [item.evidence_chunk_id for item in ordered_items]
    retrieved_ids = set(retrieved_ids_ordered)
    relevant_ids = ground_truth.relevant_chunk_ids(labels)
    contradicting_ids = ground_truth.contradicting_chunk_ids(labels)
    cited_chunk_ids = {citation.chunk_id for citation in citations}
    source_categories = [
        source_categories_by_chunk[chunk_id]
        for chunk_id in retrieved_ids_ordered
        if chunk_id in source_categories_by_chunk
    ]

    result: dict[str, MetricValue] = {}
    for k in k_values:
        result[f"recall_at_{k}"] = metrics.recall_at_k(retrieved_ids_ordered, relevant_ids, k)
        result[f"precision_at_{k}"] = metrics.precision_at_k(
            retrieved_ids_ordered, relevant_ids, k
        )
    result["mrr"] = metrics.mean_reciprocal_rank(retrieved_ids_ordered, relevant_ids)
    result[f"ndcg_at_{ndcg_k}"] = metrics.ndcg_at_k(retrieved_ids_ordered, relevant_ids, ndcg_k)
    result["relevant_evidence_coverage"] = metrics.relevant_evidence_coverage(
        retrieved_ids, relevant_ids
    )
    result["contradicting_evidence_recall"] = metrics.contradicting_evidence_recall(
        retrieved_ids, contradicting_ids
    )
    result["citation_precision"] = metrics.citation_precision(cited_chunk_ids, relevant_ids)
    result["citation_recall"] = metrics.citation_recall(cited_chunk_ids, relevant_ids)
    result["unsupported_claim_count"] = metrics.unsupported_claim_count(claims)
    result["evidence_source_diversity_count"] = metrics.evidence_source_diversity_count(
        source_categories
    )
    result["evidence_source_diversity_entropy"] = metrics.evidence_source_diversity_entropy(
        source_categories
    )
    result["retrieval_latency_ms"] = metrics.retrieval_latency(latency_ms)
    return result
