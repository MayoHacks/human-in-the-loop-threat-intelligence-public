"""Deterministic, pure, no-I/O chunking of ``EvidenceDocument`` content
into ``EvidenceChunk`` records (ADR-0013, plan section C).

Character-based, paragraph-then-sentence-boundary splitting -- no
tokenizer, embedding, or external dependency of any kind.
"""

import hashlib
import re
from uuid import UUID, uuid5

from app.schemas.evidence_corpus import ChunkingConfig, EvidenceChunk, EvidenceDocument

# Fixed, arbitrary namespace UUID used only to derive stable uuid5 chunk
# ids from (document_id, chunk_index, chunking_config_version). Any fixed
# UUID works as a uuid5 namespace; this one has no meaning beyond being
# constant across the codebase.
_CHUNK_ID_NAMESPACE = UUID("f47c2e1a-8d3b-4c9e-b6a1-2d5e8f3c9a71")

_PARAGRAPH_BREAK_RE = re.compile(r"\n\s*\n")
_SENTENCE_BREAK_RE = re.compile(r"(?<=[.!?])\s+")


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _find_boundaries(content: str) -> list[int]:
    """Candidate split points: content start/end, every paragraph break,
    and every sentence break, as character offsets."""
    boundaries = {0, len(content)}
    for match in _PARAGRAPH_BREAK_RE.finditer(content):
        boundaries.add(match.end())
    for match in _SENTENCE_BREAK_RE.finditer(content):
        boundaries.add(match.end())
    return sorted(boundaries)


def _split_spans(content: str, config: ChunkingConfig) -> list[tuple[int, int]]:
    """Compute ``(start, end)`` character-offset spans covering ``content``.

    A document at or under ``config.max_chars`` (which subsumes "under
    config.min_chars", since ``ChunkingConfig`` enforces
    ``max_chars > min_chars``) is returned as exactly one span. Larger
    documents are split greedily at the latest available paragraph- or
    sentence-boundary at or before ``config.max_chars`` from the current
    position; if no boundary is available (a single run of text longer
    than ``config.max_chars``), a hard character-offset split is used as a
    fallback so the algorithm always makes forward progress. Each
    subsequent span starts ``config.overlap_chars`` characters before the
    previous span's end, guaranteeing full coverage with no gaps.
    """
    n = len(content)
    if n <= config.max_chars:
        return [(0, n)]

    boundaries = _find_boundaries(content)
    spans: list[tuple[int, int]] = []
    pos = 0
    while pos < n:
        limit = min(pos + config.max_chars, n)
        candidates = [b for b in boundaries if pos < b <= limit]
        end = candidates[-1] if candidates else limit
        spans.append((pos, end))
        if end >= n:
            break
        next_pos = end - config.overlap_chars
        if next_pos <= pos:
            next_pos = end
        pos = next_pos
    return spans


def chunk_document(document: EvidenceDocument, config: ChunkingConfig) -> list[EvidenceChunk]:
    """Split ``document.content`` into one or more ordered ``EvidenceChunk``
    records.

    Empty/whitespace-only documents: ``EvidenceDocument.content``'s own
    ``SafeText`` validation already rejects a truly empty string
    (``min_length=1``), but a whitespace-only string (e.g. a single space)
    satisfies that check and must be rejected here instead -- this
    function raises ``ValueError`` for a whitespace-only document rather
    than producing zero (or degenerate) chunks.

    An invalid ``ChunkingConfig`` can never reach this function: invalid
    bounds (e.g. ``max_chars <= min_chars``) fail at ``ChunkingConfig``
    construction time via its own pydantic validator, not here.
    """
    content = document.content
    if not content.strip():
        raise ValueError("cannot chunk an empty or whitespace-only document")

    spans = _split_spans(content, config)
    transformation_chain = [
        *document.provenance.transformation_chain,
        f"chunked:v{config.version}",
    ]
    chunk_provenance = document.provenance.model_copy(
        update={"transformation_chain": transformation_chain}
    )

    chunks: list[EvidenceChunk] = []
    for index, (start, end) in enumerate(spans):
        chunk_content = content[start:end]
        chunk_id = uuid5(
            _CHUNK_ID_NAMESPACE,
            f"{document.evidence_document_id}|{index}|{config.version}",
        )
        chunks.append(
            EvidenceChunk(
                evidence_chunk_id=chunk_id,
                evidence_document_id=document.evidence_document_id,
                evidence_corpus_id=document.evidence_corpus_id,
                dataset_snapshot_id=document.dataset_snapshot_id,
                scenario_id=document.scenario_id,
                chunk_index=index,
                start_char=start,
                end_char=end,
                content=chunk_content,
                document_timestamp=document.document_timestamp,
                source_category=document.source_category,
                content_checksum=_sha256_hex(chunk_content),
                schema_version=document.schema_version,
                provenance=chunk_provenance,
            )
        )
    return chunks
