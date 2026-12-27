"""Unit tests for ``app.retrieval.lexical`` (ADR-0013, Task 5A-3, plan
sections D/S).

The hand-pinned BM25 fixture tests below (resolves test-auditor blocking
finding T-1) assert against ``backend/tests/fixtures/retrieval
/bm25_fixtures.py``'s manually computed expected scores via
``pytest.approx`` -- not merely "deterministic given fixed inputs"
stability, which alone cannot catch a wrong-but-stable formula.
"""

import random
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.retrieval.lexical import (
    BM25_B,
    BM25_K1,
    DEFAULT_RANKING_CONFIG,
    RankingConfig,
    bm25_score,
    rank_chunks,
)
from app.retrieval.query import RetrievalQuery
from app.schemas.enums import EvidentiaryStance, FictionalSourceCategory, RetrievalWarning
from app.schemas.evidence_corpus import EvidenceChunk
from app.schemas.retrieval import RetrievalFilterSpecification
from tests.fixtures.retrieval.bm25_fixtures import (
    CHUNK_A_ID,
    CHUNK_B_ID,
    CHUNK_C_ID,
    DOCUMENT_A_ID,
    DOCUMENT_B_ID,
    DOCUMENT_C_ID,
    EXPECTED_SCORES_QUERY_CONVOY_BRIDGE,
    EXPECTED_SCORES_QUERY_REPEATED_CONVOY,
    FIXTURE_DATASET_SNAPSHOT_ID,
    FIXTURE_SCENARIO_ID,
    QUERY_CONVOY_BRIDGE,
    QUERY_NO_MATCH,
    QUERY_REPEATED_CONVOY,
    build_fixture_corpus,
)

_SAMPLE_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _make_query(terms: list[str], top_k: int = 10) -> RetrievalQuery:
    return RetrievalQuery(
        query_id=uuid4(),
        scenario_id=FIXTURE_SCENARIO_ID,
        dataset_snapshot_id=FIXTURE_DATASET_SNAPSHOT_ID,
        assessment_id=uuid4(),
        terms=terms,
        filter_specification=RetrievalFilterSpecification(),
        top_k=top_k,
        query_construction_version="test-v1",
        generated_at=_SAMPLE_TIME,
    )


_ALL_NEUTRAL_STANCE = {
    DOCUMENT_A_ID: EvidentiaryStance.NEUTRAL,
    DOCUMENT_B_ID: EvidentiaryStance.NEUTRAL,
    DOCUMENT_C_ID: EvidentiaryStance.NEUTRAL,
}


def test_bm25_constants_are_the_documented_textbook_defaults() -> None:
    assert BM25_K1 == 1.5
    assert BM25_B == 0.75
    assert DEFAULT_RANKING_CONFIG.k1 == 1.5
    assert DEFAULT_RANKING_CONFIG.b == 0.75


def test_bm25_query_convoy_bridge_matches_hand_computed_scores() -> None:
    query = _make_query(QUERY_CONVOY_BRIDGE)
    result = rank_chunks(query, build_fixture_corpus(), _ALL_NEUTRAL_STANCE)

    assert result.warnings == []
    assert result.missing_evidence_indicators is False

    scores_by_id = {item.evidence_chunk_id: item.score for item in result.items}
    assert set(scores_by_id) == set(EXPECTED_SCORES_QUERY_CONVOY_BRIDGE)
    for chunk_id, expected_score in EXPECTED_SCORES_QUERY_CONVOY_BRIDGE.items():
        assert scores_by_id[chunk_id] == pytest.approx(expected_score, rel=1e-9)

    # DOC_B shares no term with the query -- excluded entirely, not merely
    # ranked last (see module docstring's zero-score-exclusion rule).
    assert CHUNK_B_ID not in scores_by_id

    # Ranking order: DOC_A (higher score) before DOC_C.
    assert [item.evidence_chunk_id for item in result.items] == [CHUNK_A_ID, CHUNK_C_ID]
    assert [item.rank for item in result.items] == [0, 1]


