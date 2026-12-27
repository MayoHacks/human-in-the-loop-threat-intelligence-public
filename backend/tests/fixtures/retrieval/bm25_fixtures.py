"""Hand-pinned BM25 correctness fixture (ADR-0013, Task 5A-3, plan section
D/S -- resolves test-auditor blocking finding T-1).

A small, fixed, 3-document corpus with hand-chosen, hand-counted term
distributions, plus two fixed queries, with **manually computed expected
BM25 scores** (worked by hand from the documented ``k1=1.5``/``b=0.75``
formula in ``app.retrieval.lexical`` -- the "+1" Robertson-Sparck-Jones IDF
variant, ``idf(term) = ln(1 + (N - df + 0.5) / (df + 0.5))``) -- never
computed by running the production scorer and pinning whatever it returns.
This is checked into Git and asserted against via ``pytest.approx`` in
``backend/tests/unit/retrieval/test_lexical.py``.

**Hand computation (shown for reviewer verification):**

Every fixture document tokenizes (after NFC-normalize/lowercase/punctuation-
strip/stopword-removal -- ``the``/``at`` are stopwords, "near" is not) to
exactly 5 tokens, so every document's length equals the corpus average
(``avg_doc_length = 5.0``), which makes each term's length-normalization
factor collapse to exactly ``1 - b + b * 1 = 1``, and the BM25 denominator
for term frequency ``tf`` collapse to ``tf + k1`` = ``tf + 1.5`` for every
document below:

- ``DOC_A`` ("convoy convoy sighted near the bridge") tokenizes to
  ``["convoy", "convoy", "sighted", "near", "bridge"]`` (5 tokens; "the" is
  dropped as a stopword).
- ``DOC_B`` ("sensor activity detected near the corridor") tokenizes to
  ``["sensor", "activity", "detected", "near", "corridor"]`` (5 tokens).
- ``DOC_C`` ("logistics convoy delay reported at the depot") tokenizes to
  ``["logistics", "convoy", "delay", "reported", "depot"]`` (5 tokens; "at"
  and "the" are both dropped as stopwords).

Corpus size ``N = 3``. Document frequencies over this corpus:
``df("convoy") = 2`` (DOC_A, DOC_C), ``df("bridge") = 1`` (DOC_A only).

``idf("convoy") = ln(1 + (3 - 2 + 0.5) / (2 + 0.5)) = ln(1.6)
  = 0.4700036292457356``
``idf("bridge") = ln(1 + (3 - 1 + 0.5) / (1 + 0.5)) = ln(8/3)
  = 0.9808292530117262``

**Query 1 -- ``["convoy", "bridge"]`` (no repeated terms):**

- ``DOC_A``: ``tf(convoy)=2`` -> ``2 * 2.5 / (2 + 1.5) = 1.4285714285714286``,
  times ``idf(convoy)`` = ``0.6714337560653365``; ``tf(bridge)=1`` ->
  ``1 * 2.5 / (1 + 1.5) = 1.0``, times ``idf(bridge)`` = ``0.9808292530117262``.
  Total = ``1.6522630090770627``.
- ``DOC_B``: neither term appears at all (``tf=0`` for both) -> score
  ``0.0`` -- excluded entirely from ``items`` per ``rank_chunks``'s
  documented zero-score-exclusion rule.
- ``DOC_C``: ``tf(convoy)=1`` -> ``1 * 2.5 / (1 + 1.5) = 1.0``, times
  ``idf(convoy)`` = ``0.4700036292457356``; ``tf(bridge)=0`` -> skipped.
  Total = ``0.4700036292457356``.

**Query 2 -- ``["convoy", "convoy"]`` (repeated query term -- proves a
repeated query term contributes its own additive score term once per
occurrence, doubling each document's convoy-only contribution relative to
Query 1, with no interaction with document-side ``k1`` saturation):**

- ``DOC_A``: ``2 * 0.6714337560653365 = 1.342867512130673``.
- ``DOC_B``: ``0.0`` (excluded).
- ``DOC_C``: ``2 * 0.4700036292457356 = 0.9400072584914712``.

**Query 3 -- ``["unrelated"]`` (no document contains this term at all --
every document scores exactly ``0.0``, so ``items`` is empty and
``RetrievalWarning.NO_MATCHING_EVIDENCE`` is set):** no expected non-zero
scores.
"""

from datetime import UTC, datetime
from uuid import UUID

