"""Phase 7 Task 7B -- deterministic case-construction tests (companion
plan section H.17, items 1-9)."""

import ast
import inspect

import pytest
from pydantic import ValidationError

from app.analyst_evaluation import cases as cases_module
from app.analyst_evaluation.cases import (
    CASE_SET_ID,
    CASE_SET_VERSION,
    DEFAULT_SEED,
    AnalystEvaluationCase,
    AnalystEvaluationCaseSeed,
    build_case_set,
)
from app.schemas.claims import AnalysisClaim
from app.schemas.enums import ExplanationKind

_ALLOWED_TOP_LEVEL_IMPORT_MODULES = {
    "itertools",
    "uuid",
    "collections.abc",
    "typing",
    "datetime",
    "pydantic",
    "app.claims.citation",
    "app.claims.review_packet",
    "app.schemas.claims",
    "app.schemas.enums",
    "app.schemas.evidence_corpus",
    "app.schemas.explanation",
    "app.schemas.provenance",
    "app.schemas.retrieval",
    "app.schemas.scenario",
    "app.scoring.rules",
    "app.scoring.ruleset",
    "synthetic_data.generators.evidence_corpus_generator",
    "synthetic_data.generators.scenario_generator",
}


def _named_case(
    case_seeds: tuple[AnalystEvaluationCaseSeed, ...], slug_role: str
) -> AnalystEvaluationCaseSeed:
    """Locates a case within a built set by matching one of its own
    deterministically derived ids -- avoids depending on ``build_case_set``
    returning cases in a documented order beyond what item 4 already
    checks."""
    for case_seed in case_seeds:
        if cases_module._derive_id(slug_role, "case") == case_seed.case.case_id:
            return case_seed
    raise AssertionError(f"no case found for slug {slug_role!r}")


def test_build_case_set_is_deterministic() -> None:
    first = build_case_set()
    second = build_case_set()
    assert [seed.model_dump_json() for seed in first] == [
        seed.model_dump_json() for seed in second
    ]


def test_case_ids_are_stable_across_reordering() -> None:
    first_via_deterministic = cases_module._build_deterministic_rules_case_seed(
        case_slug="supported_narrative", seed=DEFAULT_SEED + 1, supporting_chunk_count=2
    )
    second_via_deterministic = cases_module._build_deterministic_rules_case_seed(
        case_slug="supported_narrative", seed=DEFAULT_SEED + 1, supporting_chunk_count=2
    )
    assert first_via_deterministic.case.case_id == second_via_deterministic.case.case_id


def test_case_id_matches_pinned_literal_value() -> None:
    case_seeds = build_case_set()
    supported_narrative = _named_case(case_seeds, "supported_narrative")
    assert str(supported_narrative.case.case_id) == "ba7e69d3-abff-542f-bf11-23b31747d8c1"


def test_no_duplicate_case_ids() -> None:
    case_seeds = build_case_set()
    case_ids = [seed.case.case_id for seed in case_seeds]
    assert len(case_ids) == len(set(case_ids))


