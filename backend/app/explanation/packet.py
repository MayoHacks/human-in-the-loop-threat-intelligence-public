"""Pure, no-I/O ``ExplanationPacket`` assembly (ADR-0013, Task 5A-4A, plan
section H's rule-based persistence-shape redesign).

``assemble_logistic_packet``/``assemble_rules_packet`` each build one
``ExplanationPacket`` plus **exactly one** ordered child-record family from
a pure computation result (``LogisticExplanation``/``RuleBasedExplanation``,
``app.explanation.logistic_explainer``/``rules_explainer``) plus the
caller-supplied identifying context the computation result itself cannot
know (``model_id``/``training_run_id`` for the logistic family -- see
``app.schemas.explanation.LogisticExplanation``'s own note on why those live
here, not there; ``dataset_snapshot_id``/``scenario_id``/
``retrieval_run_id``/``evidence_bundle_id``/``provenance``/``created_at``
for both).

Two dedicated functions, not one polymorphic one -- each is a pure function,
not a class, so an invalid family pairing can never even be *constructed*,
let alone returned: ``assemble_logistic_packet`` can only ever return
``FeatureContribution`` rows, ``assemble_rules_packet`` can only ever return
``RuleExplanationComponent`` rows. The defensive completeness checks below
(reusing ``ExplanationAggregateError`` -- the identical class the repository
boundary re-validates with, not a second differently-shaped mechanism) exist
only to fail closed against a hypothetical future bug in either function's
own body, not because either function has any code path that could return a
mismatched family today.

The packet's ``checksum`` field is left at a fixed placeholder
(``"0" * 64``) here -- computing and substituting the real checksum is the
persistence layer's responsibility (``app.adapters.postgres.retrieval_mappers
.recompute_explanation_checksum``), exactly mirroring
``CreateEvidenceBundleForScenario``'s identical placeholder-then-recompute
pattern for ``EvidenceBundle.checksum``.
"""

from datetime import datetime
from uuid import UUID, uuid4

from app.repositories.errors import ExplanationAggregateError
from app.schemas.enums import ExplanationKind
from app.schemas.explanation import (
    EXPLANATION_DISCLOSURE_TEXT,
    ExplanationPacket,
    FeatureContribution,
    LogisticExplanation,
    RuleBasedExplanation,
    RuleExplanationComponent,
)
from app.schemas.provenance import Provenance

EXPLANATION_SCHEMA_VERSION = "explanation-packet-v1"
EXPLANATION_GENERATOR_ID = "deterministic-explanation-generator"
EXPLANATION_GENERATOR_VERSION = "1.0.0"

_PLACEHOLDER_CHECKSUM = "0" * 64


def assemble_logistic_packet(
    explanation: LogisticExplanation,
    *,
    explanation_id: UUID,
    dataset_snapshot_id: UUID,
    scenario_id: UUID,
    model_id: UUID,
    training_run_id: UUID,
    retrieval_run_id: UUID | None,
    evidence_bundle_id: UUID | None,
    provenance: Provenance,
    created_at: datetime,
) -> tuple[ExplanationPacket, list[FeatureContribution]]:
    """Assembles a ``LOGISTIC_REGRESSION`` ``ExplanationPacket`` plus its
    ordered ``FeatureContribution`` rows, in ``feature_position`` order
    (the authoritative order already established by
    ``LogisticExplanation.feature_contributions``)."""
    feature_contributions = [
        FeatureContribution(
            feature_contribution_id=uuid4(),
            explanation_id=explanation_id,
            feature_position=value.feature_position,
            feature_name=value.feature_name,
            feature_set_version=value.feature_set_version,
            raw_value=value.raw_value,
            preprocessed_value=value.preprocessed_value,
            coefficient=value.coefficient,
            contribution=value.contribution,
        )
        for value in explanation.feature_contributions
    ]
    if not feature_contributions:
        raise ExplanationAggregateError(
            f"explanation {explanation_id}: LOGISTIC_REGRESSION packet would carry zero "
            "FeatureContribution rows -- a partial packet is never assembled"
        )

    packet = ExplanationPacket(
        explanation_id=explanation_id,
        schema_version=EXPLANATION_SCHEMA_VERSION,
        explanation_kind=ExplanationKind.LOGISTIC_REGRESSION,
        explanation_generator_id=EXPLANATION_GENERATOR_ID,
        explanation_generator_version=EXPLANATION_GENERATOR_VERSION,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        assessment_id=None,
        model_id=model_id,
        model_version=explanation.model_version,
        training_run_id=training_run_id,
        ruleset_id=None,
        ruleset_version=None,
        retrieval_run_id=retrieval_run_id,
        evidence_bundle_id=evidence_bundle_id,
        raw_probability=explanation.raw_probability,
        calibrated_probability=explanation.calibrated_probability,
        threshold=explanation.threshold,
        calibration_present=explanation.calibration_present,
        uncertainty_lower=explanation.uncertainty_lower,
        uncertainty_upper=explanation.uncertainty_upper,
        should_abstain=explanation.should_abstain,
        abstention_reason_codes=explanation.abstention_reason_codes,
        abstention_rationale=explanation.abstention_rationale,
        warnings=explanation.warnings,
        provenance=provenance,
        created_at=created_at,
        disclosure=EXPLANATION_DISCLOSURE_TEXT,
        checksum=_PLACEHOLDER_CHECKSUM,
    )
    return packet, feature_contributions


