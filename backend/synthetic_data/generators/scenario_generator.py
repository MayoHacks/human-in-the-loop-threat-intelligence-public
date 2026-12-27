"""Deterministic synthetic-data generator.

Produces `Scenario` bundles for the fictional tactical/operational
security theme described in ADR-0006. Every timestamp and identifier is
derived from a single seeded `random.Random` instance -- never from
wall-clock time or bare `uuid4()` -- so `generate_dataset(seed, count)`
is fully reproducible. The generator never assigns a final operational
response or human decision: every `Assessment` it produces defaults to
`review_status=PENDING`/`human_approved=False`, and it never constructs
a `HumanReview`.
"""

import random
from datetime import datetime, timedelta
from uuid import UUID

from app.schemas import (
    AffiliationStance,
    Assessment,
    AuditAction,
    AuditEvent,
    ConfidenceStatement,
    CorroborationStatus,
    EntityType,
    EventCategory,
    EvidenceItem,
    EvidenceReliability,
    EvidenceType,
    GenerationMetadata,
    ObservedEvent,
    Provenance,
    ProvenanceOrigin,
    RiskFactor,
    Scenario,
    SignalLevel,
    SourceFormat,
    SourceRecord,
    SyntheticEntity,
    UncertaintyLevel,
    UncertaintyStatement,
    risk_tier_for_score,
)
from app.schemas.validators import UTC_EPOCH
from synthetic_data.generators.name_pools import NAME_POOLS
from synthetic_data.generators.text_templates import (
    ASSESSMENT_NARRATIVE_TEMPLATE,
    CONTRADICTION_TEMPLATE,
    EVENT_SUMMARY_TEMPLATES,
    EVIDENCE_CONTENT_TEMPLATES,
    RISK_FACTOR_TEMPLATES,
)

GENERATOR_NAME = "operation-tabletop-generator"
GENERATOR_VERSION = "0.1.0"

_SIGNAL_LEVELS = (SignalLevel.LOW, SignalLevel.MEDIUM, SignalLevel.HIGH)
COMBINATIONS: tuple[tuple[SignalLevel, bool, bool], ...] = tuple(
    (level, contradictory, incomplete)
    for level in _SIGNAL_LEVELS
    for contradictory in (False, True)
    for incomplete in (False, True)
)
_EVENT_CATEGORIES: tuple[EventCategory, ...] = tuple(EventCategory)

_ENTITY_COUNT_BY_SIGNAL: dict[SignalLevel, int] = {
    SignalLevel.LOW: 2,
    SignalLevel.MEDIUM: 3,
    SignalLevel.HIGH: 4,
}
_RISK_SCORE_RANGE_BY_SIGNAL: dict[SignalLevel, tuple[float, float]] = {
    SignalLevel.LOW: (0.0, 0.25),
    SignalLevel.MEDIUM: (0.25, 0.6),
    SignalLevel.HIGH: (0.6, 0.95),
}
_CONFIDENCE_RANGE_BY_SIGNAL: dict[SignalLevel, tuple[float, float]] = {
    SignalLevel.LOW: (0.1, 0.35),
    SignalLevel.MEDIUM: (0.35, 0.65),
    SignalLevel.HIGH: (0.65, 0.95),
}
_UNCERTAINTY_LEVELS_BY_SIGNAL: dict[SignalLevel, tuple[UncertaintyLevel, ...]] = {
    SignalLevel.LOW: (UncertaintyLevel.HIGH, UncertaintyLevel.VERY_HIGH),
    SignalLevel.MEDIUM: (UncertaintyLevel.MODERATE,),
    SignalLevel.HIGH: (UncertaintyLevel.LOW,),
}
_RELIABILITY_POOL_BY_SIGNAL: dict[SignalLevel, tuple[EvidenceReliability, ...]] = {
    SignalLevel.LOW: (EvidenceReliability.LOW, EvidenceReliability.UNKNOWN),
    SignalLevel.MEDIUM: (
        EvidenceReliability.MEDIUM,
        EvidenceReliability.LOW,
        EvidenceReliability.HIGH,
    ),
    SignalLevel.HIGH: (
        EvidenceReliability.HIGH,
        EvidenceReliability.HIGH,
        EvidenceReliability.MEDIUM,
    ),
}
_CORROBORATION_BY_SIGNAL: dict[SignalLevel, CorroborationStatus] = {
    SignalLevel.LOW: CorroborationStatus.UNCORROBORATED,
    SignalLevel.MEDIUM: CorroborationStatus.PARTIALLY_CORROBORATED,
    SignalLevel.HIGH: CorroborationStatus.CORROBORATED,
}

_OPTIONAL_OMISSION_CHOICES: tuple[str, ...] = (
    "entity_description",
    "observed_event_source_record_id",
    "evidence_source_record_id",
    "uncertainty_bounds",
)


