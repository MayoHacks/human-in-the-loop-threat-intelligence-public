"""Phase 7 Task 7B -- evaluation-truth isolation tests (ADR-0015 D1,
companion plan section H.17, items 10-13a).

Mirrors ``backend/tests/unit/schemas/test_retrieval_evaluation_isolation.py``'s
established isolation-test technique (AST-based import-direction checks,
``assert_no_evaluation_only_fields``, a local leak-phrase scan) for the
new ``app.analyst_evaluation`` package.
"""

import ast
import inspect

from app.analyst_evaluation import cases as cases_module
from app.analyst_evaluation.cases import (
    AnalystEvaluationCase,
    AnalystEvaluationCaseSeed,
    build_case_set,
)
from app.schemas.claims import AnalysisClaim as AnalysisClaimSchema
from app.schemas.claims import AnalysisClaimText, EvidenceCitation, HumanReviewPacket
from app.schemas.explanation import RuleExplanationComponent
from app.schemas.metadata_visibility import assert_no_evaluation_only_fields
from app.schemas.validators import NonActionableText, SafeText

# Duplicated locally rather than imported: _LEAK_PHRASES in
# test_retrieval_evaluation_isolation.py is a private, non-exported
# module-level constant of a sibling test module, not a shared importable
# one (H.17 item 13's own note).
_LEAK_PHRASES = (
    "ground truth",
    "expected answer",
    "supporting evidence",
    "contradicting evidence",
)

# Schemas whose constructors -- if called directly from cases.py's own
# source -- must never receive a string literal/f-string for one of these
# safety-validated free-text field names (item 13a).
_SAFETY_VALIDATED_FIELD_NAMES_BY_SCHEMA: dict[str, frozenset[str]] = {
    "AnalysisClaim": frozenset({"claim_text"}),
    "EvidenceCitation": frozenset({"quoted_excerpt"}),
    "HumanReviewPacket": frozenset({"rationale"}),
    "RuleExplanationComponent": frozenset({"description"}),
    "ExplanationPacket": frozenset({"abstention_rationale"}),
}


def _imported_module_names(source: str) -> set[str]:
    tree = ast.parse(source)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            names.add(node.module)
    return names


def test_evaluation_only_field_names_extended_for_analyst_case() -> None:
    assert_no_evaluation_only_fields(set(AnalystEvaluationCase.model_fields.keys()))
    assert_no_evaluation_only_fields(set(AnalystEvaluationCaseSeed.model_fields.keys()))


def test_cases_module_never_imports_retrieval_evaluation_schema() -> None:
    source = inspect.getsource(cases_module)
    imported = _imported_module_names(source)
    assert not any("retrieval_evaluation" in module_name for module_name in imported)


def test_cases_module_never_accesses_ground_truth_labels_attribute() -> None:
    tree = ast.parse(inspect.getsource(cases_module))
    offending = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr == "ground_truth_labels"
    ]
    assert not offending, "cases.py must never access .ground_truth_labels"


def test_generated_case_content_contains_no_ground_truth_wording() -> None:
    for case_seed in build_case_set():
        texts: list[str] = [case_seed.human_review_packet.model_dump_json()]
        texts.extend(claim.claim_text for claim in case_seed.claims)
        texts.extend(citation.quoted_excerpt for citation in case_seed.citations)
        for text in texts:
            lowered = text.lower()
            for phrase in _LEAK_PHRASES:
                assert phrase not in lowered, f"leak phrase {phrase!r} found in {text!r}"


def test_cases_module_never_hand_authors_safety_validated_text() -> None:
    """AST scan of ``cases.py``'s own source: no constructor call for a
    schema carrying a safety-validated free-text field
    (``AnalysisClaimText``/``SafeText``/``NonActionableText``) may pass a
    string literal or f-string directly for that field -- every such value
    must be a name/attribute/subscript reference instead (sourced from
    ``app.claims.templates`` output or a reused generator's own content).

    This proves only that ``cases.py``'s own source contains no such
    literal -- it does not, and cannot, prove universal real-world-entity
    absence; that is a bounded, mechanical check, not a safety guarantee.
    """
    tree = ast.parse(inspect.getsource(cases_module))
    violations: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        schema_name = node.func.id
        field_names = _SAFETY_VALIDATED_FIELD_NAMES_BY_SCHEMA.get(schema_name)
        if field_names is None:
            continue
        for keyword in node.keywords:
            if keyword.arg not in field_names:
                continue
            is_string_literal = isinstance(keyword.value, ast.Constant) and isinstance(
                keyword.value.value, str
            )
            is_fstring = isinstance(keyword.value, ast.JoinedStr)
            if is_string_literal or is_fstring:
                violations.append(f"{schema_name}(.., {keyword.arg}=<literal>)")
    assert not violations, f"hand-authored safety-validated text found: {violations}"


def test_safety_validated_field_registry_matches_real_schema_types() -> None:
    """Confirms the field-name registry above stays accurate against the
    real schema types it names -- a stale entry here would silently defeat
    the AST scan above."""
    assert "claim_text" in AnalysisClaimSchema.model_fields
    assert "quoted_excerpt" in EvidenceCitation.model_fields
    assert "rationale" in HumanReviewPacket.model_fields
    assert "description" in RuleExplanationComponent.model_fields
    # AnalysisClaimText/SafeText/NonActionableText are the safety-validated
    # annotated types this test's docstring names -- imported here only to
    # keep the module-level import list honest about what it depends on.
    assert AnalysisClaimText is not None
    assert SafeText is not None
    assert NonActionableText is not None
