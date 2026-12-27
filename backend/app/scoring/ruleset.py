from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import EventCategory

# Every numeric field below is an arbitrary-but-documented academic choice,
# not derived from any real scoring methodology -- consistent with the
# RISK_TIER_* constants in app.schemas.assessment. Centralizing them here
# (rather than scattering magic numbers through the scoring code) is what
# makes them "configurable" per the Phase 2 objective: swapping to a new
# RiskRuleset instance changes scoring behavior without touching
# app.scoring.rules at all.
#
# Known limitation: EvidenceItem (Phase 1) has no explicit polarity field --
# there is no way to record that a specific piece of evidence argues
# *against* elevated risk, only how reliable it is (``reliability``) and how
# well corroborated it is (``corroboration_status``). This ruleset uses
# those two fields as a proxy for positive/negative/contradictory evidence
# signal. Adding a true supports/refutes field to EvidenceItem would be a
# Phase 1 schema change and is out of scope for Phase 2.


class RiskRuleset(BaseModel):
    """A versioned, documented set of deterministic scoring weights.

    Two calls to ``app.scoring.rules.compute_assessment`` with the same
    inputs and the same RiskRuleset always produce the same output -- this
    model carries no randomness and no external state.
    """

    model_config = ConfigDict(frozen=True)

    version: str
    category_base_severity: dict[EventCategory, float] = Field(
        description="Base risk contribution per EventCategory, before any "
        "entity-affiliation or evidence adjustment. Must cover every "
        "EventCategory member."
    )

    adversarial_affiliation_weight: float = Field(default=0.15, ge=0.0, le=1.0)
    friendly_affiliation_discount: float = Field(default=0.10, ge=0.0, le=1.0)
    corroborated_evidence_bonus: float = Field(default=0.15, ge=0.0, le=1.0)
    contradicted_evidence_penalty: float = Field(default=0.20, ge=0.0, le=1.0)

    base_confidence: float = Field(default=0.30, ge=0.0, le=1.0)
    confidence_per_high_reliability: float = Field(default=0.08, ge=0.0)
    confidence_per_medium_reliability: float = Field(default=0.04, ge=0.0)
    confidence_corroborated_bonus: float = Field(default=0.15, ge=0.0, le=1.0)
    confidence_contradiction_penalty: float = Field(default=0.25, ge=0.0, le=1.0)
    confidence_missing_evidence_penalty: float = Field(default=0.30, ge=0.0, le=1.0)

    base_uncertainty: float = Field(default=0.35, ge=0.0, le=1.0)
    uncertainty_reduction_per_corroborated: float = Field(default=0.15, ge=0.0, le=1.0)
    uncertainty_increase_per_contradicted: float = Field(default=0.30, ge=0.0, le=1.0)
    uncertainty_increase_missing_evidence: float = Field(default=0.25, ge=0.0, le=1.0)
    uncertainty_increase_per_gap: float = Field(default=0.05, ge=0.0, le=1.0)
    uncertainty_bound_spread_factor: float = Field(default=0.5, ge=0.0, le=1.0)
    uncertainty_level_low_max: float = Field(default=0.25, ge=0.0, le=1.0)
    uncertainty_level_moderate_max: float = Field(default=0.5, ge=0.0, le=1.0)
    uncertainty_level_high_max: float = Field(default=0.75, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _check_category_coverage(self) -> Self:
        missing = set(EventCategory) - set(self.category_base_severity)
        if missing:
            names = sorted(category.value for category in missing)
            raise ValueError(f"category_base_severity is missing entries for: {names}")
        return self

    @model_validator(mode="after")
    def _check_uncertainty_bands_ordered(self) -> Self:
        if not (
            self.uncertainty_level_low_max
            <= self.uncertainty_level_moderate_max
            <= self.uncertainty_level_high_max
        ):
            raise ValueError(
                "uncertainty_level_low_max <= uncertainty_level_moderate_max "
                "<= uncertainty_level_high_max must hold"
            )
        return self


DEFAULT_RULESET = RiskRuleset(
    version="ruleset-2026.1",
    category_base_severity={
        EventCategory.FORCE_PROTECTION_ANOMALY: 0.35,
        EventCategory.CONTESTED_LOGISTICS: 0.30,
        EventCategory.COMMUNICATIONS_DEGRADATION: 0.25,
        EventCategory.CYBER_ENABLED_OPERATIONAL_DISRUPTION: 0.40,
        EventCategory.SUSPICIOUS_MOVEMENT_OR_POSTURE_CHANGE: 0.30,
        EventCategory.INFRASTRUCTURE_INTERRUPTION: 0.35,
        EventCategory.COORDINATED_MULTI_DOMAIN_INDICATORS: 0.45,
        EventCategory.DECEPTION_OR_CONFLICTING_EVIDENCE: 0.20,
        EventCategory.ESCALATION_RISK_MONITORING: 0.30,
        EventCategory.INCOMPLETE_INFORMATION_ASSESSMENT: 0.15,
    },
)
