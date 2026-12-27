"""Pure joins between retrieval results and ``RetrievalGroundTruthLabel``
rows (ADR-0013, Task 5A-5, plan section K).

No I/O -- callers (``app.services.retrieval_evaluation.RunRetrievalBenchmark``)
load ``RetrievalGroundTruthLabel`` rows via ``RetrievalGroundTruthRepository``
first and pass the already-loaded list in here.
"""

from uuid import UUID

from app.schemas.enums import RetrievalRelevanceLabel
from app.schemas.retrieval_evaluation import RetrievalGroundTruthLabel


def relevant_chunk_ids(labels: list[RetrievalGroundTruthLabel]) -> set[UUID]:
    """The set of ``evidence_chunk_id``s labeled ``RELEVANT`` for a scenario."""
    return {
        label.evidence_chunk_id
        for label in labels
        if label.relevance_label == RetrievalRelevanceLabel.RELEVANT
    }


def contradicting_chunk_ids(labels: list[RetrievalGroundTruthLabel]) -> set[UUID]:
    """The set of ``evidence_chunk_id``s labeled ``CONTRADICTING`` for a
    scenario."""
    return {
        label.evidence_chunk_id
        for label in labels
        if label.relevance_label == RetrievalRelevanceLabel.CONTRADICTING
    }
