from app.schemas.enums import CorroborationStatus, EventCategory, EvidenceReliability
from app.scoring.rules import compute_assessment
from tests.unit.schemas.factories import (
    SAMPLE_TIME,
    make_entity,
    make_evidence_item,
    make_observed_event,
)


def test_information_gaps_flag_missing_evidence_and_missing_entities() -> None:
    event = make_observed_event(
        category=EventCategory.INCOMPLETE_INFORMATION_ASSESSMENT, entity_ids=[]
    )
    assessment = compute_assessment(event, [], [], generated_at=SAMPLE_TIME)
    assert "No evidence items are linked to this event." in assessment.information_gaps
    assert "No subject entities are linked to this event." in assessment.information_gaps


def test_information_gaps_flag_unresolved_entity_reference() -> None:
    entity = make_entity()
    event = make_observed_event(
        category=EventCategory.INCOMPLETE_INFORMATION_ASSESSMENT, entity_ids=[entity.entity_id]
    )
    # `entity` is referenced by the event but not passed in the resolvable entities list.
    assessment = compute_assessment(event, [], [], generated_at=SAMPLE_TIME)
    assert any(str(entity.entity_id) in gap for gap in assessment.information_gaps)


def test_information_gaps_flag_only_uncorroborated_evidence() -> None:
    entity = make_entity()
    event = make_observed_event(
        category=EventCategory.INCOMPLETE_INFORMATION_ASSESSMENT, entity_ids=[entity.entity_id]
    )
    evidence = make_evidence_item(
        observed_event_id=event.event_id,
        reliability=EvidenceReliability.MEDIUM,
        corroboration_status=CorroborationStatus.UNCORROBORATED,
    )
    assessment = compute_assessment(event, [evidence], [entity], generated_at=SAMPLE_TIME)
    assert "No evidence item has been corroborated." in assessment.information_gaps


def test_information_gaps_flag_only_low_reliability_evidence() -> None:
    entity = make_entity()
    event = make_observed_event(
        category=EventCategory.INCOMPLETE_INFORMATION_ASSESSMENT, entity_ids=[entity.entity_id]
    )
    evidence = make_evidence_item(
        observed_event_id=event.event_id,
        reliability=EvidenceReliability.LOW,
        corroboration_status=CorroborationStatus.CORROBORATED,
    )
    assessment = compute_assessment(event, [evidence], [entity], generated_at=SAMPLE_TIME)
    assert "No medium- or high-reliability evidence is available." in assessment.information_gaps


def test_no_gaps_when_evidence_and_entities_are_well_formed() -> None:
    entity = make_entity()
    event = make_observed_event(
        category=EventCategory.INCOMPLETE_INFORMATION_ASSESSMENT, entity_ids=[entity.entity_id]
    )
    evidence = make_evidence_item(
        observed_event_id=event.event_id,
        reliability=EvidenceReliability.HIGH,
        corroboration_status=CorroborationStatus.CORROBORATED,
    )
    assessment = compute_assessment(event, [evidence], [entity], generated_at=SAMPLE_TIME)
    assert assessment.information_gaps == []
