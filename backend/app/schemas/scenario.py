from typing import Literal, Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.assessment import Assessment
from app.schemas.audit import AuditEvent
from app.schemas.entities import SyntheticEntity
from app.schemas.enums import SignalLevel
from app.schemas.evidence import EvidenceItem
from app.schemas.records import ObservedEvent, SourceRecord
from app.schemas.validators import SafeText, UtcDatetime


class Scenario(BaseModel):
    """One deterministically generated synthetic case: a bundle of
    entities, source records, observed events, evidence, and a single
    assessment, cross-referenced by id and checked for referential
    integrity."""

    model_config = ConfigDict(frozen=True)

    scenario_id: UUID = Field(default_factory=uuid4)
    title: SafeText
    signal_level: SignalLevel
    is_contradictory: bool = False
    is_incomplete: bool = False
    entities: list[SyntheticEntity]
    source_records: list[SourceRecord]
    observed_events: list[ObservedEvent]
    evidence_items: list[EvidenceItem]
    assessment: Assessment
    audit_trail: list[AuditEvent] = Field(default_factory=list)
    seed: int
    generator_version: str
    generated_at: UtcDatetime
    is_synthetic: Literal[True] = True

    @model_validator(mode="after")
    def _check_referential_integrity(self) -> Self:
        entity_ids = {e.entity_id for e in self.entities}
        evidence_ids = {e.evidence_id for e in self.evidence_items}
        observed_event_ids = {e.event_id for e in self.observed_events}
        source_record_ids = {r.record_id for r in self.source_records}

        def _check_entity_refs(label: str, ids: list[UUID]) -> None:
            for entity_id in ids:
                if entity_id not in entity_ids:
                    raise ValueError(f"{label} references unknown entity_id {entity_id}")

        for record in self.source_records:
            _check_entity_refs("SourceRecord.entity_ids", record.entity_ids)
        for event in self.observed_events:
            _check_entity_refs("ObservedEvent.entity_ids", event.entity_ids)
            record_id = event.source_record_id
            if record_id is not None and record_id not in source_record_ids:
                raise ValueError(
                    "ObservedEvent.source_record_id references unknown "
                    f"source_record_id {record_id}"
                )
        for evidence in self.evidence_items:
            observed_event_id = evidence.observed_event_id
            if observed_event_id is not None and observed_event_id not in observed_event_ids:
                raise ValueError(
                    "EvidenceItem.observed_event_id references unknown "
                    f"observed_event_id {observed_event_id}"
                )
            record_id = evidence.source_record_id
            if record_id is not None and record_id not in source_record_ids:
                raise ValueError(
                    f"EvidenceItem.source_record_id references unknown source_record_id {record_id}"
                )

        _check_entity_refs("Assessment.subject_entity_ids", self.assessment.subject_entity_ids)
        for evidence_id in self.assessment.evidence_ids:
            if evidence_id not in evidence_ids:
                raise ValueError(
                    f"Assessment.evidence_ids references unknown evidence_id {evidence_id}"
                )
        for factor in self.assessment.risk_factors:
            for evidence_id in factor.supporting_evidence_ids:
                if evidence_id not in evidence_ids:
                    raise ValueError(
                        f"RiskFactor.supporting_evidence_ids references unknown "
                        f"evidence_id {evidence_id}"
                    )

        return self
