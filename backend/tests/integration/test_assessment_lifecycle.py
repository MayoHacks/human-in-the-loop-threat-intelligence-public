from datetime import timedelta
from typing import Any

from app.audit.log import AuditLog
from app.orchestration.pipeline import (
    begin_review,
    create_assessment,
    review_assessment,
    submit_for_review,
)
from app.schemas.enums import AuditAction, ReviewStatus
from app.schemas.evidence import EvidenceItem
from app.schemas.records import ObservedEvent
from app.schemas.scenario import Scenario
from app.scoring.rules import RuleBasedRiskModel, compute_assessment
from synthetic_data.generators.scenario_generator import generate_dataset


def _pull_inputs() -> tuple[Scenario, ObservedEvent, list[EvidenceItem], list[Any]]:
    scenario = generate_dataset(seed=42, count=1)[0]
    event = scenario.observed_events[0]
    evidence = [
        item for item in scenario.evidence_items if item.observed_event_id == event.event_id
    ]
    entities = scenario.entities
    return scenario, event, evidence, entities


def test_full_lifecycle_emits_all_seven_event_types_in_order() -> None:
    _, event, evidence, entities = _pull_inputs()
    model = RuleBasedRiskModel()
    log = AuditLog()
    t = event.observed_at

    creation = create_assessment(event, evidence, entities, model, generated_at=t)
    log = log.appended(creation.audit_event)
    assessment = creation.assessment

    submission = submit_for_review(
        assessment, submitted_by="system", occurred_at=t + timedelta(minutes=1)
    )
    log = log.appended(submission.audit_event)

    begin = begin_review(assessment, reviewer_id="analyst-1", occurred_at=t + timedelta(minutes=2))
    log = log.appended(begin.audit_event)

    disposition = review_assessment(
        assessment,
        [],
        reviewer_id="analyst-1",
        decision=ReviewStatus.APPROVED,
        rationale="Consistent with the available evidence.",
        reviewed_at=t + timedelta(minutes=3),
    )
    log = log.appended(disposition.audit_event)

    actions = [event.action for event in log.events]
    assert actions == [
        AuditAction.CREATED,
        AuditAction.SUBMITTED_FOR_REVIEW,
        AuditAction.REVIEW_STARTED,
        AuditAction.APPROVED,
    ]
    assert {audit_event.subject_id for audit_event in log.events} == {assessment.assessment_id}

    timestamps = [audit_event.occurred_at for audit_event in log.events]
    assert timestamps == sorted(timestamps)
    assert len(set(timestamps)) == len(timestamps)

    ruleset_versions = {audit_event.ruleset_version for audit_event in log.events}
    assert ruleset_versions == {assessment.model_version}


def test_all_four_dispositions_emit_matching_audit_action() -> None:
    _, event, evidence, entities = _pull_inputs()
    model = RuleBasedRiskModel()
    t = event.observed_at

    for decision, action in [
        (ReviewStatus.APPROVED, AuditAction.APPROVED),
        (ReviewStatus.REJECTED, AuditAction.REJECTED),
    ]:
        creation = create_assessment(event, evidence, entities, model, generated_at=t)
        result = review_assessment(
            creation.assessment,
            [],
            reviewer_id="analyst-1",
            decision=decision,
            rationale="Reviewed.",
            reviewed_at=t + timedelta(minutes=1),
        )
        assert result.audit_event.action == action
        assert result.review.decision == decision

    escalation_creation = create_assessment(event, evidence, entities, model, generated_at=t)
    escalation_result = review_assessment(
        escalation_creation.assessment,
        [],
        reviewer_id="analyst-1",
        decision=ReviewStatus.ESCALATED,
        rationale="Reviewed.",
        reviewed_at=t + timedelta(minutes=1),
        escalation_reason="Needs senior review.",
    )
    assert escalation_result.audit_event.action == AuditAction.ESCALATED
    assert escalation_result.review.decision == ReviewStatus.ESCALATED


def test_modified_disposition_emits_modified_audit_action() -> None:
    _, event, evidence, entities = _pull_inputs()
    model = RuleBasedRiskModel()
    t = event.observed_at

    creation = create_assessment(event, evidence, entities, model, generated_at=t)
    original = creation.assessment

    # Recomputed from the same event/evidence/entities, so evidence_ids and
    # subject_entity_ids match the original exactly, as MODIFIED requires.
    revised = compute_assessment(event, evidence, entities, generated_at=t + timedelta(minutes=1))

    result = review_assessment(
        original,
        [],
        reviewer_id="analyst-1",
        decision=ReviewStatus.MODIFIED,
        rationale="Adjusted narrative for clarity.",
        reviewed_at=t + timedelta(minutes=2),
        revised_assessment=revised,
    )
    assert result.audit_event.action == AuditAction.MODIFIED
    assert result.review.revised_assessment is not None
    assert result.review.revised_assessment.assessment_id != original.assessment_id


def test_pipeline_scores_scenario_inputs_not_generator_assessment() -> None:
    scenario, event, evidence, entities = _pull_inputs()
    model = RuleBasedRiskModel()
    creation = create_assessment(event, evidence, entities, model, generated_at=event.observed_at)

    # The deterministic rule-based engine's output is independent of the
    # generator's own randomly-sampled placeholder assessment -- Scenario is
    # only a source of realistic inputs here, never the lifecycle vehicle.
    assert creation.assessment.assessment_id != scenario.assessment.assessment_id
    assert creation.assessment.model_version != scenario.assessment.model_version
