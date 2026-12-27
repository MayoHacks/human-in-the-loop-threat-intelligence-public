"""Unit tests for ``app.retrieval.query`` (ADR-0013, Task 5A-3, plan
sections F/K/S).

Includes the required structural rejection test proving a
``RetrievalGroundTruthLabel``-shaped input cannot be accepted by
``build_retrieval_query``'s signature or by ``RetrievalQuery`` itself, the
Blocker-3-resolved bundle-construction evaluation-truth-isolation test
(field-name-absence check against ``EVALUATION_ONLY_FIELD_NAMES`` for
``RetrievalQuery``/``RankedEvidenceItem``), and the corrected-scope
Blocker-3 gate-closure test that recursively inspects a real, production-
constructed ``EvidenceBundle.model_dump()`` for evaluation-only leakage at
any nesting depth.
"""

import inspect
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.adapters.postgres.retrieval_mappers import recompute_bundle_checksum
from app.retrieval.lexical import rank_chunks
from app.retrieval.query import QUERY_CONSTRUCTION_VERSION, RetrievalQuery, build_retrieval_query
from app.schemas.enums import EvidentiaryStance
from app.schemas.metadata_visibility import (
    EVALUATION_ONLY_FIELD_NAMES,
    assert_no_evaluation_only_fields,
)
from app.schemas.retrieval import EvidenceBundle, RankedEvidenceItem, RetrievalFilterSpecification
from app.schemas.retrieval_evaluation import RetrievalGroundTruthLabel
from app.schemas.scenario import Scenario
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.fixtures.retrieval.bm25_fixtures import (
    FIXTURE_DATASET_SNAPSHOT_ID,
    FIXTURE_SCENARIO_ID,
    build_fixture_corpus,
)
from tests.unit.schemas.factories import (
    make_evidence_bundle,
    make_provenance,
    make_retrieval_ground_truth_label,
    make_retrieval_run,
)

_SAMPLE_TIME = datetime(2026, 1, 1, tzinfo=UTC)

# Additional evaluation-truth concept aliases that do not exist as real
# fields anywhere today, but must still never appear in a serialized
# EvidenceBundle if something regresses (Blocker-3 gate-closure record,
# plan section AA). Built by extending the imported, canonical
# EVALUATION_ONLY_FIELD_NAMES rather than hand-duplicating its members.
PROHIBITED_EVALUATION_CONCEPT_NAMES: frozenset[str] = EVALUATION_ONLY_FIELD_NAMES | frozenset(
    {
        "relevance_judgment",
        "relevance_judgments",
        "ideal_rank",
        "ideal_ranking",
        "expected_result_membership",
        "expected_citations",
        "expected_support_labels",
        "expected_contradiction_labels",
        "benchmark_truth",
        "evaluation_truth",
        "ground_truth_classification",
        "hidden_scenario_truth",
    }
)

# Fixed ids for the deterministic EvidenceBundle-leakage test below --
# deliberately not uuid4() so the test has no unseeded randomness.
_BUNDLE_ID = UUID("b0000000-0000-4000-8000-000000000001")
_RETRIEVAL_RUN_ID = UUID("b0000000-0000-4000-8000-000000000002")
_RETRIEVAL_CONFIGURATION_ID = UUID("b0000000-0000-4000-8000-000000000003")


def _collect_all_dict_keys(value: object) -> set[str]:
    """Recursively collects every dict key present at any nesting depth of
    ``value``: walks into nested dicts, and into list elements that are
    themselves dicts or lists. Used to inspect a serialized
    ``EvidenceBundle.model_dump()`` for a leaked evaluation-only field
    embedded at any depth (e.g. inside ``items`` or ``provenance``), not
    just at the top level."""
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, nested in value.items():
            keys.add(key)
            keys |= _collect_all_dict_keys(nested)
    elif isinstance(value, list):
        for element in value:
            keys |= _collect_all_dict_keys(element)
    return keys


