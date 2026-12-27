"""Phase 5A retrieval-evaluation-result API v1 DTOs (ADR-0013, Task 5A-5).

Read-only: no request DTO -- results are produced out-of-band via
``run_retrieval_benchmark.py``/``RunRetrievalBenchmark``, never via HTTP
(decision W.5 -- there is no bounded POST retrieval/benchmark-trigger
endpoint anywhere in this API). ``disclosure`` is mandatory and non-empty,
carrying ``RETRIEVAL_EVALUATION_DISCLOSURE_TEXT``.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class RetrievalEvaluationResultResponse(BaseModel):
    """Response-side mirror of one stored ``RetrievalEvaluationResult`` row.
    Never carries a ``RetrievalGroundTruthLabel`` field (layer 5/5 of the
    evaluation-truth isolation guarantee, plan section K) -- only the
    already-computed metric value/undefined-reason pair, never the
    ground-truth relevance labels/rationale that produced it."""

    model_config = ConfigDict(frozen=True)

    result_id: UUID
    run_id: UUID
    scenario_id: UUID
    metric_name: str
    metric_value: float | None
    undefined_reason: str | None
    is_synthetic: bool
    created_at: datetime
    disclosure: str = Field(min_length=1)
    provenance: dict[str, object]
