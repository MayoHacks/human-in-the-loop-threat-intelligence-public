"""Deterministic, pure, stdlib-only BM25-style lexical ranking (ADR-0013,
Task 5A-3, plan sections D/E), plus the sole Phase 5A ``Retriever``
implementation, ``LexicalRetriever``.

**Fixed BM25 constants (this task's scope resolution #2):** ``k1=1.5``,
``b=0.75`` -- the standard textbook defaults. Deliberately NOT tunable
per-call in this phase (the plan defers any future ``k1``/``b``/stopword
tuning to a later task, and even then only against ``VALIDATION``-split
data -- see this module's and the query builder's docstrings). Bundled into
a frozen ``RankingConfig`` and versioned as ``RANKING_CONFIG_VERSION``; any
future change to these constants requires bumping that version.

**IDF formula (hand-verify against ``backend/tests/fixtures/retrieval
/bm25_fixtures.py``):** ``idf(term) = ln(1 + (N - df + 0.5) / (df + 0.5))``
where ``N`` is the filtered candidate-corpus size and ``df`` is the number
of candidate documents containing ``term`` at least once. This is the
"+1" Robertson-Sparck-Jones variant (the same one used by, e.g.,
Elasticsearch's default BM25 similarity) rather than the classic formula,
specifically because it is always non-negative -- satisfying this task's
finite/non-negative-score requirement without a separate clamp.

**Zero-score exclusion (a deliberate, documented ranking rule):** after
scoring, any candidate whose BM25 score is exactly ``0.0`` (no query term
appears in it at all, or the query is empty) is dropped from the final
ranked ``items`` entirely, not merely deprioritized -- matching plan
section K's literal "no matching evidence -> zero items" requirement. If
every candidate is excluded this way, ``items`` is empty and
``RetrievalWarning.NO_MATCHING_EVIDENCE`` is set.

**Pure vs. I/O-composing split:** every function in this module up to and
including ``rank_chunks`` is pure (no repository/session access, no
``async``); ``LexicalRetriever.retrieve`` is the sole ``async``, I/O-
composing entry point, mirroring this codebase's established repository-
Protocol-plus-pure-domain-module split.

**Why ``LexicalRetriever`` also needs an ``EvidenceDocumentRepository``
(a deliberate, documented deviation from section E's literal "constructed
with an injected ``EvidenceChunkRepository``" phrasing):** ``RankedEvidenceItem
.classification`` (plan section G) must reflect the cited evidence's
authored ``EvidentiaryStance`` -- but ``EvidenceChunk`` (Task 5A-1's schema)
carries no ``evidentiary_stance`` field of its own; only its owning
``EvidenceDocument`` does. There is no way to populate ``classification``
correctly from ``EvidenceChunkRepository.list_candidates`` output alone.
``LexicalRetriever`` therefore also resolves each candidate's owning
document's stance via ``EvidenceDocumentRepository.get`` before ranking,
passing the result to the pure ``rank_chunks`` function as a plain
``dict[UUID, EvidentiaryStance]`` -- ``rank_chunks`` itself stays 100% pure
and is unit-testable with a plain dict fixture, with no repository
involved.
"""

import math
from dataclasses import dataclass
from uuid import UUID

from app.repositories.retrieval_interfaces import (
    EvidenceChunkRepository,
    EvidenceDocumentRepository,
)
from app.retrieval.interfaces import RetrievalResult
from app.retrieval.normalization import normalize_and_tokenize
from app.retrieval.query import RetrievalQuery
from app.schemas.enums import EvidentiaryStance, RetrievalWarning
from app.schemas.evidence_corpus import EvidenceChunk
from app.schemas.retrieval import RankedEvidenceItem

BM25_K1 = 1.5
BM25_B = 0.75
RANKING_CONFIG_VERSION = "bm25-v1"


@dataclass(frozen=True)
class RankingConfig:
    """Fixed, documented, versioned BM25 constants (see module docstring).
    Not caller-configurable per retrieval call in this phase -- every
    production call site uses ``DEFAULT_RANKING_CONFIG``; a non-default
    config exists only so tests can exercise the formula's sensitivity to
    ``k1``/``b`` directly."""

    k1: float = BM25_K1
    b: float = BM25_B
    version: str = RANKING_CONFIG_VERSION


DEFAULT_RANKING_CONFIG = RankingConfig()