def assemble_rules_packet(
    explanation: RuleBasedExplanation,
    *,
    explanation_id: UUID,
    dataset_snapshot_id: UUID | None = None,
    scenario_id: UUID | None = None,
    retrieval_run_id: UUID | None = None,
    evidence_bundle_id: UUID | None = None,
    provenance: Provenance,
    created_at: datetime,
) -> tuple[ExplanationPacket, list[RuleExplanationComponent]]:
    """Assembles a ``DETERMINISTIC_RULES`` ``ExplanationPacket`` plus its
    ordered ``RuleExplanationComponent`` rows, in ``stable_order`` order --
    always the full fixed five-slot catalog (already guaranteed by
    ``RuleBasedExplanation``'s own construction-time validator).

    ``dataset_snapshot_id``/``scenario_id`` default to ``None`` -- a Phase 2
    ``Assessment`` carries no dataset-snapshot/scenario concept at all (see
    ``app.schemas.explanation.ExplanationPacket``'s own field-level note);
    both remain accepted, optional parameters in case a future caller (e.g.
    Task 5A-4B) legitimately has them to supply."""
    components = [
        RuleExplanationComponent(
            rule_component_id=uuid4(),
            explanation_id=explanation_id,
            rule_id=value.rule_id,
            rule_version=value.rule_version,
            stable_order=value.stable_order,
            triggered=value.triggered,
            contribution=value.contribution,
            supporting_evidence_ids=value.supporting_evidence_ids,
            description=value.description,
            warning=value.warning,
        )
        for value in explanation.components
    ]
    if not components:
        raise ExplanationAggregateError(
            f"explanation {explanation_id}: DETERMINISTIC_RULES packet would carry zero "
            "RuleExplanationComponent rows -- a partial packet is never assembled"
        )

    packet = ExplanationPacket(
        explanation_id=explanation_id,
        schema_version=EXPLANATION_SCHEMA_VERSION,
        explanation_kind=ExplanationKind.DETERMINISTIC_RULES,
        explanation_generator_id=EXPLANATION_GENERATOR_ID,
        explanation_generator_version=EXPLANATION_GENERATOR_VERSION,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        assessment_id=explanation.assessment_id,
        model_id=None,
        model_version=None,
        training_run_id=None,
        ruleset_id=explanation.ruleset_id,
        ruleset_version=explanation.ruleset_version,
        retrieval_run_id=retrieval_run_id,
        evidence_bundle_id=evidence_bundle_id,
        raw_probability=None,
        calibrated_probability=None,
        threshold=None,
        calibration_present=None,
        uncertainty_lower=explanation.uncertainty_lower,
        uncertainty_upper=explanation.uncertainty_upper,
        should_abstain=False,
        abstention_reason_codes=(),
        abstention_rationale=None,
        warnings=(),
        provenance=provenance,
        created_at=created_at,
        disclosure=EXPLANATION_DISCLOSURE_TEXT,
        checksum=_PLACEHOLDER_CHECKSUM,
    )
    return packet, components
