"""Mapper from a stored ``ExplanationPacket`` aggregate to its response DTO
(ADR-0013, Task 5A-5)."""

from app.api.v1.schemas.explanations import (
    ExplanationPacketResponse,
    FeatureContributionResponse,
    RuleExplanationComponentResponse,
)
from app.schemas.explanation import ExplanationPacket, FeatureContribution, RuleExplanationComponent


def feature_contribution_to_response(value: FeatureContribution) -> FeatureContributionResponse:
    return FeatureContributionResponse(
        feature_contribution_id=value.feature_contribution_id,
        explanation_id=value.explanation_id,
        feature_position=value.feature_position,
        feature_name=value.feature_name,
        feature_set_version=value.feature_set_version,
        raw_value=value.raw_value,
        preprocessed_value=value.preprocessed_value,
        coefficient=value.coefficient,
        contribution=value.contribution,
    )


def rule_explanation_component_to_response(
    value: RuleExplanationComponent,
) -> RuleExplanationComponentResponse:
    return RuleExplanationComponentResponse(
        rule_component_id=value.rule_component_id,
        explanation_id=value.explanation_id,
        rule_id=value.rule_id.value,
        rule_version=value.rule_version,
        stable_order=value.stable_order,
        triggered=value.triggered,
        contribution=value.contribution,
        supporting_evidence_ids=list(value.supporting_evidence_ids),
        description=value.description,
        warning=value.warning,
    )


def explanation_packet_to_response(
    packet: ExplanationPacket,
    feature_contributions: list[FeatureContribution],
    rule_components: list[RuleExplanationComponent],
) -> ExplanationPacketResponse:
    return ExplanationPacketResponse(
        explanation_id=packet.explanation_id,
        schema_version=packet.schema_version,
        explanation_kind=packet.explanation_kind.value,
        explanation_generator_id=packet.explanation_generator_id,
        explanation_generator_version=packet.explanation_generator_version,
        dataset_snapshot_id=packet.dataset_snapshot_id,
        scenario_id=packet.scenario_id,
        assessment_id=packet.assessment_id,
        model_id=packet.model_id,
        model_version=packet.model_version,
        training_run_id=packet.training_run_id,
        ruleset_id=packet.ruleset_id,
        ruleset_version=packet.ruleset_version,
        retrieval_run_id=packet.retrieval_run_id,
        evidence_bundle_id=packet.evidence_bundle_id,
        raw_probability=packet.raw_probability,
        calibrated_probability=packet.calibrated_probability,
        threshold=packet.threshold,
        calibration_present=packet.calibration_present,
        uncertainty_lower=packet.uncertainty_lower,
        uncertainty_upper=packet.uncertainty_upper,
        should_abstain=packet.should_abstain,
        abstention_reason_codes=list(packet.abstention_reason_codes),
        abstention_rationale=packet.abstention_rationale,
        warnings=[warning.value for warning in packet.warnings],
        is_synthetic=packet.is_synthetic,
        created_at=packet.created_at,
        disclosure=packet.disclosure,
        checksum=packet.checksum,
        provenance=packet.provenance.model_dump(mode="json"),
        feature_contributions=[
            feature_contribution_to_response(value) for value in feature_contributions
        ],
        rule_components=[
            rule_explanation_component_to_response(value) for value in rule_components
        ],
    )
