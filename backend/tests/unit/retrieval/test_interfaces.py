"""Structural contract test: ``LexicalRetriever`` satisfies the
``Retriever`` Protocol (ADR-0013, Task 5A-3).

``Retriever`` is a plain (not ``@runtime_checkable``) ``Protocol`` --
matching this codebase's existing convention for ``app.scoring.interfaces
.RiskModel``/``app.evaluation.predictor.Predictor`` (neither is
runtime-checkable or isinstance-tested anywhere else in this codebase
either), so this test asserts structural conformance directly (attribute
presence, coroutine-ness of ``retrieve``) rather than introducing a new,
un-precedented ``isinstance``-against-a-Protocol convention."""

import inspect
from typing import Any
from uuid import UUID

from app.retrieval.interfaces import Retriever
from app.retrieval.lexical import LexicalRetriever
from app.schemas.evidence_corpus import EvidenceChunk, EvidenceDocument
from app.schemas.retrieval import RetrievalFilterSpecification


class _StubEvidenceChunks:
    async def add_many(self, chunks: list[EvidenceChunk]) -> None: ...

    async def get(self, evidence_chunk_id: UUID) -> EvidenceChunk:
        raise NotImplementedError

    async def list_for_document(self, evidence_document_id: UUID) -> list[EvidenceChunk]:
        return []

    async def list_candidates(
        self,
        dataset_snapshot_id: UUID,
        scenario_id: UUID,
        filter_specification: RetrievalFilterSpecification,
    ) -> list[EvidenceChunk]:
        return []


class _StubEvidenceDocuments:
    async def add_many(self, documents: list[EvidenceDocument]) -> None: ...

    async def get(self, evidence_document_id: UUID) -> EvidenceDocument:
        raise NotImplementedError

    async def list_for_corpus(self, evidence_corpus_id: UUID) -> list[EvidenceDocument]:
        return []


def test_lexical_retriever_satisfies_the_retriever_protocol() -> None:
    retriever: Any = LexicalRetriever(_StubEvidenceChunks(), _StubEvidenceDocuments())

    assert hasattr(retriever, "retriever_name")
    assert hasattr(retriever, "retriever_version")
    assert isinstance(retriever.retriever_name, str)
    assert isinstance(retriever.retriever_version, str)
    assert inspect.iscoroutinefunction(retriever.retrieve)

    protocol_methods = {
        name for name, value in inspect.getmembers(Retriever) if not name.startswith("_")
    }
    assert protocol_methods <= set(dir(retriever))
