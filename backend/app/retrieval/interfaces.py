"""The ``Retriever`` protocol (ADR-0013, Task 5A-3) -- fulfills the
reservation ADR-0003 made for ``backend/app/retrieval/interfaces.py`` before
this package existed.

Model-independent by design: a future phase could add a Postgres full-text,
embeddings, vector-search, or hybrid retriever behind this exact same
Protocol without touching either application service in
``app.services.retrieval`` -- none of those are implemented or decided now.

The async/I/O boundary lives at this Protocol's ``retrieve`` method. The
sole Phase 5A implementation, ``LexicalRetriever`` (``app.retrieval.lexical``),
composes I/O (candidate fetch, document-stance lookup) with the pure BM25
scoring/ranking functions in that same module -- mirroring this codebase's
established repository-Protocol-plus-pure-domain-module split
(e.g. ``services/evaluation.py``'s ``RunBenchmark`` composing repositories
with the pure ``BenchmarkRunner``).
"""

from dataclasses import dataclass
from typing import Protocol

from app.retrieval.query import RetrievalQuery
from app.schemas.enums import RetrievalWarning
from app.schemas.retrieval import RankedEvidenceItem


@dataclass(frozen=True)
class RetrievalResult:
    """The transient, in-process output of one ``Retriever.retrieve`` call.

    Not a persisted type -- ``RetrieveEvidenceForScenario`` (the
    non-persisting query service) returns this directly;
    ``CreateEvidenceBundleForScenario`` (the state-changing command service)
    uses it to construct the persisted ``RetrievalRun``/``EvidenceBundle``
    aggregate, but this type itself is never written to a repository.
    """

    query: RetrievalQuery
    items: list[RankedEvidenceItem]
    warnings: list[RetrievalWarning]
    missing_evidence_indicators: bool


class Retriever(Protocol):
    """Fulfills the ADR-0003 reservation. ``retriever_name``/
    ``retriever_version`` are plain attributes (not methods) identifying the
    concrete retriever implementation, persisted verbatim onto
    ``RetrievalConfiguration.retriever_name``/``retriever_version``
    (Task 5A-2B) by the caller."""

    retriever_name: str
    retriever_version: str

    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult: ...
