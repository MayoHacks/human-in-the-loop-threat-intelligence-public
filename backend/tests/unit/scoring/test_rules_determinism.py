from app.schemas.assessment import Assessment
from app.schemas.entities import SyntheticEntity
from app.schemas.enums import (
    AffiliationStance,
    CorroborationStatus,
    EventCategory,
    EvidenceReliability,
    ReviewStatus,
)
from app.schemas.evidence import EvidenceItem
from app.schemas.records import ObservedEvent
from app.schemas.review import HumanReview
from app.scoring.rules import compute_assessment
from app.scoring.ruleset import DEFAULT_RULESET, RiskRuleset
from tests.unit.schemas.factories import (
    SAMPLE_TIME,
    make_entity,
    make_evidence_item,
    make_observed_event,
)


def _build_scenario() -> tuple[ObservedEvent, list[EvidenceItem], list[SyntheticEntity]]:
    entity = make_entity(affiliation=AffiliationStance.ADVERSARIAL)
    event = make_observed_event(
        category=EventCategory.FORCE_PROTECTION_ANOMALY, entity_ids=[entity.entity_id]
    )
    evidence = make_evidence_item(
        observed_event_id=event.event_id,
        reliability=EvidenceReliability.HIGH,
        corroboration_status=CorroborationStatus.CORROBORATED,
    )
    return event, [evidence], [entity]


def test_compute_assessment_is_deterministic_for_identical_inputs() -> None:
    event, evidence, entities = _build_scenario()
    first = compute_assessment(event, evidence, entities, generated_at=SAMPLE_TIME)
    second = compute_assessment(event, evidence, entities, generated_at=SAMPLE_TIME)

    assert first.risk_score == second.risk_score
    assert first.risk_tier == second.risk_tier
    assert first.risk_factors == second.risk_factors
    assert first.confidence == second.confidence
    assert first.uncertainty == second.uncertainty
    assert first.information_gaps == second.information_gaps
    assert first.model_version == second.model_version


def test_different_inputs_produce_different_scores() -> None:
    event, evidence, entities = _build_scenario()
    baseline = compute_assessment(event, evidence, entities, generated_at=SAMPLE_TIME)

    friendly_entity = make_entity(affiliation=AffiliationStance.FRIENDLY)
    friendly_event = make_observed_event(
        category=event.category, entity_ids=[friendly_entity.entity_id]
    )
    friendly_evidence = make_evidence_item(
        observed_event_id=friendly_event.event_id,
        reliability=EvidenceReliability.HIGH,
        corroboration_status=CorroborationStatus.CORROBORATED,
    )
    altered = compute_assessment(
        friendly_event, [friendly_evidence], [friendly_entity], generated_at=SAMPLE_TIME
    )

    assert altered.risk_score != baseline.risk_score


def test_model_version_matches_ruleset_version() -> None:
    event, evidence, entities = _build_scenario()
    custom = DEFAULT_RULESET.model_copy(update={"version": "ruleset-test-9.9"})
    assessment = compute_assessment(event, evidence, entities, custom, generated_at=SAMPLE_TIME)
    assert assessment.model_version == "ruleset-test-9.9"


def test_risk_score_clamped_to_0_1_range() -> None:
    event, evidence, entities = _build_scenario()

    high_severity = {**DEFAULT_RULESET.category_base_severity, event.category: 5.0}
    high_ruleset = RiskRuleset(version="clamp-high", category_base_severity=high_severity)
    high_assessment = compute_assessment(
        event, evidence, entities, high_ruleset, generated_at=SAMPLE_TIME
    )
    assert high_assessment.risk_score == 1.0

    low_severity = {**DEFAULT_RULESET.category_base_severity, event.category: -5.0}
    low_ruleset = RiskRuleset(version="clamp-low", category_base_severity=low_severity)
    no_entity_event = make_observed_event(category=event.category, entity_ids=[])
    low_assessment = compute_assessment(
        no_entity_event, [], [], low_ruleset, generated_at=SAMPLE_TIME
    )
    assert low_assessment.risk_score == 0.0


def test_compute_assessment_defaults_to_pending_and_not_human_approved() -> None:
    event, evidence, entities = _build_scenario()
    assessment = compute_assessment(event, evidence, entities, generated_at=SAMPLE_TIME)
    assert assessment.review_status == ReviewStatus.PENDING
    assert assessment.human_approved is False


def test_review_status_and_human_approved_are_literal_pending_false() -> None:
    event, evidence, entities = _build_scenario()
    original = compute_assessment(event, evidence, entities, generated_at=SAMPLE_TIME)
    revised = compute_assessment(event, evidence, entities, generated_at=SAMPLE_TIME)
    for assessment in (original, revised):
        assert assessment.review_status == ReviewStatus.PENDING
        assert assessment.human_approved is False


def test_assessment_and_review_schemas_have_no_autonomous_action_fields() -> None:
    prohibited_terms = ("target", "engage", "weapon", "strike", "autonomous_response", "kill")
    for field_name in (*Assessment.model_fields, *HumanReview.model_fields):
        lowered = field_name.lower()
        assert not any(term in lowered for term in prohibited_terms), field_name
