from app.schemas.entities import SyntheticEntity
from app.schemas.enums import (
    AffiliationStance,
    CorroborationStatus,
    EventCategory,
    EvidenceReliability,
    UncertaintyLevel,
)
from app.schemas.records import ObservedEvent
from app.scoring.rules import compute_assessment
from app.scoring.ruleset import DEFAULT_RULESET
from tests.unit.schemas.factories import (
    SAMPLE_TIME,
    make_entity,
    make_evidence_item,
    make_observed_event,
)


def _event_and_entity() -> tuple[ObservedEvent, SyntheticEntity]:
    entity = make_entity(affiliation=AffiliationStance.NEUTRAL)
    event = make_observed_event(
        category=EventCategory.ESCALATION_RISK_MONITORING, entity_ids=[entity.entity_id]
    )
    return event, entity


def test_contradicted_evidence_increases_uncertainty_level_and_widens_bounds() -> None:
    event, entity = _event_and_entity()
    corroborated_only = [
        make_evidence_item(
            observed_event_id=event.event_id,
            reliability=EvidenceReliability.HIGH,
            corroboration_status=CorroborationStatus.CORROBORATED,
        )
        for _ in range(3)
    ]
    clean = compute_assessment(event, corroborated_only, [entity], generated_at=SAMPLE_TIME)

    mixed = [
        *corroborated_only,
        make_evidence_item(
            observed_event_id=event.event_id,
            reliability=EvidenceReliability.HIGH,
            corroboration_status=CorroborationStatus.CONTRADICTED,
        ),
        make_evidence_item(
            observed_event_id=event.event_id,
            reliability=EvidenceReliability.HIGH,
            corroboration_status=CorroborationStatus.CONTRADICTED,
        ),
    ]
    contradicted = compute_assessment(event, mixed, [entity], generated_at=SAMPLE_TIME)

    clean_width = clean.uncertainty.upper_bound - clean.uncertainty.lower_bound  # type: ignore[operator]
    contradicted_width = (
        contradicted.uncertainty.upper_bound - contradicted.uncertainty.lower_bound  # type: ignore[operator]
    )
    assert contradicted_width > clean_width

    levels = list(UncertaintyLevel)
    assert levels.index(contradicted.uncertainty.level) >= levels.index(clean.uncertainty.level)


def test_no_linked_evidence_reduces_confidence_and_raises_uncertainty() -> None:
    event, entity = _event_and_entity()
    with_evidence = [
        make_evidence_item(
            observed_event_id=event.event_id,
            reliability=EvidenceReliability.HIGH,
            corroboration_status=CorroborationStatus.CORROBORATED,
        )
        for _ in range(2)
    ]
    with_ev = compute_assessment(event, with_evidence, [entity], generated_at=SAMPLE_TIME)
    without_ev = compute_assessment(event, [], [entity], generated_at=SAMPLE_TIME)

    assert without_ev.confidence.score < with_ev.confidence.score

    without_width = without_ev.uncertainty.upper_bound - without_ev.uncertainty.lower_bound  # type: ignore[operator]
    with_width = with_ev.uncertainty.upper_bound - with_ev.uncertainty.lower_bound  # type: ignore[operator]
    assert without_width >= with_width


def test_confidence_and_uncertainty_are_computed_independently() -> None:
    event, entity = _event_and_entity()
    evidence = [
        make_evidence_item(
            observed_event_id=event.event_id,
            reliability=EvidenceReliability.HIGH,
            corroboration_status=CorroborationStatus.CORROBORATED,
        )
    ]
    baseline = compute_assessment(event, evidence, [entity], generated_at=SAMPLE_TIME)

    # A ruleset parameter that only feeds the confidence formula changes
    # confidence but must leave uncertainty untouched.
    confidence_ruleset = DEFAULT_RULESET.model_copy(
        update={"confidence_per_high_reliability": 0.5}
    )
    confidence_varied = compute_assessment(
        event, evidence, [entity], confidence_ruleset, generated_at=SAMPLE_TIME
    )
    assert confidence_varied.confidence.score != baseline.confidence.score
    assert confidence_varied.uncertainty == baseline.uncertainty

    # A ruleset parameter that only feeds the uncertainty formula changes
    # uncertainty but must leave confidence untouched.
    contradicted_evidence = [
        *evidence,
        make_evidence_item(
            observed_event_id=event.event_id,
            reliability=EvidenceReliability.LOW,
            corroboration_status=CorroborationStatus.CONTRADICTED,
        ),
    ]
    uncertainty_ruleset = DEFAULT_RULESET.model_copy(
        update={"uncertainty_increase_per_contradicted": 0.9}
    )
    uncertainty_baseline = compute_assessment(
        event, contradicted_evidence, [entity], generated_at=SAMPLE_TIME
    )
    uncertainty_varied = compute_assessment(
        event, contradicted_evidence, [entity], uncertainty_ruleset, generated_at=SAMPLE_TIME
    )
    assert uncertainty_varied.uncertainty != uncertainty_baseline.uncertainty
    assert uncertainty_varied.confidence == uncertainty_baseline.confidence