def test_bm25_repeated_query_term_doubles_the_single_term_contribution() -> None:
    """Duplicate/repeated query terms are counted, not deduplicated -- a
    query with a repeated term must not silently collapse to the same
    score as the single-occurrence case."""
    query = _make_query(QUERY_REPEATED_CONVOY)
    result = rank_chunks(query, build_fixture_corpus(), _ALL_NEUTRAL_STANCE)

    scores_by_id = {item.evidence_chunk_id: item.score for item in result.items}
    assert set(scores_by_id) == set(EXPECTED_SCORES_QUERY_REPEATED_CONVOY)
    for chunk_id, expected_score in EXPECTED_SCORES_QUERY_REPEATED_CONVOY.items():
        assert scores_by_id[chunk_id] == pytest.approx(expected_score, rel=1e-9)

    single_occurrence = _make_query(["convoy"])
    single_result = rank_chunks(single_occurrence, build_fixture_corpus(), _ALL_NEUTRAL_STANCE)
    single_scores = {item.evidence_chunk_id: item.score for item in single_result.items}
    for chunk_id in EXPECTED_SCORES_QUERY_REPEATED_CONVOY:
        assert scores_by_id[chunk_id] == pytest.approx(2 * single_scores[chunk_id], rel=1e-9)


def test_no_matching_terms_returns_empty_items_with_no_matching_evidence_warning() -> None:
    query = _make_query(QUERY_NO_MATCH)
    result = rank_chunks(query, build_fixture_corpus(), _ALL_NEUTRAL_STANCE)

    assert result.items == []
    assert result.warnings == [RetrievalWarning.NO_MATCHING_EVIDENCE]
    assert result.missing_evidence_indicators is True


def test_empty_query_terms_returns_empty_items_with_empty_query_warning() -> None:
    query = _make_query([])
    result = rank_chunks(query, build_fixture_corpus(), _ALL_NEUTRAL_STANCE)

    assert result.items == []
    assert result.warnings == [RetrievalWarning.EMPTY_QUERY]
    assert result.missing_evidence_indicators is True


def test_empty_candidate_corpus_returns_empty_items_with_no_matching_evidence_warning() -> None:
    query = _make_query(QUERY_CONVOY_BRIDGE)
    result = rank_chunks(query, [], {})

    assert result.items == []
    assert result.warnings == [RetrievalWarning.NO_MATCHING_EVIDENCE]
    assert result.missing_evidence_indicators is True


def test_repeated_run_is_deterministic_regardless_of_candidate_input_order() -> None:
    query = _make_query(QUERY_CONVOY_BRIDGE)
    corpus = build_fixture_corpus()

    first = rank_chunks(query, corpus, _ALL_NEUTRAL_STANCE)

    shuffled = list(corpus)
    random.Random(99).shuffle(shuffled)
    second = rank_chunks(query, shuffled, _ALL_NEUTRAL_STANCE)

    assert [item.evidence_chunk_id for item in first.items] == [
        item.evidence_chunk_id for item in second.items
    ]
    assert [item.score for item in first.items] == [item.score for item in second.items]


def test_top_k_smaller_than_result_count_bounds_the_returned_items() -> None:
    query = _make_query(QUERY_CONVOY_BRIDGE, top_k=1)
    result = rank_chunks(query, build_fixture_corpus(), _ALL_NEUTRAL_STANCE)

    assert len(result.items) == 1
    assert result.items[0].evidence_chunk_id == CHUNK_A_ID


def test_top_k_larger_than_result_count_returns_every_matching_item() -> None:
    query = _make_query(QUERY_CONVOY_BRIDGE, top_k=1000)
    result = rank_chunks(query, build_fixture_corpus(), _ALL_NEUTRAL_STANCE)

    assert len(result.items) == 2


def test_ranks_are_contiguous_starting_at_zero() -> None:
    query = _make_query(QUERY_CONVOY_BRIDGE)
    result = rank_chunks(query, build_fixture_corpus(), _ALL_NEUTRAL_STANCE)

    assert [item.rank for item in result.items] == list(range(len(result.items)))


def test_no_duplicate_chunks_across_ranks() -> None:
    query = _make_query(QUERY_CONVOY_BRIDGE)
    result = rank_chunks(query, build_fixture_corpus(), _ALL_NEUTRAL_STANCE)

    ids = [item.evidence_chunk_id for item in result.items]
    assert len(ids) == len(set(ids))


