"""Contract-validation tests for backend/app/schemas/evidence_corpus.py
and the shared NonActionableText/content-safety validators (ADR-0013,
Task 5A-1)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas.content_safety import BANNED_OPERATIONAL_SUBSTRINGS
from app.schemas.evidence_corpus import ChunkingConfig, EvidenceChunk
from app.schemas.validators import NonActionableText
from tests.unit.schemas.factories import (
    make_chunking_config,
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
)

NAIVE = datetime(2025, 6, 1)
NON_UTC = datetime(2025, 6, 1, tzinfo=timezone(timedelta(hours=5)))


# --- valid construction ---


def test_evidence_document_constructs() -> None:
    document = make_evidence_document()
    assert document.is_synthetic is True


def test_evidence_chunk_constructs() -> None:
    chunk = make_evidence_chunk()
    assert chunk.is_synthetic is True


def test_evidence_corpus_manifest_constructs() -> None:
    manifest = make_evidence_corpus_manifest()
    assert manifest.is_synthetic is True


def test_chunking_config_constructs() -> None:
    config = make_chunking_config()
    assert config.version == "v1"


# --- frozen / immutable ---


@pytest.mark.parametrize(
    "factory",
    [
        make_evidence_document,
        make_evidence_chunk,
        make_evidence_corpus_manifest,
        make_chunking_config,
    ],
)
def test_frozen_models_reject_mutation(factory: object) -> None:
    instance = factory()  # type: ignore[operator]
    field_name = next(iter(type(instance).model_fields))
    with pytest.raises(ValidationError):
        setattr(instance, field_name, getattr(instance, field_name))


# --- extra="forbid" ---


def test_evidence_document_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        make_evidence_document(unexpected_field="nope")


def test_evidence_chunk_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        make_evidence_chunk(unexpected_field="nope")


def test_evidence_corpus_manifest_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        make_evidence_corpus_manifest(unexpected_field="nope")


def test_chunking_config_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        make_chunking_config(unexpected_field="nope")


# --- is_synthetic literal ---


def test_evidence_document_rejects_false_is_synthetic() -> None:
    with pytest.raises(ValidationError):
        make_evidence_document(is_synthetic=False)


def test_evidence_chunk_rejects_false_is_synthetic() -> None:
    with pytest.raises(ValidationError):
        make_evidence_chunk(is_synthetic=False)


def test_evidence_corpus_manifest_rejects_false_is_synthetic() -> None:
    with pytest.raises(ValidationError):
        make_evidence_corpus_manifest(is_synthetic=False)


# --- UtcDatetime wiring ---


def test_evidence_document_rejects_naive_timestamp() -> None:
    with pytest.raises(ValidationError):
        make_evidence_document(document_timestamp=NAIVE)


def test_evidence_document_rejects_non_utc_timestamp() -> None:
    with pytest.raises(ValidationError):
        make_evidence_document(document_timestamp=NON_UTC)


def test_evidence_document_accepts_utc_timestamp() -> None:
    document = make_evidence_document(document_timestamp=datetime(2025, 6, 1, tzinfo=UTC))
    assert document.document_timestamp.tzinfo is not None


def test_evidence_corpus_manifest_rejects_naive_created_at() -> None:
    with pytest.raises(ValidationError):
        make_evidence_corpus_manifest(created_at=NAIVE)


# --- EvidenceDocument.content safety (SafeText + operational-language) ---


def test_evidence_document_content_rejects_real_data_indicator() -> None:
    with pytest.raises(ValidationError):
        make_evidence_document(content="Contact analyst.person@example.com for follow-up.")


def test_evidence_document_content_rejects_operational_language() -> None:
    with pytest.raises(ValidationError):
        make_evidence_document(content="This document contains an attack plan for the site.")


@pytest.mark.parametrize("phrase", BANNED_OPERATIONAL_SUBSTRINGS)
def test_evidence_document_content_rejects_each_banned_phrase(phrase: str) -> None:
    with pytest.raises(ValidationError):
        make_evidence_document(content=f"Analysts noted a reference to {phrase} in the report.")


def test_evidence_document_content_rejects_empty_string() -> None:
    with pytest.raises(ValidationError):
        make_evidence_document(content="")


# --- ChunkingConfig validation ---


def test_chunking_config_rejects_max_not_greater_than_min() -> None:
    with pytest.raises(ValidationError):
        ChunkingConfig(max_chars=10, min_chars=10, overlap_chars=0, version="v1")


def test_chunking_config_rejects_negative_min_chars() -> None:
    with pytest.raises(ValidationError):
        ChunkingConfig(max_chars=100, min_chars=-5, overlap_chars=0, version="v1")


def test_chunking_config_rejects_negative_overlap() -> None:
    with pytest.raises(ValidationError):
        ChunkingConfig(max_chars=100, min_chars=10, overlap_chars=-1, version="v1")


def test_chunking_config_rejects_overlap_at_or_above_max() -> None:
    with pytest.raises(ValidationError):
        ChunkingConfig(max_chars=100, min_chars=10, overlap_chars=100, version="v1")


def test_chunking_config_accepts_valid_bounds() -> None:
    config = ChunkingConfig(max_chars=400, min_chars=50, overlap_chars=20, version="v1")
    assert config.max_chars > config.min_chars


# --- EvidenceChunk char-offset validation ---


def test_evidence_chunk_rejects_end_not_greater_than_start() -> None:
    with pytest.raises(ValidationError):
        make_evidence_chunk(start_char=10, end_char=10)


def test_evidence_chunk_rejects_negative_start() -> None:
    with pytest.raises(ValidationError):
        make_evidence_chunk(start_char=-1, end_char=10)


# --- NonActionableText ---


def test_non_actionable_text_accepts_safe_text() -> None:
    adapter = TypeAdapter(NonActionableText)
    assert adapter.validate_python("A neutral analytic note.") == "A neutral analytic note."


@pytest.mark.parametrize("phrase", BANNED_OPERATIONAL_SUBSTRINGS)
def test_non_actionable_text_rejects_each_denylisted_phrase(phrase: str) -> None:
    adapter = TypeAdapter(NonActionableText)
    with pytest.raises(ValidationError):
        adapter.validate_python(f"This text references {phrase} directly.")


def test_non_actionable_text_rejects_empty_string() -> None:
    adapter = TypeAdapter(NonActionableText)
    with pytest.raises(ValidationError):
        adapter.validate_python("")


# --- sanity: EvidenceChunk type re-export used above ---


def _uses_evidence_chunk_type(chunk: EvidenceChunk) -> bool:
    return isinstance(chunk, EvidenceChunk)


def test_evidence_chunk_type_sanity() -> None:
    assert _uses_evidence_chunk_type(make_evidence_chunk())