def _build_real_evidence_bundle() -> EvidenceBundle:
    """Constructs a real, valid, checksum-correct ``EvidenceBundle``
    (fixed ids/timestamps, no unseeded randomness) through the actual
    production ``EvidenceBundle`` constructor (via ``make_evidence_bundle``,
    confirmed to build the real production type, not a stand-in). Mirrors
    how ``CreateEvidenceBundleForScenario`` builds one in production: the
    bundle-level ``dataset_snapshot_id``/``scenario_id`` match the fixture
    corpus chunks' own ownership fields, and the checksum is genuinely
    recomputed (not the factory's placeholder)."""
    corpus = build_fixture_corpus()
    chunk_a, chunk_c = corpus[1], corpus[2]
    provenance = make_provenance(retrieved_or_ingested_at=_SAMPLE_TIME)
    items = [
        RankedEvidenceItem(
            evidence_chunk_id=chunk_a.evidence_chunk_id,
            evidence_document_id=chunk_a.evidence_document_id,
            rank=0,
            score=1.6522630090770627,
            classification=EvidentiaryStance.NEUTRAL,
        ),
        RankedEvidenceItem(
            evidence_chunk_id=chunk_c.evidence_chunk_id,
            evidence_document_id=chunk_c.evidence_document_id,
            rank=1,
            score=0.4700036292457356,
            classification=EvidentiaryStance.NEUTRAL,
        ),
    ]
    run = make_retrieval_run(
        retrieval_run_id=_RETRIEVAL_RUN_ID,
        retrieval_configuration_id=_RETRIEVAL_CONFIGURATION_ID,
        dataset_snapshot_id=FIXTURE_DATASET_SNAPSHOT_ID,
        scenario_id=FIXTURE_SCENARIO_ID,
        provenance=provenance,
        created_at=_SAMPLE_TIME,
    )
    bundle = make_evidence_bundle(
        bundle_id=_BUNDLE_ID,
        dataset_snapshot_id=FIXTURE_DATASET_SNAPSHOT_ID,
        scenario_id=FIXTURE_SCENARIO_ID,
        retrieval_configuration_id=_RETRIEVAL_CONFIGURATION_ID,
        retrieval_run_id=_RETRIEVAL_RUN_ID,
        items=items,
        provenance=provenance,
        created_at=_SAMPLE_TIME,
    )
    checksum = recompute_bundle_checksum(run, items, bundle)
    return bundle.model_copy(update={"checksum": checksum})


def _scenario() -> Scenario:
    return generate_dataset(seed=7, count=1)[0]


def test_build_retrieval_query_is_deterministic_for_identical_inputs() -> None:
    scenario = _scenario()
    dataset_snapshot_id = uuid4()
    filter_specification = RetrievalFilterSpecification()

    first = build_retrieval_query(
        scenario=scenario,
        dataset_snapshot_id=dataset_snapshot_id,
        filter_specification=filter_specification,
        top_k=5,
        generated_at=_SAMPLE_TIME,
    )
    second = build_retrieval_query(
        scenario=scenario,
        dataset_snapshot_id=dataset_snapshot_id,
        filter_specification=filter_specification,
        top_k=5,
        generated_at=_SAMPLE_TIME,
    )

    assert first.query_id == second.query_id
    assert first.terms == second.terms
    assert first.model_dump() == second.model_dump()


def test_build_retrieval_query_preserves_query_construction_version() -> None:
    scenario = _scenario()
    query = build_retrieval_query(
        scenario=scenario,
        dataset_snapshot_id=uuid4(),
        filter_specification=RetrievalFilterSpecification(),
        top_k=5,
        generated_at=_SAMPLE_TIME,
    )
    assert query.query_construction_version == QUERY_CONSTRUCTION_VERSION


def test_build_retrieval_query_draws_terms_only_from_trusted_assessment_and_timeline_fields() -> (
    None
):
    scenario = _scenario()
    query = build_retrieval_query(
        scenario=scenario,
        dataset_snapshot_id=uuid4(),
        filter_specification=RetrievalFilterSpecification(),
        top_k=5,
        generated_at=_SAMPLE_TIME,
    )
    assert query.terms  # non-empty for a real generated scenario
    assert query.scenario_id == scenario.scenario_id
    assert query.assessment_id == scenario.assessment.assessment_id
    # risk_tier is always the first extracted term.
    assert query.terms[0] == scenario.assessment.risk_tier.value


def test_retrieval_query_rejects_unknown_field() -> None:
    scenario = _scenario()
    query = build_retrieval_query(
        scenario=scenario,
        dataset_snapshot_id=uuid4(),
        filter_specification=RetrievalFilterSpecification(),
        top_k=5,
        generated_at=_SAMPLE_TIME,
    )
    with pytest.raises(ValidationError):
        RetrievalQuery(**{**query.model_dump(), "unexpected_field": "nope"})


def test_retrieval_query_is_frozen() -> None:
    scenario = _scenario()
    query = build_retrieval_query(
        scenario=scenario,
        dataset_snapshot_id=uuid4(),
        filter_specification=RetrievalFilterSpecification(),
        top_k=5,
        generated_at=_SAMPLE_TIME,
    )
    with pytest.raises(ValidationError):
        query.top_k = 999


def test_retrieval_query_rejects_non_positive_top_k() -> None:
    scenario = _scenario()
    with pytest.raises(ValidationError):
        build_retrieval_query(
            scenario=scenario,
            dataset_snapshot_id=uuid4(),
            filter_specification=RetrievalFilterSpecification(),
            top_k=0,
            generated_at=_SAMPLE_TIME,
        )