def test_contradicting_evidence_is_retrievable_and_correctly_classified() -> None:
    document_id = uuid4()
    chunk = EvidenceChunk(
        evidence_chunk_id=uuid4(),
        evidence_document_id=document_id,
        evidence_corpus_id=uuid4(),
        dataset_snapshot_id=FIXTURE_DATASET_SNAPSHOT_ID,
        scenario_id=FIXTURE_SCENARIO_ID,
        chunk_index=0,
        start_char=0,
        end_char=20,
        content="convoy activity contradicts the prior report",
        document_timestamp=_SAMPLE_TIME,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        content_checksum="0" * 64,
        schema_version="test-v1",
        provenance=build_fixture_corpus()[0].provenance,
    )
    query = _make_query(["convoy"])
    result = rank_chunks(query, [chunk], {document_id: EvidentiaryStance.CONTRADICTING})

    assert len(result.items) == 1
    assert result.items[0].classification == EvidentiaryStance.CONTRADICTING


def test_tie_break_score_desc_then_timestamp_asc_then_chunk_id_asc() -> None:
    """Two chunks with identical content (hence identical BM25 score for
    the same query) are ordered by document_timestamp ascending, then by
    evidence_chunk_id ascending -- a documented, stable tie-break, not
    insertion or dict-iteration order."""
    document_id = uuid4()
    later_id = UUID("ffffffff-ffff-4fff-8fff-ffffffffffff")
    earlier_id = UUID("00000000-0000-4000-8000-000000000000")
    corpus_id = uuid4()
    provenance = build_fixture_corpus()[0].provenance
    chunk_later_timestamp = EvidenceChunk(
        evidence_chunk_id=later_id,
        evidence_document_id=document_id,
        evidence_corpus_id=corpus_id,
        dataset_snapshot_id=FIXTURE_DATASET_SNAPSHOT_ID,
        scenario_id=FIXTURE_SCENARIO_ID,
        chunk_index=0,
        start_char=0,
        end_char=6,
        content="convoy",
        document_timestamp=datetime(2026, 6, 1, tzinfo=UTC),
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        content_checksum="0" * 64,
        schema_version="test-v1",
        provenance=provenance,
    )
    chunk_earlier_timestamp = EvidenceChunk(
        evidence_chunk_id=earlier_id,
        evidence_document_id=document_id,
        evidence_corpus_id=corpus_id,
        dataset_snapshot_id=FIXTURE_DATASET_SNAPSHOT_ID,
        scenario_id=FIXTURE_SCENARIO_ID,
        chunk_index=0,
        start_char=0,
        end_char=6,
        content="convoy",
        document_timestamp=datetime(2026, 1, 1, tzinfo=UTC),
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        content_checksum="0" * 64,
        schema_version="test-v1",
        provenance=provenance,
    )
    query = _make_query(["convoy"])
    stance = {document_id: EvidentiaryStance.NEUTRAL}

    result = rank_chunks(query, [chunk_later_timestamp, chunk_earlier_timestamp], stance)

    assert [item.evidence_chunk_id for item in result.items] == [earlier_id, later_id]


# --- bm25_score: pure-function edge cases -----------------------------------


def test_bm25_score_empty_query_terms_is_zero() -> None:
    assert bm25_score([], ["convoy"], avg_doc_length=1.0, doc_frequency={}, corpus_size=1) == 0.0


def test_bm25_score_empty_document_tokens_is_zero() -> None:
    assert bm25_score(["convoy"], [], avg_doc_length=1.0, doc_frequency={}, corpus_size=1) == 0.0


def test_bm25_score_zero_corpus_size_is_zero() -> None:
    score = bm25_score(
        ["convoy"], ["convoy"], avg_doc_length=1.0, doc_frequency={"convoy": 1}, corpus_size=0
    )
    assert score == 0.0


def test_bm25_score_zero_document_frequency_for_term_is_zero_contribution() -> None:
    score = bm25_score(
        ["unrelated"], ["convoy"], avg_doc_length=1.0, doc_frequency={}, corpus_size=1
    )
    assert score == 0.0


def test_bm25_score_is_always_finite() -> None:
    import math

    score = bm25_score(
        ["convoy", "convoy", "bridge"],
        ["convoy"] * 50,
        avg_doc_length=5.0,
        doc_frequency={"convoy": 1, "bridge": 1},
        corpus_size=3,
    )
    assert math.isfinite(score)
    assert score >= 0.0


def test_ranking_config_is_frozen_and_versioned() -> None:
    config = RankingConfig()
    assert config.version == "bm25-v1"
    with pytest.raises(Exception):  # noqa: B017 -- frozen dataclass raises FrozenInstanceError
        config.k1 = 2.0  # type: ignore[misc]