def _new_id(rng: random.Random) -> UUID:
    return UUID(int=rng.getrandbits(128), version=4)


def _offset_datetime(rng: random.Random, base: datetime, max_seconds: int) -> datetime:
    return base + timedelta(seconds=rng.randint(0, max_seconds))


def _make_provenance(rng: random.Random, dataset_seed: int, generated_at: datetime) -> Provenance:
    return Provenance(
        source_system=GENERATOR_NAME,
        source_id=str(_new_id(rng)),
        retrieved_or_ingested_at=generated_at,
        transformation_chain=["generated"],
        origin_type=ProvenanceOrigin.SYNTHETIC_GENERATOR,
        generation_metadata=GenerationMetadata(
            generator_name=GENERATOR_NAME,
            generator_version=GENERATOR_VERSION,
            seed=dataset_seed,
            generated_at=generated_at,
        ),
    )


def _evidence_count(rng: random.Random, signal_level: SignalLevel, contradictory: bool) -> int:
    if signal_level == SignalLevel.LOW:
        count = 1
    elif signal_level == SignalLevel.MEDIUM:
        count = rng.choice([2, 3])
    else:
        count = rng.choice([4, 5, 6])
    if contradictory:
        count = max(count, 2)
    return count


def generate_scenario(
    rng: random.Random,
    dataset_seed: int,
    index: int,
    signal_level: SignalLevel,
    contradictory: bool,
    incomplete: bool,
    category: EventCategory,
) -> Scenario:
    base_time = UTC_EPOCH + timedelta(days=rng.randint(0, 364), seconds=rng.randint(0, 86399))

    omissions: set[str] = set()
    if incomplete:
        omissions.add(rng.choice(_OPTIONAL_OMISSION_CHOICES))

    entity_count = _ENTITY_COUNT_BY_SIGNAL[signal_level]
    entities: list[SyntheticEntity] = []
    for i in range(entity_count):
        entity_type = rng.choice(list(EntityType))
        affiliation = rng.choice(list(AffiliationStance))
        display_name = rng.choice(NAME_POOLS[entity_type])
        description = None
        if "entity_description" not in omissions and i == 0:
            type_label = entity_type.value.replace("_", " ")
            description = f"Fictional {type_label} tracked for analytic purposes."
        entities.append(
            SyntheticEntity(
                entity_id=_new_id(rng),
                entity_type=entity_type,
                affiliation=affiliation,
                display_name=display_name,
                description=description,
                provenance=_make_provenance(rng, dataset_seed, base_time),
            )
        )
    entity_ids = [e.entity_id for e in entities]
    primary_entity = entities[0]
    location_name = rng.choice(NAME_POOLS[EntityType.OPERATIONAL_AREA])

    source_record = SourceRecord(
        record_id=_new_id(rng),
        source_format=rng.choice(list(SourceFormat)),
        collected_at=base_time,
        raw_content=(
            f"Raw synthetic intake referencing {primary_entity.display_name} near {location_name}."
        ),
        entity_ids=entity_ids,
        provenance=_make_provenance(rng, dataset_seed, base_time),
    )

    category_label = category.value.replace("_", " ")
    summary_template = rng.choice(EVENT_SUMMARY_TEMPLATES[category])
    observed_event = ObservedEvent(
        event_id=_new_id(rng),
        category=category,
        occurred_at=base_time,
        observed_at=_offset_datetime(rng, base_time, 3600),
        entity_ids=entity_ids,
        source_record_id=(
            None if "observed_event_source_record_id" in omissions else source_record.record_id
        ),
        summary=summary_template.format(entity=primary_entity.display_name, location=location_name),
        provenance=_make_provenance(rng, dataset_seed, base_time),
    )

    evidence_count = _evidence_count(rng, signal_level, contradictory)
    reliability_pool = _RELIABILITY_POOL_BY_SIGNAL[signal_level]
    corroboration = _CORROBORATION_BY_SIGNAL[signal_level]
    evidence_items: list[EvidenceItem] = []
    for i in range(evidence_count):
        content_template = rng.choice(EVIDENCE_CONTENT_TEMPLATES)
        content = content_template.format(
            entity=primary_entity.display_name, location=location_name
        )
        item_corroboration = (
            CorroborationStatus.CONTRADICTED if contradictory and i < 2 else corroboration
        )
        evidence_items.append(
            EvidenceItem(
                evidence_id=_new_id(rng),
                evidence_type=rng.choice(list(EvidenceType)),
                reliability=rng.choice(reliability_pool),
                corroboration_status=item_corroboration,
                observed_event_id=observed_event.event_id,
                source_record_id=(
                    None
                    if ("evidence_source_record_id" in omissions and i == evidence_count - 1)
                    else source_record.record_id
                ),
                content=content,
                collected_at=_offset_datetime(rng, base_time, 7200),
                provenance=_make_provenance(rng, dataset_seed, base_time),
            )
        )

    if contradictory and len(evidence_items) >= 2:
        id0, id1 = evidence_items[0].evidence_id, evidence_items[1].evidence_id
        text0 = CONTRADICTION_TEMPLATE.format(
            other_id=id1, entity=primary_entity.display_name, location=location_name
        )
        text1 = CONTRADICTION_TEMPLATE.format(
            other_id=id0, entity=primary_entity.display_name, location=location_name
        )
        evidence_items[0] = evidence_items[0].model_copy(
            update={"content": f"{evidence_items[0].content} {text0}"}
        )
        evidence_items[1] = evidence_items[1].model_copy(
            update={"content": f"{evidence_items[1].content} {text1}"}
        )

    evidence_ids = [e.evidence_id for e in evidence_items]
    risk_factor = RiskFactor(
        description=rng.choice(RISK_FACTOR_TEMPLATES).format(
            category_label=category_label,
            entity=primary_entity.display_name,
            location=location_name,
        ),
        weight=round(rng.uniform(0.2, 0.9), 2),
        supporting_evidence_ids=evidence_ids,
    )

    score_low, score_high = _RISK_SCORE_RANGE_BY_SIGNAL[signal_level]
    risk_score = round(rng.uniform(score_low, score_high), 3)
    risk_tier = risk_tier_for_score(risk_score)

    conf_low, conf_high = _CONFIDENCE_RANGE_BY_SIGNAL[signal_level]
    confidence = ConfidenceStatement(
        score=round(rng.uniform(conf_low, conf_high), 3),
        basis=(
            f"Derived from {evidence_count} evidence item(s) at "
            f"{corroboration.value} corroboration."
        ),
    )

    uncertainty_level = rng.choice(_UNCERTAINTY_LEVELS_BY_SIGNAL[signal_level])
    if contradictory:
        uncertainty_level = UncertaintyLevel.VERY_HIGH

    include_bounds = "uncertainty_bounds" not in omissions
    lower_bound = None
    upper_bound = None
    if include_bounds:
        lower_bound = round(max(0.0, risk_score - rng.uniform(0.05, 0.15)), 3)
        upper_bound = round(min(1.0, risk_score + rng.uniform(0.05, 0.15)), 3)
    uncertainty = UncertaintyStatement(
        level=uncertainty_level,
        lower_bound=lower_bound,
        upper_bound=upper_bound,
        rationale=f"Reflects {corroboration.value} evidence corroboration for this scenario.",
    )

    narrative = ASSESSMENT_NARRATIVE_TEMPLATE.format(
        signal_level=signal_level.value,
        category_label=category_label,
        entity=primary_entity.display_name,
        location=location_name,
        evidence_count=evidence_count,
    )

    assessment = Assessment(
        assessment_id=_new_id(rng),
        subject_entity_ids=entity_ids,
        evidence_ids=evidence_ids,
        risk_score=risk_score,
        risk_tier=risk_tier,
        risk_factors=[risk_factor],
        confidence=confidence,
        uncertainty=uncertainty,
        narrative=narrative,
        generated_at=base_time,
        model_version=GENERATOR_VERSION,
        provenance=_make_provenance(rng, dataset_seed, base_time),
    )

    scenario_id = _new_id(rng)
    audit_event = AuditEvent(
        event_id=_new_id(rng),
        action=AuditAction.GENERATED,
        occurred_at=base_time,
        actor=GENERATOR_NAME,
        actor_type="synthetic_data_generator",
        subject_type="Scenario",
        subject_id=scenario_id,
        details={"signal_level": signal_level.value, "category": category.value},
    )

    title = f"{category_label.title()} Scenario {index}"

    return Scenario(
        scenario_id=scenario_id,
        title=title,
        signal_level=signal_level,
        is_contradictory=contradictory,
        is_incomplete=incomplete,
        entities=entities,
        source_records=[source_record],
        observed_events=[observed_event],
        evidence_items=evidence_items,
        assessment=assessment,
        audit_trail=[audit_event],
        seed=dataset_seed,
        generator_version=GENERATOR_VERSION,
        generated_at=base_time,
    )


def generate_dataset(seed: int, count: int) -> list[Scenario]:
    rng = random.Random(seed)
    scenarios: list[Scenario] = []
    for index in range(count):
        signal_level, contradictory, incomplete = COMBINATIONS[index % len(COMBINATIONS)]
        category = _EVENT_CATEGORIES[index % len(_EVENT_CATEGORIES)]
        scenarios.append(
            generate_scenario(rng, seed, index, signal_level, contradictory, incomplete, category)
        )
    return scenarios
