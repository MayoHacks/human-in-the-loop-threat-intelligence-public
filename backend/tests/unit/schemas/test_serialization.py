import pytest
from pydantic import BaseModel

from app.schemas import (
    Assessment,
    AuditEvent,
    ConfidenceStatement,
    EvidenceItem,
    HumanReview,
    ObservedEvent,
    Provenance,
    ReviewStatus,
    Scenario,
    SourceRecord,
    SyntheticEntity,
    UncertaintyStatement,
)
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.unit.schemas.factories import (
    make_assessment,
    make_audit_event,
    make_confidence,
    make_entity,
    make_evidence_item,
    make_human_review,
    make_observed_event,
    make_provenance,
    make_source_record,
    make_uncertainty,
)


@pytest.mark.parametrize(
    ("model_cls", "factory"),
    [
        (Provenance, make_provenance),
        (SyntheticEntity, make_entity),
        (SourceRecord, make_source_record),
        (ObservedEvent, make_observed_event),
        (EvidenceItem, make_evidence_item),
        (ConfidenceStatement, make_confidence),
        (UncertaintyStatement, make_uncertainty),
        (Assessment, make_assessment),
        (HumanReview, make_human_review),
        (AuditEvent, make_audit_event),
    ],
)
def test_model_round_trips_through_json(model_cls: type[BaseModel], factory: object) -> None:
    instance = factory()  # type: ignore[operator]
    restored = model_cls.model_validate_json(instance.model_dump_json())
    assert restored == instance


def test_scenario_round_trips_through_json() -> None:
    scenario = generate_dataset(seed=7, count=1)[0]
    restored = Scenario.model_validate_json(scenario.model_dump_json())
    assert restored == scenario


def test_assessment_with_information_gaps_round_trips() -> None:
    instance = make_assessment(information_gaps=["No evidence items are linked to this event."])
    restored = Assessment.model_validate_json(instance.model_dump_json())
    assert restored == instance


def test_modified_human_review_round_trips() -> None:
    revised = make_assessment()
    instance = make_human_review(decision=ReviewStatus.MODIFIED, revised_assessment=revised)
    restored = HumanReview.model_validate_json(instance.model_dump_json())
    assert restored == instance


def test_escalated_human_review_round_trips() -> None:
    instance = make_human_review(
        decision=ReviewStatus.ESCALATED,
        escalation_reason="Requires senior analyst review.",
    )
    restored = HumanReview.model_validate_json(instance.model_dump_json())
    assert restored == instance


def test_audit_event_with_new_fields_round_trips() -> None:
    instance = make_audit_event(
        actor_type="human_reviewer",
        previous_state="pending",
        new_state="awaiting_review",
        reason="Submitted for review.",
        ruleset_version="ruleset-2026.1",
    )
    restored = AuditEvent.model_validate_json(instance.model_dump_json())
    assert restored == instance
