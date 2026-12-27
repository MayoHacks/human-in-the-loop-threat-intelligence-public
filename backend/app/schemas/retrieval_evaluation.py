"""Retrieval-evaluation ground truth and evaluation results (ADR-0013,
plan sections K/L/Z).

Deliberately isolated in its own module, never imported by
``app.schemas.evidence_corpus`` -- so nothing in ``EvidenceDocument``'s or
``EvidenceChunk``'s own module can accidentally reference it. The
retriever, query builder, and every retrieval/bundle/claim-construction
service must never read ``RetrievalGroundTruthLabel``; only the Task 5A-5
``RunRetrievalBenchmark`` evaluation-benchmark service may.

``RetrievalGroundTruthLabel`` is a **pure schema** -- Task 5A-1 defined it
with no persistence attached; Task 5A-5 adds its persistence layer
(``app.db.retrieval_evaluation_models.retrieval_ground_truth_labels``,
``app.repositories.retrieval_interfaces.RetrievalGroundTruthRepository``)
without redefining this type.

``RetrievalEvaluationResult`` is Task 5A-5's own new domain contract -- one
flattened, checksum-free (Decision 5, plan section L) row per ``(run_id,
scenario_id, metric_name)`` produced by one ``RunRetrievalBenchmark``
invocation. ``run_id`` is a plain grouping identifier minted fresh by that
service call -- it deliberately carries no foreign key to
``retrieval_runs``: per plan section M's 2026-08-06 data-flow clarification,
``RunRetrievalBenchmark`` calls the non-persisting ``RetrieveEvidenceForScenario``
(never ``CreateEvidenceBundleForScenario``), so no ``retrieval_runs`` row
exists for it to reference (``RetrievalResult``, that query's transient
return value, carries no ``retrieval_run_id`` field at all -- see
``app.retrieval.interfaces.RetrievalResult``). ``metric_value``/
``undefined_reason`` mirror ``app.evaluation.metrics.MetricValue``'s
XOR-undefined-reason convention, flattened onto this row (never a nested
``MetricValue`` object, since this needs its own id/provenance/created_at a
bare ``MetricValue`` does not carry).
"""

import math
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import RetrievalRelevanceLabel
from app.schemas.provenance import Provenance
from app.schemas.validators import SafeText, UtcDatetime

# Fixed disclosure constant, mirroring EVIDENCE_BUNDLE_DISCLOSURE_TEXT/
# EXPLANATION_DISCLOSURE_TEXT/HUMAN_REVIEW_PACKET_DISCLOSURE_TEXT's identical
# role: identical across every result, so it carries no independent
# tamper-detection value -- consistent with Decision 5's checksum-free
# design for this aggregate.
RETRIEVAL_EVALUATION_DISCLOSURE_TEXT = (
    "Synthetic benchmark environment only. This retrieval-evaluation result was computed "
    "against a fictional, generator-produced evidence corpus and hand-registered synthetic "
    "ground-truth labels; it does not establish real-world or military predictive validity "
    "and authorizes no operational or autonomous action. See ADR-0013."
)


class RetrievalGroundTruthLabel(BaseModel):
    """Evaluation-only retrieval-relevance ground truth for one evidence
    chunk within one scenario."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label_id: UUID
    scenario_id: UUID
    evidence_chunk_id: UUID
    relevance_label: RetrievalRelevanceLabel
    rationale: SafeText
    is_synthetic: Literal[True] = True
    provenance: Provenance


class RetrievalEvaluationResult(BaseModel):
    """One named metric's value for one scenario within one
    ``RunRetrievalBenchmark`` invocation (plan sections K/L/R, Task 5A-5).

    ``metric_name`` is one of the fixed, versioned metric-name strings
    ``app.retrieval_evaluation.metrics`` produces (e.g. ``"recall_at_5"``,
    ``"mrr"``, ``"retrieval_latency_ms"``) -- never a caller-supplied or
    free-form string. Exactly one of ``metric_value``/``undefined_reason`` is
    set, enforced below -- mirrors ``MetricValue``'s XOR convention exactly,
    never a fabricated ``0.0`` for a mathematically undefined case.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    result_id: UUID
    run_id: UUID
    scenario_id: UUID
    metric_name: str
    metric_value: float | None
    undefined_reason: str | None = None
    is_synthetic: Literal[True] = True
    provenance: Provenance
    created_at: UtcDatetime
    disclosure: str = Field(min_length=1)

    @model_validator(mode="after")
    def _check_value_xor_undefined_reason(self) -> Self:
        if self.metric_value is None and not self.undefined_reason:
            raise ValueError(
                "undefined_reason must be a non-empty string when metric_value is None"
            )
        if self.metric_value is not None and self.undefined_reason is not None:
            raise ValueError("undefined_reason must be None when metric_value is not None")
        return self

    @model_validator(mode="after")
    def _check_value_finite(self) -> Self:
        if self.metric_value is not None and not math.isfinite(self.metric_value):
            raise ValueError("metric_value must be finite (not inf/-inf/nan)")
        return self
