"""Pure domain-model <-> row conversions for the six aggregates (Phase 3B;
ADR-0009).

No I/O here -- every function is a plain, synchronous transformation.
``*_to_row`` builds the ``dict[str, Any]`` passed to ``sqlalchemy.insert(...)
.values(**row)`` against a table from ``app.db.models``; ``row_to_*``
rebuilds the frozen Pydantic domain model from a ``sqlalchemy.RowMapping``.

Top-level scalar columns (a primary-key ``UUID``, a ``TIMESTAMP(timezone=
True)``) are passed as native Python ``uuid.UUID``/``datetime.datetime``
objects in both directions -- SQLAlchemy's ``Uuid``/``TIMESTAMP`` column
types bind and return those directly. Nested Pydantic submodels and
free-form containers stored in a ``JSONB`` column go through that
submodel's own ``model_dump(mode="json")`` (a JSON-safe ``dict``, since
``json.dumps`` cannot serialize a bare ``UUID``/``datetime``) on write, and
``SubModel.model_validate(...)`` (which coerces ISO datetime/UUID strings
back to their native types) on read -- never a manual field-by-field
string conversion of a whole nested structure.

Reconstructing ``Assessment`` deliberately omits ``review_status`` and
``human_approved`` even though both are stored columns: both fields are
``Literal``-typed on the domain model (``Literal[ReviewStatus.PENDING]``,
``Literal[False]``) and always take their single legal value at
construction, so relying on the class default reproduces the stored value
exactly while keeping this module free of a value that could only ever
disagree with the class if something else were already badly wrong.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import RowMapping

from app.schemas.assessment import (
    Assessment,
    ConfidenceStatement,
    RiskFactor,
    UncertaintyStatement,
)
from app.schemas.audit import AuditEvent
from app.schemas.entities import SyntheticEntity
from app.schemas.enums import (
    AffiliationStance,
    AuditAction,
    CorroborationStatus,
    EntityType,
    EventCategory,
    EvidenceReliability,
    EvidenceType,
    ReviewStatus,
    RiskTier,
)
from app.schemas.evidence import EvidenceItem
from app.schemas.provenance import Provenance
from app.schemas.records import ObservedEvent
from app.schemas.review import HumanReview


def observed_event_to_row(event: ObservedEvent) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "category": event.category.value,
        "occurred_at": event.occurred_at,
        "observed_at": event.observed_at,
        "entity_ids": [str(entity_id) for entity_id in event.entity_ids],
        "source_record_id": event.source_record_id,
        "summary": event.summary,
        "is_synthetic": event.is_synthetic,
        "provenance": event.provenance.model_dump(mode="json"),
    }


def row_to_observed_event(row: RowMapping) -> ObservedEvent:
    return ObservedEvent(
        event_id=row["event_id"],
        category=EventCategory(row["category"]),
        occurred_at=row["occurred_at"],
        observed_at=row["observed_at"],
        entity_ids=[UUID(entity_id) for entity_id in row["entity_ids"]],
        source_record_id=row["source_record_id"],
        summary=row["summary"],
        provenance=Provenance.model_validate(row["provenance"]),
    )


def evidence_item_to_row(item: EvidenceItem) -> dict[str, Any]:
    return {
        "evidence_id": item.evidence_id,
        "evidence_type": item.evidence_type.value,
        "reliability": item.reliability.value,
        "corroboration_status": item.corroboration_status.value,
        "observed_event_id": item.observed_event_id,
        "source_record_id": item.source_record_id,
        "content": item.content,
        "collected_at": item.collected_at,
        "is_synthetic": item.is_synthetic,
        "provenance": item.provenance.model_dump(mode="json"),
    }


def row_to_evidence_item(row: RowMapping) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=row["evidence_id"],
        evidence_type=EvidenceType(row["evidence_type"]),
        reliability=EvidenceReliability(row["reliability"]),
        corroboration_status=CorroborationStatus(row["corroboration_status"]),
        observed_event_id=row["observed_event_id"],
        source_record_id=row["source_record_id"],
        content=row["content"],
        collected_at=row["collected_at"],
        provenance=Provenance.model_validate(row["provenance"]),
    )


def entity_to_row(entity: SyntheticEntity) -> dict[str, Any]:
    return {
        "entity_id": entity.entity_id,
        "entity_type": entity.entity_type.value,
        "affiliation": entity.affiliation.value,
        "display_name": entity.display_name,
        "description": entity.description,
        "attributes": entity.attributes,
        "is_synthetic": entity.is_synthetic,
        "provenance": entity.provenance.model_dump(mode="json"),
    }


def row_to_entity(row: RowMapping) -> SyntheticEntity:
    return SyntheticEntity(
        entity_id=row["entity_id"],
        entity_type=EntityType(row["entity_type"]),
        affiliation=AffiliationStance(row["affiliation"]),
        display_name=row["display_name"],
        description=row["description"],
        attributes=dict(row["attributes"]),
        provenance=Provenance.model_validate(row["provenance"]),
    )


def assessment_to_row(assessment: Assessment) -> dict[str, Any]:
    return {
        "assessment_id": assessment.assessment_id,
        "subject_entity_ids": [str(entity_id) for entity_id in assessment.subject_entity_ids],
        "evidence_ids": [str(evidence_id) for evidence_id in assessment.evidence_ids],
        "risk_score": assessment.risk_score,
        "risk_tier": assessment.risk_tier.value,
        "risk_factors": [factor.model_dump(mode="json") for factor in assessment.risk_factors],
        "confidence": assessment.confidence.model_dump(mode="json"),
        "uncertainty": assessment.uncertainty.model_dump(mode="json"),
        "narrative": assessment.narrative,
        "information_gaps": list(assessment.information_gaps),
        "generated_at": assessment.generated_at,
        "model_version": assessment.model_version,
        "review_status": assessment.review_status.value,
        "human_approved": assessment.human_approved,
        "is_synthetic": assessment.is_synthetic,
        "provenance": assessment.provenance.model_dump(mode="json"),
    }


def row_to_assessment(row: RowMapping) -> Assessment:
    return Assessment(
        assessment_id=row["assessment_id"],
        subject_entity_ids=[UUID(entity_id) for entity_id in row["subject_entity_ids"]],
        evidence_ids=[UUID(evidence_id) for evidence_id in row["evidence_ids"]],
        risk_score=row["risk_score"],
        risk_tier=RiskTier(row["risk_tier"]),
        risk_factors=[RiskFactor.model_validate(factor) for factor in row["risk_factors"]],
        confidence=ConfidenceStatement.model_validate(row["confidence"]),
        uncertainty=UncertaintyStatement.model_validate(row["uncertainty"]),
        narrative=row["narrative"],
        information_gaps=list(row["information_gaps"]),
        generated_at=row["generated_at"],
        model_version=row["model_version"],
        provenance=Provenance.model_validate(row["provenance"]),
    )


def human_review_to_row(review: HumanReview) -> dict[str, Any]:
    return {
        "review_id": review.review_id,
        "assessment_id": review.assessment_id,
        "reviewer_id": review.reviewer_id,
        "decision": review.decision.value,
        "rationale": review.rationale,
        "reviewed_at": review.reviewed_at,
        "revised_assessment": (
            review.revised_assessment.model_dump(mode="json")
            if review.revised_assessment is not None
            else None
        ),
        "escalation_reason": review.escalation_reason,
        "is_synthetic": review.is_synthetic,
        "reviewed_packet_id": review.reviewed_packet_id,
    }


def row_to_human_review(row: RowMapping) -> HumanReview:
    revised_assessment = row["revised_assessment"]
    return HumanReview(
        review_id=row["review_id"],
        assessment_id=row["assessment_id"],
        reviewer_id=row["reviewer_id"],
        decision=ReviewStatus(row["decision"]),
        rationale=row["rationale"],
        reviewed_at=row["reviewed_at"],
        revised_assessment=(
            Assessment.model_validate(revised_assessment)
            if revised_assessment is not None
            else None
        ),
        escalation_reason=row["escalation_reason"],
        reviewed_packet_id=row["reviewed_packet_id"],
    )


def audit_event_to_row(event: AuditEvent) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "action": event.action.value,
        "occurred_at": event.occurred_at,
        "actor": event.actor,
        "actor_type": event.actor_type,
        "subject_type": event.subject_type,
        "subject_id": event.subject_id,
        "previous_state": event.previous_state,
        "new_state": event.new_state,
        "reason": event.reason,
        "ruleset_version": event.ruleset_version,
        "details": dict(event.details),
        "is_synthetic": event.is_synthetic,
        "provenance": (
            event.provenance.model_dump(mode="json") if event.provenance is not None else None
        ),
    }


def row_to_audit_event(row: RowMapping) -> AuditEvent:
    provenance = row["provenance"]
    return AuditEvent(
        event_id=row["event_id"],
        action=AuditAction(row["action"]),
        occurred_at=row["occurred_at"],
        actor=row["actor"],
        actor_type=row["actor_type"],
        subject_type=row["subject_type"],
        subject_id=row["subject_id"],
        previous_state=row["previous_state"],
        new_state=row["new_state"],
        reason=row["reason"],
        ruleset_version=row["ruleset_version"],
        details=dict(row["details"]),
        provenance=Provenance.model_validate(provenance) if provenance is not None else None,
    )