from app.adapters.postgres.retrieval_mappers import recompute_content_checksum
from app.schemas.enums import FictionalSourceCategory
from app.schemas.evidence_corpus import EvidenceChunk
from app.schemas.provenance import Provenance

FIXTURE_DATASET_SNAPSHOT_ID = UUID("a0000000-0000-4000-8000-000000000001")
FIXTURE_SCENARIO_ID = UUID("a0000000-0000-4000-8000-000000000002")

FIXTURE_DOCUMENT_TIMESTAMP = datetime(2026, 1, 1, tzinfo=UTC)

DOC_A_CONTENT = "convoy convoy sighted near the bridge"
DOC_B_CONTENT = "sensor activity detected near the corridor"
DOC_C_CONTENT = "logistics convoy delay reported at the depot"

CHUNK_A_ID = UUID("a0000000-0000-4000-8000-0000000000a1")
CHUNK_B_ID = UUID("a0000000-0000-4000-8000-0000000000b1")
CHUNK_C_ID = UUID("a0000000-0000-4000-8000-0000000000c1")

DOCUMENT_A_ID = UUID("a0000000-0000-4000-8000-0000000000a0")
DOCUMENT_B_ID = UUID("a0000000-0000-4000-8000-0000000000b0")
DOCUMENT_C_ID = UUID("a0000000-0000-4000-8000-0000000000c0")

QUERY_CONVOY_BRIDGE = ["convoy", "bridge"]
QUERY_REPEATED_CONVOY = ["convoy", "convoy"]
QUERY_NO_MATCH = ["unrelated"]

# Hand-computed expected BM25 scores (see module docstring), keyed by
# evidence_chunk_id. DOC_B is intentionally absent from both non-empty-query
# dicts below -- it is expected to score exactly 0.0 and therefore be
# excluded entirely from `rank_chunks`'s returned items (see
# app.retrieval.lexical's documented zero-score-exclusion rule).
EXPECTED_SCORES_QUERY_CONVOY_BRIDGE: dict[UUID, float] = {
    CHUNK_A_ID: 1.6522630090770627,
    CHUNK_C_ID: 0.4700036292457356,
}

EXPECTED_SCORES_QUERY_REPEATED_CONVOY: dict[UUID, float] = {
    CHUNK_A_ID: 1.342867512130673,
    CHUNK_C_ID: 0.9400072584914712,
}


def _make_provenance() -> Provenance:
    return Provenance(
        source_system="bm25-fixture",
        source_id="bm25-fixture-1",
        retrieved_or_ingested_at=FIXTURE_DOCUMENT_TIMESTAMP,
    )


def _make_chunk(
    *, chunk_id: UUID, document_id: UUID, content: str, chunk_index: int
) -> EvidenceChunk:
    return EvidenceChunk(
        evidence_chunk_id=chunk_id,
        evidence_document_id=document_id,
        evidence_corpus_id=FIXTURE_DATASET_SNAPSHOT_ID,
        dataset_snapshot_id=FIXTURE_DATASET_SNAPSHOT_ID,
        scenario_id=FIXTURE_SCENARIO_ID,
        chunk_index=chunk_index,
        start_char=0,
        end_char=len(content),
        content=content,
        document_timestamp=FIXTURE_DOCUMENT_TIMESTAMP,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        content_checksum=recompute_content_checksum(content),
        schema_version="bm25-fixture-v1",
        provenance=_make_provenance(),
    )


def build_fixture_corpus() -> list[EvidenceChunk]:
    """Returns the fixed 3-chunk corpus described in this module's
    docstring, in a fixed, hand-authored order (deliberately not already
    sorted by ``(document_timestamp, evidence_chunk_id)`` -- callers must
    apply their own ordering/ranking, exactly like a real
    ``list_candidates`` result would need to be ranked, not pre-ranked)."""
    return [
        _make_chunk(
            chunk_id=CHUNK_B_ID, document_id=DOCUMENT_B_ID, content=DOC_B_CONTENT, chunk_index=0
        ),
        _make_chunk(
            chunk_id=CHUNK_A_ID, document_id=DOCUMENT_A_ID, content=DOC_A_CONTENT, chunk_index=0
        ),
        _make_chunk(
            chunk_id=CHUNK_C_ID, document_id=DOCUMENT_C_ID, content=DOC_C_CONTENT, chunk_index=0
        ),
    ]
