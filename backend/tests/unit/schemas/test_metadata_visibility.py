"""Tests for backend/app/schemas/metadata_visibility.py (ADR-0013, plan
section Z, Task 5A-1)."""

import pytest

from app.schemas.enums import MetadataVisibility
from app.schemas.evidence_corpus import EvidenceChunk, EvidenceCorpusManifest, EvidenceDocument
from app.schemas.metadata_visibility import (
    EVALUATION_ONLY_FIELD_NAMES,
    EVIDENCE_CORPUS_FIELD_VISIBILITY,
    assert_no_evaluation_only_fields,
)


def test_assert_no_evaluation_only_fields_passes_for_evidence_document() -> None:
    assert_no_evaluation_only_fields(set(EvidenceDocument.model_fields.keys()))


def test_assert_no_evaluation_only_fields_passes_for_evidence_chunk() -> None:
    assert_no_evaluation_only_fields(set(EvidenceChunk.model_fields.keys()))


def test_assert_no_evaluation_only_fields_passes_for_evidence_corpus_manifest() -> None:
    assert_no_evaluation_only_fields(set(EvidenceCorpusManifest.model_fields.keys()))


def test_assert_no_evaluation_only_fields_actually_detects_a_leak() -> None:
    """The helper is not a no-op: feeding it a field-name set that
    contains an evaluation-only field name must raise."""
    with pytest.raises(AssertionError):
        assert_no_evaluation_only_fields({"content", "relevance_label"})


def test_registry_contains_known_retrievable_and_filterable_fields() -> None:
    assert MetadataVisibility.RETRIEVABLE in EVIDENCE_CORPUS_FIELD_VISIBILITY["content"]
    assert MetadataVisibility.FILTERABLE in EVIDENCE_CORPUS_FIELD_VISIBILITY["scenario_id"]
    assert MetadataVisibility.ADMINISTRATIVE in EVIDENCE_CORPUS_FIELD_VISIBILITY["seed"]


def test_registry_field_names_are_a_subset_of_the_three_schemas() -> None:
    known_fields = (
        set(EvidenceDocument.model_fields.keys())
        | set(EvidenceChunk.model_fields.keys())
        | set(EvidenceCorpusManifest.model_fields.keys())
    )
    assert set(EVIDENCE_CORPUS_FIELD_VISIBILITY.keys()) <= known_fields


def test_evaluation_only_field_names_never_registered_as_visible() -> None:
    assert EVALUATION_ONLY_FIELD_NAMES.isdisjoint(EVIDENCE_CORPUS_FIELD_VISIBILITY.keys())


# Pure identifier/foreign-key and structural bookkeeping fields (primary
# keys, FKs, offsets, counters) that ADR-0013 section Z's classification
# lists (Retrievable/Filterable/Evaluation-only/Administrative) never
# mention at all -- they are always implicitly returned to identify or
# navigate a record and are outside the visibility-classification
# framework entirely, not an oversight in the registry. Kept as an
# explicit, narrow, hand-maintained set (mirroring
# ``EVALUATION_ONLY_FIELD_NAMES``'s convention) so the completeness check
# below is a real check over every field the framework actually applies
# to, not a vacuous one.
_STRUCTURAL_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "evidence_document_id",
        "evidence_chunk_id",
        "evidence_corpus_id",
        "manifest_id",
        "chunk_index",
        "start_char",
        "end_char",
        "related_entity_ids",
        "related_evidence_item_ids",
        "scenario_ids",
        "document_count",
        "chunk_count",
        "created_at",
    }
)


def test_registry_covers_every_classifiable_field_not_only_a_subset() -> None:
    """The registry must not just be a subset of real schema fields (the
    test above) -- it must also cover every one of them that ADR-0013
    section Z actually classifies, so a field silently added to
    ``EVIDENCE_CORPUS_FIELD_VISIBILITY``'s owning schema without a
    corresponding registry entry is caught rather than passing silently."""
    known_fields = (
        set(EvidenceDocument.model_fields.keys())
        | set(EvidenceChunk.model_fields.keys())
        | set(EvidenceCorpusManifest.model_fields.keys())
    )
    classifiable_fields = known_fields - _STRUCTURAL_FIELD_NAMES
    missing = classifiable_fields - set(EVIDENCE_CORPUS_FIELD_VISIBILITY.keys())
    assert not missing, f"field(s) missing a MetadataVisibility classification: {missing}"
