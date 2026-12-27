"""Tests for the pure ``compute_scenario_metrics`` orchestration function
(ADR-0013, Task 5A-5, plan sections K/M) -- composition, not re-derivation
of each metric's own math (see ``test_metrics.py`` for the hand-computed
per-metric fixtures)."""

from uuid import uuid4

from app.retrieval_evaluation.benchmark import compute_scenario_metrics
from app.schemas.enums import EvidentiaryStance, RetrievalRelevanceLabel
from tests.unit.schemas.factories import (
    make_ranked_evidence_item,
    make_retrieval_ground_truth_label,
)

_SCENARIO_ID = uuid4()


def test_compute_scenario_metrics_produces_every_named_metric() -> None:
    chunk_id = uuid4()
    document_id = uuid4()
    items = [
        make_ranked_evidence_item(
            evidence_chunk_id=chunk_id,
            evidence_document_id=document_id,
            rank=0,
            classification=EvidentiaryStance.SUPPORTING,
        )
    ]
    labels = [
        make_retrieval_ground_truth_label(
            scenario_id=_SCENARIO_ID,
            evidence_chunk_id=chunk_id,
            relevance_label=RetrievalRelevanceLabel.RELEVANT,
        )
    ]
    result = compute_scenario_metrics(
        items=items,
        labels=labels,
        source_categories_by_chunk={chunk_id: "field_sensor_network"},
        latency_ms=5.0,
    )

    expected_names = {
        "recall_at_5",
        "recall_at_10",
        "precision_at_5",
        "precision_at_10",
        "mrr",
        "ndcg_at_10",
        "relevant_evidence_coverage",
        "contradicting_evidence_recall",
        "citation_precision",
        "citation_recall",
        "unsupported_claim_count",
        "evidence_source_diversity_count",
        "evidence_source_diversity_entropy",
        "retrieval_latency_ms",
    }
    assert set(result.keys()) == expected_names
    assert result["recall_at_5"].value == 1.0
    assert result["evidence_source_diversity_count"].value == 1.0
    assert result["retrieval_latency_ms"].value == 5.0


def test_compute_scenario_metrics_empty_query_reports_typed_undefined_not_fabricated_zero() -> (
    None
):
    """Empty query -> zero retrieved items -> precision reports
    ``MetricValue(value=None, undefined_reason=...)``, never a fabricated
    ``0.0`` (plan section K/S)."""
    labels = [
        make_retrieval_ground_truth_label(
            scenario_id=_SCENARIO_ID,
            relevance_label=RetrievalRelevanceLabel.RELEVANT,
        )
    ]
    result = compute_scenario_metrics(
        items=[], labels=labels, source_categories_by_chunk={}, latency_ms=None
    )
    assert result["precision_at_5"].value is None
    assert result["precision_at_5"].undefined_reason
    assert result["evidence_source_diversity_entropy"].value is None
    assert result["retrieval_latency_ms"].value is None


def test_compute_scenario_metrics_is_deterministic_given_identical_inputs_excluding_latency() -> (
    None
):
    """Reproducibility: same seed/config -> identical metrics, excluding
    retrieval latency (plan section S)."""
    chunk_id = uuid4()
    items = [
        make_ranked_evidence_item(evidence_chunk_id=chunk_id, rank=0),
        make_ranked_evidence_item(evidence_chunk_id=uuid4(), rank=1),
    ]
    labels = [
        make_retrieval_ground_truth_label(
            scenario_id=_SCENARIO_ID,
            evidence_chunk_id=chunk_id,
            relevance_label=RetrievalRelevanceLabel.RELEVANT,
        )
    ]
    first = compute_scenario_metrics(
        items=items, labels=labels, source_categories_by_chunk={}, latency_ms=1.0
    )
    second = compute_scenario_metrics(
        items=items, labels=labels, source_categories_by_chunk={}, latency_ms=999.0
    )
    for name in first:
        if name == "retrieval_latency_ms":
            continue
        assert first[name] == second[name], name
