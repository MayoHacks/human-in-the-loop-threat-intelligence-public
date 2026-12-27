"""Pure, deterministic feature extraction over synthetic ``Scenario`` data.

Per ADR-0011, every candidate feature computed here is drawn from
within-scenario structure only (entities, source records, observed events,
evidence, and the assessment's self-reported confidence/uncertainty
statements) -- never from wall-clock time or randomness, so identical
input always produces an identical ``FeatureVector``.

ADR-0011 also records a hard leakage denylist: the existing deterministic
baseline's own verdict fields on ``Assessment`` -- its numeric score, its
categorical tier, its review workflow status, and its human-approval flag
-- must never be read here, since using a baseline's own output as a
future model's input would be circular. This module only ever reads the
assessment's ``confidence`` and ``uncertainty`` sub-statements, never those
four denylisted fields; a companion test asserts this holds both by
behavior and, via ``inspect.getsource``, by the literal absence of those
field names from this module's extraction function (mirroring the
wall-clock/``uuid4()`` structural guard in
``backend/tests/unit/generators/test_determinism.py``).
"""

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.features.feature_set import FeatureSetDefinition
from app.schemas.entities import SyntheticEntity
from app.schemas.enums import (
    CorroborationStatus,
    EvidenceReliability,
    EvidenceType,
    SourceFormat,
    UncertaintyLevel,
)
from app.schemas.records import ObservedEvent
from app.schemas.scenario import Scenario

_UNCERTAINTY_LEVEL_ORDINAL: dict[UncertaintyLevel, float] = {
    UncertaintyLevel.LOW: 0.0,
    UncertaintyLevel.MODERATE: 1.0,
    UncertaintyLevel.HIGH: 2.0,
    UncertaintyLevel.VERY_HIGH: 3.0,
}


class FeatureVector(BaseModel):
    """One scenario's extracted feature values, with full provenance back
    to the feature-set version and the assessment that supplied its
    confidence/uncertainty inputs."""

    model_config = ConfigDict(frozen=True)

    scenario_id: UUID
    feature_set_version: str
    values: dict[str, float]
    missingness: dict[str, bool]
    source_assessment_id: UUID
    source_model_version: str


def _resolve_entities(
    event: ObservedEvent, entities: list[SyntheticEntity]
) -> list[SyntheticEntity]:
    by_id = {entity.entity_id: entity for entity in entities}
    return [by_id[entity_id] for entity_id in event.entity_ids if entity_id in by_id]


