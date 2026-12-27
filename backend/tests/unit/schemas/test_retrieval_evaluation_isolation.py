"""Evaluation-truth isolation tests (ADR-0013, plan sections K/Z, Task
5A-1's "schema/serialization" layer of the four-layer leakage test).

Later layers (persistence query-shape, bundle-construction, API DTOs) are
explicitly out of scope for this task -- they belong to Tasks 5A-2B, 5A-3,
and 5A-5 respectively. Task 5A-2B's own layer-2 (persistence query-shape)
test now lives in ``tests/contract/test_retrieval_run_repositories.py``
(``test_postgres_retrieval_repositories_module_never_references_ground_truth_labels``),
since that task exists now; the 5A-3/5A-5 layers still do not.
"""

import ast
import inspect
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.schemas import evidence_corpus
from app.schemas.evidence_corpus import EvidenceChunk, EvidenceCorpusManifest, EvidenceDocument
from app.schemas.metadata_visibility import assert_no_evaluation_only_fields
from app.schemas.retrieval_evaluation import RetrievalGroundTruthLabel
from synthetic_data.generators.evidence_corpus_generator import (
    EvidenceCorpusGenerationResult,
    EvidenceCorpusGeneratorConfig,
    generate_evidence_corpus,
)
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.unit.schemas.factories import make_chunking_config, make_retrieval_ground_truth_label

_DATASET_SNAPSHOT_ID = UUID("33333333-3333-4333-8333-333333333333")

_LEAK_PHRASES = (
    "ground truth",
    "expected answer",
    "supporting evidence",
    "contradicting evidence",
)


def _build_config() -> EvidenceCorpusGeneratorConfig:
    return EvidenceCorpusGeneratorConfig(
        documents_per_scenario_range=(2, 3),
        config_version="v1",
        chunking=make_chunking_config(),
    )


def test_retrieval_ground_truth_label_constructs() -> None:
    label = make_retrieval_ground_truth_label()
    assert label.is_synthetic is True


def test_retrieval_ground_truth_label_is_frozen() -> None:
    label = make_retrieval_ground_truth_label()
    field_name = next(iter(type(label).model_fields))
    with pytest.raises(ValidationError):
        setattr(label, field_name, getattr(label, field_name))


def test_retrieval_ground_truth_label_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        make_retrieval_ground_truth_label(unexpected_field="nope")


def test_evidence_corpus_module_does_not_import_retrieval_evaluation() -> None:
    """Structural import-direction check, mirroring the generator's own
    import-boundary test technique: evidence_corpus.py must never
    reference retrieval_evaluation.py, so nothing in EvidenceDocument's or
    EvidenceChunk's own module can accidentally leak evaluation truth.

    AST-based (not a naive substring search): the module's own docstring
    legitimately *mentions* "retrieval_evaluation.py" in prose explaining
    this isolation, so a plain ``"retrieval_evaluation" not in source``
    check would false-positive on its own documentation. This checks only
    actual import statements.
    """
    tree = ast.parse(inspect.getsource(evidence_corpus))
    imported_modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported_modules.add(node.module)

    assert not any("retrieval_evaluation" in module_name for module_name in imported_modules)


def test_ground_truth_field_names_never_appear_on_retrievable_schemas() -> None:
    assert_no_evaluation_only_fields(set(EvidenceDocument.model_fields.keys()))
    assert_no_evaluation_only_fields(set(EvidenceChunk.model_fields.keys()))
    assert_no_evaluation_only_fields(set(EvidenceCorpusManifest.model_fields.keys()))


def test_ground_truth_field_names_never_appear_in_serialized_document_or_chunk() -> None:
    scenarios = generate_dataset(seed=41, count=2)
    result = generate_evidence_corpus(scenarios, _DATASET_SNAPSHOT_ID, _build_config(), seed=41)

    ground_truth_only_keys = {"label_id", "relevance_label", "rationale"}
    for document in result.documents:
        assert ground_truth_only_keys.isdisjoint(document.model_dump().keys())
    for chunk in result.chunks:
        assert ground_truth_only_keys.isdisjoint(chunk.model_dump().keys())


def test_generator_result_keeps_ground_truth_labels_in_a_separate_list() -> None:
    scenarios = generate_dataset(seed=42, count=2)
    result = generate_evidence_corpus(scenarios, _DATASET_SNAPSHOT_ID, _build_config(), seed=42)

    assert isinstance(result, EvidenceCorpusGenerationResult)
    assert isinstance(result.documents, list)
    assert isinstance(result.chunks, list)
    assert isinstance(result.ground_truth_labels, list)
    assert all(isinstance(item, EvidenceDocument) for item in result.documents)
    assert all(isinstance(item, EvidenceChunk) for item in result.chunks)
    assert all(isinstance(item, RetrievalGroundTruthLabel) for item in result.ground_truth_labels)
    # id() comparison rather than `is not` across differently-typed lists,
    # so mypy does not flag a non-overlapping identity check.
    assert id(result.documents) != id(result.chunks)
    assert id(result.chunks) != id(result.ground_truth_labels)
    assert result.ground_truth_labels  # non-empty: labels were actually produced


def test_generated_evidence_document_content_contains_no_ground_truth_wording() -> None:
    scenarios = generate_dataset(seed=43, count=8)
    result = generate_evidence_corpus(scenarios, _DATASET_SNAPSHOT_ID, _build_config(), seed=43)

    for document in result.documents:
        lowered = document.content.lower()
        for phrase in _LEAK_PHRASES:
            assert phrase not in lowered, f"leak phrase {phrase!r} found in {document.content!r}"
