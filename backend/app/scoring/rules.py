from datetime import datetime
from uuid import UUID

from app.schemas.assessment import (
    Assessment,
    ConfidenceStatement,
    RiskFactor,
    UncertaintyStatement,
    risk_tier_for_score,
)
from app.schemas.entities import SyntheticEntity
from app.schemas.enums import (
    AffiliationStance,
    CorroborationStatus,
    EvidenceReliability,
    UncertaintyLevel,
)
from app.schemas.evidence import EvidenceItem
from app.schemas.records import ObservedEvent
from app.scoring.ruleset import DEFAULT_RULESET, RiskRuleset

_CORROBORATING_STATUSES = (
    CorroborationStatus.CORROBORATED,
    CorroborationStatus.PARTIALLY_CORROBORATED,
)


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _linked_evidence(event: ObservedEvent, evidence: list[EvidenceItem]) -> list[EvidenceItem]:
    return [item for item in evidence if item.observed_event_id == event.event_id]


def _resolve_entities(
    event: ObservedEvent, entities: list[SyntheticEntity]
) -> list[SyntheticEntity]:
    by_id = {entity.entity_id: entity for entity in entities}
    return [by_id[entity_id] for entity_id in event.entity_ids if entity_id in by_id]


def _information_gaps(
    event: ObservedEvent,
    linked_evidence: list[EvidenceItem],
    resolved_entities: list[SyntheticEntity],
) -> list[str]:
    gaps: list[str] = []

    if not linked_evidence:
        gaps.append("No evidence items are linked to this event.")
    else:
        if not any(
            item.reliability in (EvidenceReliability.HIGH, EvidenceReliability.MEDIUM)
            for item in linked_evidence
        ):
            gaps.append("No medium- or high-reliability evidence is available.")
        if all(
            item.corroboration_status == CorroborationStatus.UNCORROBORATED
            for item in linked_evidence
        ):
            gaps.append("No evidence item has been corroborated.")

    if not event.entity_ids:
        gaps.append("No subject entities are linked to this event.")

    resolved_ids = {entity.entity_id for entity in resolved_entities}
    for entity_id in event.entity_ids:
        if entity_id not in resolved_ids:
            gaps.append(f"Entity {entity_id} referenced by the event could not be resolved.")

    return gaps