def test_no_duplicate_case_ids_raises_on_hand_constructed_duplicate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercises ``build_case_set()``'s own internal invariant check
    directly: forces the ``sparse_evidence`` builder to return a duplicate
    of the ``supported_narrative`` case and confirms ``build_case_set()``
    itself raises, rather than only checking that a hand-assembled list
    outside the function would be detectably non-unique."""

    def _duplicate_builder(*, case_slug: str, seed: int) -> object:
        return cases_module._build_deterministic_rules_case_seed(
            case_slug="supported_narrative", seed=DEFAULT_SEED + 1, supporting_chunk_count=2
        )

    monkeypatch.setattr(cases_module, "_build_sparse_evidence_case_seed", _duplicate_builder)
    with pytest.raises(ValueError, match="duplicate case_id"):
        build_case_set()


def test_case_set_id_and_version_are_uniform() -> None:
    case_seeds = build_case_set()
    case_set_ids = {seed.case.case_set_id for seed in case_seeds}
    case_set_versions = {seed.case.case_set_version for seed in case_seeds}
    assert case_set_ids == {CASE_SET_ID}
    assert case_set_versions == {CASE_SET_VERSION}


def test_seed_changes_case_content_deterministically() -> None:
    first = cases_module._build_deterministic_rules_case_seed(
        case_slug="supported_narrative", seed=1, supporting_chunk_count=2
    )
    second = cases_module._build_deterministic_rules_case_seed(
        case_slug="supported_narrative", seed=2, supporting_chunk_count=2
    )
    first_packet_json = first.human_review_packet.model_dump_json()
    second_packet_json = second.human_review_packet.model_dump_json()
    assert first_packet_json != second_packet_json

    first_repeat = cases_module._build_deterministic_rules_case_seed(
        case_slug="supported_narrative", seed=1, supporting_chunk_count=2
    )
    assert first_packet_json == first_repeat.human_review_packet.model_dump_json()


_SUPPORT_LEVEL_RANK = {"high": 3, "medium": 2, "low": 1, "unknown": 0}


def _highest_support_claim(claims: tuple[AnalysisClaim, ...]) -> AnalysisClaim:
    """Mirrors ``app.analyst.verifier._claim_sort_key`` exactly (support_level
    descending, citation count descending, claim_id ascending) so this test
    checks the same claim ``REQUIRED_CITATION_PRESENCE`` would."""
    return sorted(
        claims,
        key=lambda claim: (
            -_SUPPORT_LEVEL_RANK[claim.support_level.value],
            -(len(claim.supporting_citation_ids) + len(claim.contradicting_citation_ids)),
            claim.claim_id,
        ),
    )[0]


def test_case_categories_present() -> None:
    case_seeds = build_case_set()

    supported_narrative = _named_case(case_seeds, "supported_narrative")
    top_claim = _highest_support_claim(supported_narrative.claims)
    assert len(top_claim.supporting_citation_ids) >= 1

    abstention_required = _named_case(case_seeds, "abstention_required")
    assert abstention_required.human_review_packet.should_abstain is True

    required_citation_boundary = _named_case(case_seeds, "required_citation_boundary")
    boundary_top_claim = _highest_support_claim(required_citation_boundary.claims)
    assert len(boundary_top_claim.supporting_citation_ids) >= 1


def test_abstention_case_uses_logistic_regression_kind() -> None:
    case_seeds = build_case_set()
    abstention_required = _named_case(case_seeds, "abstention_required")

    assert abstention_required.explanation.explanation_kind == ExplanationKind.LOGISTIC_REGRESSION
    assert abstention_required.explanation.should_abstain is True
    assert abstention_required.explanation.abstention_reason_codes
    assert abstention_required.human_review_packet.should_abstain is True

    assert abstention_required.rule_explanation_components == ()
    assert abstention_required.feature_contributions != ()


def test_non_abstention_cases_use_deterministic_rules_kind() -> None:
    case_seeds = build_case_set()
    for slug in ("supported_narrative", "required_citation_boundary", "sparse_evidence"):
        case_seed = _named_case(case_seeds, slug)
        assert case_seed.explanation.explanation_kind == ExplanationKind.DETERMINISTIC_RULES
        assert case_seed.explanation.assessment_id is not None
        assert len(case_seed.rule_explanation_components) == 5
        assert case_seed.feature_contributions == ()


def test_assessment_id_is_deterministic_across_calls() -> None:
    first = build_case_set()
    second = build_case_set()
    for slug in ("supported_narrative", "required_citation_boundary", "sparse_evidence"):
        first_case = _named_case(first, slug)
        second_case = _named_case(second, slug)
        assert first_case.explanation.assessment_id == second_case.explanation.assessment_id
        for first_claim, second_claim in zip(
            first_case.claims, second_case.claims, strict=True
        ):
            assert first_claim.assessment_id == second_claim.assessment_id
        assert (
            first_case.human_review_packet.assessment_id
            == second_case.human_review_packet.assessment_id
        )


def test_abstention_case_model_identity_is_deterministic_across_calls() -> None:
    first = _named_case(build_case_set(), "abstention_required")
    second = _named_case(build_case_set(), "abstention_required")

    assert first.explanation.model_id == second.explanation.model_id
    assert first.explanation.training_run_id == second.explanation.training_run_id
    assert [fc.feature_contribution_id for fc in first.feature_contributions] == [
        fc.feature_contribution_id for fc in second.feature_contributions
    ]


def test_case_seed_bundle_is_internally_consistent() -> None:
    for case_seed in build_case_set():
        packet = case_seed.human_review_packet
        assert packet.explanation_id == case_seed.explanation.explanation_id
        assert packet.evidence_bundle_id == case_seed.evidence_bundle.bundle_id

        citation_ids = {citation.citation_id for citation in case_seed.citations}
        for claim in case_seed.claims:
            for citation_id in [*claim.supporting_citation_ids, *claim.contradicting_citation_ids]:
                assert citation_id in citation_ids

        chunk_ids = {item.evidence_chunk_id for item in case_seed.evidence_bundle.items}
        for citation in case_seed.citations:
            assert citation.chunk_id in chunk_ids

        for component in case_seed.rule_explanation_components:
            assert component.explanation_id == case_seed.explanation.explanation_id
        for contribution in case_seed.feature_contributions:
            assert contribution.explanation_id == case_seed.explanation.explanation_id


def test_no_network_db_or_provider_call() -> None:
    tree = ast.parse(inspect.getsource(cases_module))
    imported_modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported_modules.add(node.module)

    offending = {
        module
        for module in imported_modules
        if module not in _ALLOWED_TOP_LEVEL_IMPORT_MODULES
    }
    assert not offending, f"cases.py imports unexpected module(s): {offending}"


def test_frozen_and_extra_forbidden() -> None:
    case_seeds = build_case_set()
    case = case_seeds[0].case
    seed = case_seeds[0]

    with pytest.raises(ValidationError):
        case.case_set_version = "2"
    with pytest.raises(ValidationError):
        seed.explanation = seed.explanation

    with pytest.raises(ValidationError):
        AnalystEvaluationCase(
            case_id=case.case_id,
            case_set_id=case.case_set_id,
            case_set_version=case.case_set_version,
            seed=case.seed,
            human_review_packet_id=case.human_review_packet_id,
            provenance=case.provenance,
            unexpected_field="nope",  # type: ignore[call-arg]
        )
