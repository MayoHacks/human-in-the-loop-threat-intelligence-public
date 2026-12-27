"""Unit tests for backend/app/retrieval/chunking.py (ADR-0013, Task 5A-1)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.retrieval.chunking import chunk_document
from app.schemas.enums import EvidenceDocumentType, EvidentiaryStance, FictionalSourceCategory
from app.schemas.evidence_corpus import ChunkingConfig, EvidenceChunk, EvidenceDocument
from app.schemas.metadata_visibility import assert_no_evaluation_only_fields
from app.schemas.provenance import Provenance

_SAMPLE_TIME = datetime(2025, 6, 1, tzinfo=UTC)

_DOCUMENT_ID = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
_CORPUS_ID = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
_SNAPSHOT_ID = UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc")
_SCENARIO_ID = UUID("dddddddd-dddd-4ddd-8ddd-dddddddddddd")

# Hand-verified fixture: three 10-char paragraphs of a single repeated
# letter, separated by blank lines, so paragraph-boundary offsets can be
# computed by hand: "A"*10 = [0,10), "\n\n" = [10,12), "B"*10 = [12,22),
# "\n\n" = [22,24), "C"*10 = [24,34). Total length 34.
_FIXTURE_CONTENT = ("A" * 10) + "\n\n" + ("B" * 10) + "\n\n" + ("C" * 10)


def _build_document(content: str, **overrides: Any) -> EvidenceDocument:
    defaults: dict[str, Any] = {
        "evidence_document_id": _DOCUMENT_ID,
        "evidence_corpus_id": _CORPUS_ID,
        "dataset_snapshot_id": _SNAPSHOT_ID,
        "scenario_id": _SCENARIO_ID,
        "document_type": EvidenceDocumentType.OBSERVATION_REPORT,
        "source_category": FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        "document_timestamp": _SAMPLE_TIME,
        "content": content,
        "evidentiary_stance": EvidentiaryStance.NEUTRAL,
        "content_checksum": "deadbeef",
        "schema_version": "evidence-document-v1",
        "provenance": Provenance(
            source_system="test-fixture",
            source_id="fixture-1",
            retrieved_or_ingested_at=_SAMPLE_TIME,
            transformation_chain=["generated"],
        ),
    }
    defaults.update(overrides)
    return EvidenceDocument(**defaults)


def test_multi_paragraph_document_splits_at_hand_verified_boundaries() -> None:
    document = _build_document(_FIXTURE_CONTENT)
    config = ChunkingConfig(max_chars=15, min_chars=5, overlap_chars=3, version="v1")

    chunks = chunk_document(document, config)

    assert [(c.start_char, c.end_char) for c in chunks] == [(0, 12), (9, 24), (21, 34)]
    assert [c.chunk_index for c in chunks] == [0, 1, 2]
    assert chunks[0].content == "A" * 10 + "\n\n"
    assert chunks[1].content == "A" + "\n\n" + "B" * 10 + "\n\n"
    assert chunks[2].content == "B" + "\n\n" + "C" * 10


def test_chunk_document_stable_across_repeated_calls() -> None:
    document = _build_document(_FIXTURE_CONTENT)
    config = ChunkingConfig(max_chars=15, min_chars=5, overlap_chars=3, version="v1")

    first = chunk_document(document, config)
    second = chunk_document(document, config)

    assert [c.model_dump_json() for c in first] == [c.model_dump_json() for c in second]


def test_chunking_config_version_bump_changes_chunk_id() -> None:
    document = _build_document("A short note that fits inside a single chunk.")
    config_v1 = ChunkingConfig(max_chars=200, min_chars=10, overlap_chars=5, version="v1")
    config_v2 = ChunkingConfig(max_chars=200, min_chars=10, overlap_chars=5, version="v2")

    chunk_v1 = chunk_document(document, config_v1)[0]
    chunk_v2 = chunk_document(document, config_v2)[0]

    assert chunk_v1.evidence_chunk_id != chunk_v2.evidence_chunk_id


def test_small_document_produces_exactly_one_chunk() -> None:
    content = "Short note."
    document = _build_document(content)
    config = ChunkingConfig(max_chars=200, min_chars=50, overlap_chars=10, version="v1")

    chunks = chunk_document(document, config)

    assert len(chunks) == 1
    assert chunks[0].start_char == 0
    assert chunks[0].end_char == len(content)
    assert chunks[0].content == content


def test_chunking_preserves_complete_content_with_no_gaps() -> None:
    document = _build_document(_FIXTURE_CONTENT)
    config = ChunkingConfig(max_chars=15, min_chars=5, overlap_chars=3, version="v1")

    chunks = chunk_document(document, config)

    assert chunks[0].start_char == 0
    assert chunks[-1].end_char == len(_FIXTURE_CONTENT)
    # chunks[1:] is intentionally one element shorter than chunks -- each
    # (previous, following) pair is a consecutive chunk boundary, so
    # strict=True is not applicable here (it would always raise for a
    # multi-chunk sequence).
    for previous, following in zip(chunks, chunks[1:], strict=False):
        assert following.start_char <= previous.end_char


def test_whitespace_only_document_raises_value_error() -> None:
    document = _build_document(" ")
    config = ChunkingConfig(max_chars=200, min_chars=10, overlap_chars=5, version="v1")

    with pytest.raises(ValueError, match="empty or whitespace-only"):
        chunk_document(document, config)


def test_invalid_chunking_config_rejected_at_construction() -> None:
    with pytest.raises(ValidationError):
        ChunkingConfig(max_chars=5, min_chars=10, overlap_chars=0, version="v1")


def test_chunk_preserves_document_linkage_and_transformation_chain() -> None:
    document = _build_document(_FIXTURE_CONTENT)
    config = ChunkingConfig(max_chars=15, min_chars=5, overlap_chars=3, version="v1")

    chunks = chunk_document(document, config)

    for chunk in chunks:
        assert chunk.evidence_document_id == document.evidence_document_id
        assert chunk.evidence_corpus_id == document.evidence_corpus_id
        assert chunk.dataset_snapshot_id == document.dataset_snapshot_id
        assert chunk.scenario_id == document.scenario_id
        assert chunk.document_timestamp == document.document_timestamp
        assert chunk.source_category == document.source_category
        assert chunk.provenance.transformation_chain == ["generated", f"chunked:v{config.version}"]


def test_chunk_schema_never_carries_evaluation_only_fields() -> None:
    assert_no_evaluation_only_fields(set(EvidenceChunk.model_fields.keys()))