def compute_assessment(
    event: ObservedEvent,
    evidence: list[EvidenceItem],
    entities: list[SyntheticEntity],
    ruleset: RiskRuleset = DEFAULT_RULESET,
    *,
    generated_at: datetime,
) -> Assessment:
    """Pure, deterministic rule-based scorer.

    Identical ``event``/``evidence``/``entities``/``ruleset`` always produce
    an identical ``risk_score``, ``risk_tier``, ``risk_factors``,
    ``confidence``, ``uncertainty``, and ``information_gaps`` (the only
    non-deterministic field is ``assessment_id``, freshly generated per call
    like every other Phase 1 model). No randomness, no wall-clock reads --
    ``generated_at`` is caller-supplied.
    """
    linked_evidence = _linked_evidence(event, evidence)
    resolved_entities = _resolve_entities(event, entities)
    gaps = _information_gaps(event, linked_evidence, resolved_entities)

    total = len(linked_evidence)
    corroborated_ids: list[UUID] = [
        item.evidence_id
        for item in linked_evidence
        if item.corroboration_status in _CORROBORATING_STATUSES
    ]
    contradicted_ids: list[UUID] = [
        item.evidence_id
        for item in linked_evidence
        if item.corroboration_status == CorroborationStatus.CONTRADICTED
    ]
    uncorroborated_count = sum(
        1
        for item in linked_evidence
        if item.corroboration_status == CorroborationStatus.UNCORROBORATED
    )
    high_reliability_count = sum(
        1 for item in linked_evidence if item.reliability == EvidenceReliability.HIGH
    )
    medium_reliability_count = sum(
        1 for item in linked_evidence if item.reliability == EvidenceReliability.MEDIUM
    )

    has_adversarial = any(
        entity.affiliation == AffiliationStance.ADVERSARIAL for entity in resolved_entities
    )
    all_friendly = bool(resolved_entities) and all(
        entity.affiliation == AffiliationStance.FRIENDLY for entity in resolved_entities
    )

    # --- risk score & factors (fixed order: category, affiliation, corroboration, contradiction) --
    factors: list[RiskFactor] = []
    raw = ruleset.category_base_severity[event.category]
    factors.append(
        RiskFactor(
            description=f"Base severity for event category '{event.category.value}'.",
            weight=round(_clamp(raw), 3),
        )
    )

    if has_adversarial:
        raw += ruleset.adversarial_affiliation_weight
        factors.append(
            RiskFactor(
                description=(
                    "At least one subject entity has an adversarial affiliation, "
                    "increasing risk."
                ),
                weight=round(_clamp(ruleset.adversarial_affiliation_weight), 3),
            )
        )
    elif all_friendly:
        raw -= ruleset.friendly_affiliation_discount
        factors.append(
            RiskFactor(
                description=(
                    "All subject entities have a friendly affiliation, decreasing risk."
                ),
                weight=round(_clamp(ruleset.friendly_affiliation_discount), 3),
            )
        )

    if total:
        corroboration_contribution = ruleset.corroborated_evidence_bonus * (
            len(corroborated_ids) / total
        )
        if corroboration_contribution:
            raw += corroboration_contribution
            factors.append(
                RiskFactor(
                    description="Corroborated evidence increases confidence in elevated risk.",
                    weight=round(_clamp(corroboration_contribution), 3),
                    supporting_evidence_ids=corroborated_ids,
                )
            )
        contradiction_contribution = ruleset.contradicted_evidence_penalty * (
            len(contradicted_ids) / total
        )
        if contradiction_contribution:
            raw -= contradiction_contribution
            factors.append(
                RiskFactor(
                    description="Contradicted evidence reduces confidence in elevated risk.",
                    weight=round(_clamp(contradiction_contribution), 3),
                    supporting_evidence_ids=contradicted_ids,
                )
            )

    risk_score = round(_clamp(raw), 3)
    risk_tier = risk_tier_for_score(risk_score)

    # --- confidence: driven by evidence quality/quantity ---
    confidence_raw = (
        ruleset.base_confidence
        + ruleset.confidence_per_high_reliability * high_reliability_count
        + ruleset.confidence_per_medium_reliability * medium_reliability_count
    )
    if total:
        confidence_raw += ruleset.confidence_corroborated_bonus * (len(corroborated_ids) / total)
        confidence_raw -= ruleset.confidence_contradiction_penalty * (
            len(contradicted_ids) / total
        )
    else:
        confidence_raw -= ruleset.confidence_missing_evidence_penalty
    confidence_score = round(_clamp(confidence_raw), 3)
    confidence = ConfidenceStatement(
        score=confidence_score,
        basis=(
            f"Derived from {total} linked evidence item(s): {high_reliability_count} "
            f"high-reliability, {medium_reliability_count} medium-reliability, "
            f"{len(corroborated_ids)} corroborated, {len(contradicted_ids)} contradicted."
        ),
    )

    # --- uncertainty: driven by contradiction and missing evidence, independent of confidence ---
    uncertainty_raw = ruleset.base_uncertainty
    if total:
        uncertainty_raw -= ruleset.uncertainty_reduction_per_corroborated * (
            len(corroborated_ids) / total
        )
        uncertainty_raw += ruleset.uncertainty_increase_per_contradicted * (
            len(contradicted_ids) / total
        )
    else:
        uncertainty_raw += ruleset.uncertainty_increase_missing_evidence
    uncertainty_raw += ruleset.uncertainty_increase_per_gap * len(gaps)
    uncertainty_value = _clamp(uncertainty_raw)

    if uncertainty_value < ruleset.uncertainty_level_low_max:
        level = UncertaintyLevel.LOW
    elif uncertainty_value < ruleset.uncertainty_level_moderate_max:
        level = UncertaintyLevel.MODERATE
    elif uncertainty_value < ruleset.uncertainty_level_high_max:
        level = UncertaintyLevel.HIGH
    else:
        level = UncertaintyLevel.VERY_HIGH

    spread = uncertainty_value * ruleset.uncertainty_bound_spread_factor
    lower_bound = round(_clamp(risk_score - spread), 3)
    upper_bound = round(_clamp(risk_score + spread), 3)
    uncertainty = UncertaintyStatement(
        level=level,
        lower_bound=lower_bound,
        upper_bound=upper_bound,
        rationale=(
            f"Uncertainty level {level.value} reflects {len(contradicted_ids)} contradicted "
            f"and {uncorroborated_count} uncorroborated evidence item(s) out of {total} linked, "
            f"plus {len(gaps)} identified information gap(s)."
        ),
    )

    narrative = (
        f"Deterministic rule-based assessment of a '{event.category.value}' event. "
        f"Risk score {risk_score:.3f} ({risk_tier.value}); confidence {confidence_score:.3f}; "
        f"uncertainty {level.value}. This is decision support only and requires human review; "
        "it is not a determination of fact and does not recommend any autonomous, targeting, "
        "or operational response action."
    )

    provenance = event.provenance.model_copy(
        update={
            "transformation_chain": [
                *event.provenance.transformation_chain,
                f"scored-by:{ruleset.version}",
            ],
        }
    )

    return Assessment(
        subject_entity_ids=list(event.entity_ids),
        evidence_ids=[item.evidence_id for item in linked_evidence],
        risk_score=risk_score,
        risk_tier=risk_tier,
        risk_factors=factors,
        confidence=confidence,
        uncertainty=uncertainty,
        narrative=narrative,
        information_gaps=gaps,
        generated_at=generated_at,
        model_version=ruleset.version,
        provenance=provenance,
    )


class RuleBasedRiskModel:
    """Deterministic ``RiskModel`` implementation backed by a ``RiskRuleset``."""

    def __init__(self, ruleset: RiskRuleset = DEFAULT_RULESET) -> None:
        self._ruleset = ruleset

    def assess(
        self,
        event: ObservedEvent,
        evidence: list[EvidenceItem],
        entities: list[SyntheticEntity],
        *,
        generated_at: datetime,
    ) -> Assessment:
        return compute_assessment(
            event, evidence, entities, self._ruleset, generated_at=generated_at
        )
