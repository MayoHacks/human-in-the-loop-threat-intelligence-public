from app.schemas.enums import (
    AffiliationStance,
    CorroborationStatus,
    EventCategory,
    EvidenceReliability,
)
from app.scoring.rules import compute_assessment
from tests.unit.schemas.factories import (
    SAMPLE_TIME,
    make_entity,
    make_evidence_item,
    make_observed_event,
)


def test_risk_factors_reflect_expected_contributions_and_order() -> None:
    entity = make_entity(affiliation=AffiliationStance.ADVERSARIAL)
    event = make_observed_event(
        category=EventCategory.CYBER_ENABLED_OPERATIONAL_DISRUPTION, entity_ids=[entity.entity_id]
    )
    corroborated = make_evidence_item(
        observed_event_id=event.event_id,
        reliability=EvidenceReliability.HIGH,
        corroboration_status=CorroborationStatus.CORROBORATED,
    )
    contradicted = make_evidence_item(
        observed_event_id=event.event_id,
        reliability=EvidenceReliability.LOW,
        corroboration_status=CorroborationStatus.CONTRADICTED,
    )

    assessment = compute_assessment(
        event, [corroborated, contradicted], [entity], generated_at=SAMPLE_TIME
    )

    descriptions = [factor.description for factor in assessment.risk_factors]
    assert descriptions == [
        "Base severity for event category 'cyber_enabled_operational_disruption'.",
        "At least one subject entity has an adversarial affiliation, increasing risk.",
        "Corroborated evidence increases confidence in elevated risk.",
        "Contradicted evidence reduces confidence in elevated risk.",
    ]

    corroboration_factor = assessment.risk_factors[2]
    assert corroboration_factor.supporting_evidence_ids == [corroborated.evidence_id]
    contradiction_factor = assessment.risk_factors[3]
    assert contradiction_factor.supporting_evidence_ids == [contradicted.evidence_id]

    for factor in assessment.risk_factors:
        assert 0.0 <= factor.weight <= 1.0


def test_all_friendly_affiliation_applies_discount_factor() -> None:
    entity = make_entity(affiliation=AffiliationStance.FRIENDLY)
    event = make_observed_event(
        category=EventCategory.ESCALATION_RISK_MONITORING, entity_ids=[entity.entity_id]
    )
    assessment = compute_assessment(event, [], [entity], generated_at=SAMPLE_TIME)

    descriptions = [factor.description for factor in assessment.risk_factors]
    assert descriptions == [
        "Base severity for event category 'escalation_risk_monitoring'.",
        "All subject entities have a friendly affiliation, decreasing risk.",
    ]


def test_zero_magnitude_factors_are_omitted() -> None:
    entity = make_entity(affiliation=AffiliationStance.NEUTRAL)
    event = make_observed_event(
        category=EventCategory.ESCALATION_RISK_MONITORING, entity_ids=[entity.entity_id]
    )
    assessment = compute_assessment(event, [], [entity], generated_at=SAMPLE_TIME)

    # Neutral affiliation and no evidence contribute nothing beyond the base
    # category severity, so only that one factor is present.
    assert len(assessment.risk_factors) == 1
    assert assessment.risk_factors[0].description == (
        "Base severity for event category 'escalation_risk_monitoring'."
    )