def test_build_retrieval_query_signature_has_no_evaluation_truth_parameter() -> None:
    """Structural proof that ``build_retrieval_query`` cannot accept a
    ``RetrievalGroundTruthLabel``-shaped input at all: its parameter names
    never overlap ``RetrievalGroundTruthLabel``'s own field names beyond the
    generically-shared ``scenario_id`` (a trusted id every schema in this
    codebase carries, not evaluation-only content)."""
    signature = inspect.signature(build_retrieval_query)
    ground_truth_only_fields = {"label_id", "relevance_label", "rationale", "evidence_chunk_id"}
    assert ground_truth_only_fields.isdisjoint(signature.parameters)


def test_retrieval_query_model_fields_never_carry_an_evaluation_only_field_name() -> None:
    assert_no_evaluation_only_fields(set(RetrievalQuery.model_fields.keys()))


def test_retrieval_query_rejects_a_ground_truth_label_object_directly() -> None:
    """``RetrievalQuery`` (``extra='forbid'``) cannot be constructed from a
    ``RetrievalGroundTruthLabel``'s own field dict -- proves no structural
    overlap lets ground-truth content masquerade as a query."""
    label = make_retrieval_ground_truth_label()
    with pytest.raises(ValidationError):
        RetrievalQuery(**label.model_dump())


def test_bundle_construction_never_leaks_evaluation_only_fields() -> None:
    """Task 5A-3's own layer-3 leakage check (Blocker 3's resolved,
    field-name-absence restatement -- plan sections K/S): constructs a
    ``RetrievalGroundTruthLabel`` fixture via the existing factory, builds a
    real ``EvidenceBundle``-shaped result through this task's own bundle-
    construction path (``build_retrieval_query`` + ``rank_chunks``), and
    asserts neither the resulting items' nor the query's serialized keys
    intersect ``EVALUATION_ONLY_FIELD_NAMES``. Requires no Task 5A-5 code --
    only the pure Task 5A-1 schema and Task 5A-3's own construction path."""
    corpus = build_fixture_corpus()
    ground_truth = make_retrieval_ground_truth_label(evidence_chunk_id=corpus[0].evidence_chunk_id)
    assert isinstance(ground_truth, RetrievalGroundTruthLabel)  # constructed, never read below

    scenario = _scenario()
    query = build_retrieval_query(
        scenario=scenario,
        dataset_snapshot_id=uuid4(),
        filter_specification=RetrievalFilterSpecification(),
        top_k=5,
        generated_at=_SAMPLE_TIME,
    )
    stance = {corpus[0].evidence_document_id: EvidentiaryStance.NEUTRAL}
    result = rank_chunks(query, [corpus[0]], stance)

    assert_no_evaluation_only_fields(set(query.model_dump().keys()))
    for item in result.items:
        assert_no_evaluation_only_fields(set(item.model_dump().keys()))


def test_evidence_bundle_serialization_never_leaks_evaluation_only_content_at_any_depth() -> None:
    """Blocker-3 gate-closure record (plan section AA), corrected scope:
    constructs a real, production ``EvidenceBundle`` (through its actual
    constructor, via ``make_evidence_bundle``) with a non-empty ``items``
    list, real ``provenance``, and a genuinely recomputed checksum, then
    recursively walks ``EvidenceBundle.model_dump()`` at every nesting depth
    (not just top-level keys) and asserts the complete collected key set is
    disjoint from the expanded evaluation-only concept set. Also positively
    asserts the bundle's real, approved operational metadata is still
    present, so this test cannot be satisfied by an empty/degenerate
    bundle."""
    bundle = _build_real_evidence_bundle()
    dumped = bundle.model_dump()

    all_keys = _collect_all_dict_keys(dumped)
    leaked = all_keys & PROHIBITED_EVALUATION_CONCEPT_NAMES
    assert not leaked, (
        f"evaluation-only concept(s) leaked into EvidenceBundle.model_dump() at some "
        f"nesting depth: {leaked}"
    )

    # Positive assertions: the bundle's real, approved operational metadata
    # must still be present -- proving this is a genuine, non-degenerate
    # bundle, not one that merely happens to omit content.
    assert dumped["bundle_id"] == bundle.bundle_id
    assert dumped["retrieval_run_id"] == bundle.retrieval_run_id
    assert dumped["dataset_snapshot_id"] == bundle.dataset_snapshot_id
    assert dumped["scenario_id"] == bundle.scenario_id
    assert dumped["is_synthetic"] is True
    assert dumped["checksum"] == bundle.checksum
    assert dumped["warnings"] == []
    assert "provenance" in dumped and dumped["provenance"]
    assert len(dumped["items"]) == 2  # ordered, non-empty items list
    for expected_item, dumped_item in zip(bundle.items, dumped["items"], strict=True):
        assert dumped_item["evidence_chunk_id"] == expected_item.evidence_chunk_id
        assert dumped_item["evidence_document_id"] == expected_item.evidence_document_id
        assert dumped_item["score"] == expected_item.score
        assert dumped_item["rank"] == expected_item.rank