def _term_frequencies(tokens: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for token in tokens:
        counts[token] = counts.get(token, 0) + 1
    return counts


def _document_frequencies(
    tokenized_docs: list[list[str]], query_terms: set[str]
) -> dict[str, int]:
    doc_frequency: dict[str, int] = dict.fromkeys(query_terms, 0)
    for tokens in tokenized_docs:
        present = set(tokens)
        for term in query_terms:
            if term in present:
                doc_frequency[term] += 1
    return doc_frequency


def bm25_score(
    query_terms: list[str],
    doc_tokens: list[str],
    *,
    avg_doc_length: float,
    doc_frequency: dict[str, int],
    corpus_size: int,
    config: RankingConfig = DEFAULT_RANKING_CONFIG,
) -> float:
    """Pure BM25 score for one document given already-computed corpus
    statistics. ``query_terms`` is a plain list, NOT deduplicated --
    a repeated query term contributes its own additive score term once per
    occurrence (see module docstring's fixture-verification note and the
    dedicated repeated-query-term test). Returns ``0.0`` (never NaN/inf,
    never a negative number) for an empty query, an empty/zero-length
    corpus, or a document sharing no term with the query."""
    if corpus_size <= 0 or not doc_tokens or not query_terms or avg_doc_length <= 0.0:
        return 0.0

    doc_length = len(doc_tokens)
    term_counts = _term_frequencies(doc_tokens)
    length_norm = 1 - config.b + config.b * (doc_length / avg_doc_length)

    score = 0.0
    for term in query_terms:
        term_freq = term_counts.get(term, 0)
        if term_freq == 0:
            continue
        df = doc_frequency.get(term, 0)
        if df <= 0:
            continue
        idf = math.log(1.0 + ((corpus_size - df + 0.5) / (df + 0.5)))
        denominator = term_freq + config.k1 * length_norm
        score += idf * ((term_freq * (config.k1 + 1)) / denominator)

    if not math.isfinite(score) or score < 0.0:
        return 0.0
    return score


def _tie_break_key(chunk: EvidenceChunk, score: float) -> tuple[float, object, str]:
    """Deterministic, documented tie-break: score descending, then
    ``document_timestamp`` ascending, then ``evidence_chunk_id`` ascending
    (as a string, for a stable total order independent of ``UUID``'s own
    comparison semantics)."""
    return (-score, chunk.document_timestamp, str(chunk.evidence_chunk_id))


def rank_chunks(
    query: RetrievalQuery,
    candidates: list[EvidenceChunk],
    stance_by_document_id: dict[UUID, EvidentiaryStance],
    config: RankingConfig = DEFAULT_RANKING_CONFIG,
) -> RetrievalResult:
    """Pure BM25 scoring, deterministic ranking, and bounded ``top_k``
    selection over an already-filtered candidate set.

    Performs NO filtering of its own -- ``candidates`` must already be the
    complete, filtered result of ``EvidenceChunkRepository.list_candidates``
    (filtering-before-statistics: corpus statistics below are computed only
    over ``candidates``, never a larger, unfiltered corpus).

    ``stance_by_document_id`` must contain an entry for every distinct
    ``evidence_document_id`` across ``candidates`` -- a caller contract
    (mirrors ``app.evaluation.dataset.compute_dataset_checksum``'s identical
    assume-caller-supplied-completeness convention), not itself re-verified
    here.
    """
    query_tokens: list[str] = []
    for term in query.terms:
        query_tokens.extend(normalize_and_tokenize(term))

    warnings: list[RetrievalWarning] = []

    if not query_tokens:
        warnings.append(RetrievalWarning.EMPTY_QUERY)
        return RetrievalResult(
            query=query, items=[], warnings=warnings, missing_evidence_indicators=True
        )

    if not candidates:
        warnings.append(RetrievalWarning.NO_MATCHING_EVIDENCE)
        return RetrievalResult(
            query=query, items=[], warnings=warnings, missing_evidence_indicators=True
        )

    tokenized_by_id: dict[UUID, list[str]] = {
        chunk.evidence_chunk_id: normalize_and_tokenize(chunk.content) for chunk in candidates
    }
    corpus_size = len(candidates)
    total_length = sum(len(tokens) for tokens in tokenized_by_id.values())
    avg_doc_length = (total_length / corpus_size) if corpus_size else 0.0

    unique_query_terms = set(query_tokens)
    doc_frequency = _document_frequencies(list(tokenized_by_id.values()), unique_query_terms)

    scored: list[tuple[EvidenceChunk, float]] = []
    for chunk in candidates:
        score = bm25_score(
            query_tokens,
            tokenized_by_id[chunk.evidence_chunk_id],
            avg_doc_length=avg_doc_length,
            doc_frequency=doc_frequency,
            corpus_size=corpus_size,
            config=config,
        )
        if score > 0.0:
            scored.append((chunk, score))

    if not scored:
        warnings.append(RetrievalWarning.NO_MATCHING_EVIDENCE)
        return RetrievalResult(
            query=query, items=[], warnings=warnings, missing_evidence_indicators=True
        )

    scored.sort(key=lambda pair: _tie_break_key(pair[0], pair[1]))
    top = scored[: query.top_k]

    items = [
        RankedEvidenceItem(
            evidence_chunk_id=chunk.evidence_chunk_id,
            evidence_document_id=chunk.evidence_document_id,
            rank=rank,
            score=score,
            classification=stance_by_document_id[chunk.evidence_document_id],
        )
        for rank, (chunk, score) in enumerate(top)
    ]
    return RetrievalResult(
        query=query, items=items, warnings=warnings, missing_evidence_indicators=False
    )


class LexicalRetriever:
    """The sole Phase 5A ``Retriever`` implementation (ADR-0013, plan
    section E) -- a deterministic, dependency-free, in-process BM25-style
    lexical ranker. See module docstring for why it is constructed with
    both an ``EvidenceChunkRepository`` and an ``EvidenceDocumentRepository``.
    """

    retriever_name = "lexical-bm25"
    retriever_version = RANKING_CONFIG_VERSION

    def __init__(
        self,
        evidence_chunks: EvidenceChunkRepository,
        evidence_documents: EvidenceDocumentRepository,
        config: RankingConfig = DEFAULT_RANKING_CONFIG,
    ) -> None:
        self._evidence_chunks = evidence_chunks
        self._evidence_documents = evidence_documents
        self._config = config

    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult:
        candidates = await self._evidence_chunks.list_candidates(
            query.dataset_snapshot_id, query.scenario_id, query.filter_specification
        )
        stance_by_document_id: dict[UUID, EvidentiaryStance] = {}
        for document_id in {chunk.evidence_document_id for chunk in candidates}:
            document = await self._evidence_documents.get(document_id)
            stance_by_document_id[document_id] = document.evidentiary_stance
        return rank_chunks(query, candidates, stance_by_document_id, self._config)