def extract_features(scenario: Scenario, feature_set: FeatureSetDefinition) -> FeatureVector:
    """Compute a ``FeatureVector`` for ``scenario`` under ``feature_set``.

    Deterministic and side-effect free: no I/O, no wall-clock reads, no
    fresh id generation. Every value in the returned ``values`` mapping is
    keyed exactly by ``feature_set.feature_names``.
    """
    event = scenario.observed_events[0]
    evidence = scenario.evidence_items
    resolved_entities = _resolve_entities(event, scenario.entities)

    evidence_count = len(evidence)
    entity_count = len(resolved_entities)
    source_record_count = len(scenario.source_records)

    def _fraction(predicate_count: int) -> float:
        return predicate_count / evidence_count if evidence_count else 0.0

    reliability_low = sum(1 for item in evidence if item.reliability == EvidenceReliability.LOW)
    reliability_medium = sum(
        1 for item in evidence if item.reliability == EvidenceReliability.MEDIUM
    )
    reliability_high = sum(1 for item in evidence if item.reliability == EvidenceReliability.HIGH)
    reliability_unknown = sum(
        1 for item in evidence if item.reliability == EvidenceReliability.UNKNOWN
    )

    corroborated = sum(
        1 for item in evidence if item.corroboration_status == CorroborationStatus.CORROBORATED
    )
    contradicted = sum(
        1 for item in evidence if item.corroboration_status == CorroborationStatus.CONTRADICTED
    )
    uncorroborated = sum(
        1 for item in evidence if item.corroboration_status == CorroborationStatus.UNCORROBORATED
    )
    partially_corroborated = sum(
        1
        for item in evidence
        if item.corroboration_status == CorroborationStatus.PARTIALLY_CORROBORATED
    )

    distinct_evidence_types = {item.evidence_type for item in evidence}
    distinct_source_formats = {record.source_format for record in scenario.source_records}

    values: dict[str, float] = {
        "evidence_count": float(evidence_count),
        "entity_count": float(entity_count),
        "has_source_record": 1.0 if event.source_record_id is not None else 0.0,
        "evidence_density": (evidence_count / entity_count) if entity_count else 0.0,
        "occurred_to_observed_seconds": (event.observed_at - event.occurred_at).total_seconds(),
        "evidence_collection_spread_seconds": (
            max(item.collected_at for item in evidence)
            - min(item.collected_at for item in evidence)
        ).total_seconds()
        if evidence_count >= 2
        else 0.0,
        "reliability_low_fraction": _fraction(reliability_low),
        "reliability_medium_fraction": _fraction(reliability_medium),
        "reliability_high_fraction": _fraction(reliability_high),
        "reliability_unknown_fraction": _fraction(reliability_unknown),
        "corroborated_fraction": _fraction(corroborated),
        "contradicted_fraction": _fraction(contradicted),
        "uncorroborated_fraction": _fraction(uncorroborated),
        "partially_corroborated_fraction": _fraction(partially_corroborated),
        "evidence_type_diversity": (len(distinct_evidence_types) / len(EvidenceType))
        if evidence_count
        else 0.0,
        "source_format_diversity": (len(distinct_source_formats) / len(SourceFormat))
        if source_record_count
        else 0.0,
        "missing_entity_description": (
            1.0
            if entity_count and any(entity.description is None for entity in resolved_entities)
            else 0.0
        ),
        "missing_event_source_record": 1.0 if event.source_record_id is None else 0.0,
        "missing_evidence_source_record": (
            1.0
            if evidence_count and any(item.source_record_id is None for item in evidence)
            else 0.0
        ),
        "missing_uncertainty_bounds": (
            1.0
            if scenario.assessment.uncertainty.lower_bound is None
            or scenario.assessment.uncertainty.upper_bound is None
            else 0.0
        ),
        "confidence_score": scenario.assessment.confidence.score,
        "uncertainty_level_ordinal": _UNCERTAINTY_LEVEL_ORDINAL[
            scenario.assessment.uncertainty.level
        ],
    }

    missingness: dict[str, bool] = {
        "evidence_count": False,
        "entity_count": False,
        "has_source_record": False,
        "evidence_density": entity_count == 0,
        "occurred_to_observed_seconds": False,
        "evidence_collection_spread_seconds": evidence_count < 2,
        "reliability_low_fraction": evidence_count == 0,
        "reliability_medium_fraction": evidence_count == 0,
        "reliability_high_fraction": evidence_count == 0,
        "reliability_unknown_fraction": evidence_count == 0,
        "corroborated_fraction": evidence_count == 0,
        "contradicted_fraction": evidence_count == 0,
        "uncorroborated_fraction": evidence_count == 0,
        "partially_corroborated_fraction": evidence_count == 0,
        "evidence_type_diversity": evidence_count == 0,
        "source_format_diversity": source_record_count == 0,
        "missing_entity_description": entity_count == 0,
        "missing_event_source_record": False,
        "missing_evidence_source_record": evidence_count == 0,
        "missing_uncertainty_bounds": False,
        "confidence_score": False,
        "uncertainty_level_ordinal": False,
    }

    return FeatureVector(
        scenario_id=scenario.scenario_id,
        feature_set_version=feature_set.version,
        values={name: values[name] for name in feature_set.feature_names},
        missingness={name: missingness[name] for name in feature_set.feature_names},
        source_assessment_id=scenario.assessment.assessment_id,
        source_model_version=scenario.assessment.model_version,
    )
