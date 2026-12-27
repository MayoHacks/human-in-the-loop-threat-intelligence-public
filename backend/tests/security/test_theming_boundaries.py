"""Automated backstop for docs/adr/0006's mandatory scenario-theming
boundaries. The primary control is hand-authored, reviewed templates
(there is no LLM in this phase) -- this test just guards against an
obviously prescriptive/operational keyword slipping into a template."""

from uuid import UUID

from app.schemas import Scenario
from app.schemas.content_safety import BANNED_OPERATIONAL_SUBSTRINGS as _BANNED_SUBSTRINGS
from app.schemas.enums import EvidenceDocumentType
from synthetic_data.generators.evidence_corpus_generator import (
    EvidenceCorpusGeneratorConfig,
    generate_evidence_corpus,
)
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.unit.schemas.factories import make_chunking_config


def _all_text_fields(scenario: Scenario) -> list[str]:
    texts = [scenario.title, scenario.assessment.narrative]
    for entity in scenario.entities:
        texts.append(entity.display_name)
        if entity.description is not None:
            texts.append(entity.description)
    for record in scenario.source_records:
        texts.append(record.raw_content)
    for event in scenario.observed_events:
        texts.append(event.summary)
    for evidence in scenario.evidence_items:
        texts.append(evidence.content)
    for factor in scenario.assessment.risk_factors:
        texts.append(factor.description)
    return texts


def test_generated_output_contains_no_banned_operational_content() -> None:
    scenarios = generate_dataset(seed=13, count=24)
    for scenario in scenarios:
        for text in _all_text_fields(scenario):
            lowered = text.lower()
            for banned in _BANNED_SUBSTRINGS:
                assert banned not in lowered, f"banned substring {banned!r} found in {text!r}"


def test_generated_assessments_recommend_no_autonomous_response() -> None:
    scenarios = generate_dataset(seed=13, count=6)
    for scenario in scenarios:
        assert "no autonomous response" in scenario.assessment.narrative.lower()
        assert scenario.assessment.human_approved is False


def test_evidence_corpus_generator_output_contains_no_banned_operational_content() -> None:
    """End-to-end content-safety scan of the real Phase 5A evidence-corpus
    generator (ADR-0013, plan section B, resolves the content-level safety
    backstop for EvidenceDocument/EvidenceChunk content). Mirrors
    test_generated_output_contains_no_banned_operational_content's pattern
    exactly, applied to the new sibling generator instead of the Phase 1
    scenario generator."""
    scenarios = generate_dataset(seed=13, count=30)
    config = EvidenceCorpusGeneratorConfig(
        documents_per_scenario_range=(4, 6),
        config_version="v1",
        chunking=make_chunking_config(),
    )
    dataset_snapshot_id = UUID("33333333-3333-4333-8333-333333333333")

    result = generate_evidence_corpus(scenarios, dataset_snapshot_id, config, seed=13)

    # Fixed seed/config/scenario-count deterministically produce all 5
    # EvidenceDocumentType values -- confirmed, not merely assumed, so this
    # test actually covers every document type it claims to.
    document_types_seen = {document.document_type for document in result.documents}
    assert document_types_seen == set(EvidenceDocumentType)

    for document in result.documents:
        lowered = document.content.lower()
        for banned in _BANNED_SUBSTRINGS:
            assert banned not in lowered, (
                f"banned substring {banned!r} found in {document.content!r}"
            )

    for chunk in result.chunks:
        lowered = chunk.content.lower()
        for banned in _BANNED_SUBSTRINGS:
            assert banned not in lowered, f"banned substring {banned!r} found in {chunk.content!r}"


def test_explanation_output_contains_no_banned_operational_or_causal_content() -> None:
    """Lint-style CI scan, extended for Task 5A-4A (ADR-0013, plan section
    H's causal-language enforcement paragraph): a real, generated
    explanation packet for both families is scanned against the shared
    denylist (which now also carries the causal-phrase sub-list) --
    retained as an additional, redundant backstop, not a replacement for
    the schema-level ``NonActionableText`` construction-time guard
    (``tests/unit/schemas/test_explanation_schema.py``)."""
    from app.explanation.logistic_explainer import compute_explanation
    from app.explanation.rules_explainer import compute_rule_explanation
    from app.training.predictor_adapter import TrainedModelPredictorAdapter
    from tests.fixtures.explanation.logistic_explanation_fixtures import (
        build_fixture_predictor_input,
        build_uncalibrated_model,
    )
    from tests.fixtures.explanation.rules_explanation_fixtures import (
        build_adversarial_affiliation_assessment,
    )

    adapter = TrainedModelPredictorAdapter(build_uncalibrated_model())
    detail = adapter.explain(build_fixture_predictor_input())
    logistic_explanation = compute_explanation(detail)

    logistic_texts = list(logistic_explanation.feature_contribution_sentences)
    if logistic_explanation.calibration_support_note is not None:
        logistic_texts.append(logistic_explanation.calibration_support_note)
    if logistic_explanation.abstention_rationale is not None:
        logistic_texts.append(logistic_explanation.abstention_rationale)

    rules_explanation = compute_rule_explanation(build_adversarial_affiliation_assessment())
    rules_texts = [rules_explanation.review_status_rationale] + [
        component.description for component in rules_explanation.components
    ]

    for text in logistic_texts + rules_texts:
        lowered = text.lower()
        for banned in _BANNED_SUBSTRINGS:
            assert banned not in lowered, f"banned substring {banned!r} found in {text!r}"
