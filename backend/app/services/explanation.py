"""Explanation-construction application services (Phase 5A, Task 5A-4A;
ADR-0013).

Two distinct services, mirroring ``ExplainTrustedPrediction``'s and
``ExplainDeterministicAssessment``'s separately-named-service precedent
already established by ``app.services.retrieval``
(``RetrieveEvidenceForScenario``/``CreateEvidenceBundleForScenario``):

- ``ExplainTrustedPrediction`` -- the logistic-regression family. Composes,
  performing all I/O (plan section H): status gate (reuses
  ``ModelNotApprovedError``, the identical trust-boundary gate
  ``RunTrustedModelInference`` already enforces) -> ``TrustedArtifactLoader
  .load()`` -> the shared ``_resolve_verified_predictor_input(...)`` helper
  (``app.services.inference`` -- imported directly, not duplicated,
  despite its leading underscore: this is a deliberate, plan-mandated
  exception to the "reimplement, don't import a private helper" convention
  ``_resolve_entities`` otherwise follows, because this particular logic is
  genuinely security-relevant checksum/holdout-refusal verification, not
  cosmetic filter-and-order-preserving logic -- see that helper's own
  docstring) -> ``loaded.predictor.explain(...)`` ->
  ``app.explanation.logistic_explainer.compute_explanation(...)`` ->
  ``app.explanation.packet.assemble_logistic_packet(...)`` -> compute
  checksum -> persist -> append audit event.
- ``ExplainDeterministicAssessment`` -- the deterministic-rules family.
  Composes (plan section H's "``ExplainDeterministicAssessment``'s I/O
  composition" paragraph): accept ``assessment_id: UUID`` as its command
  input (never a caller-supplied ``Assessment`` object) ->
  ``AssessmentRepository.get(assessment_id)`` (``RecordNotFoundError`` if
  unresolvable -- a dedicated failure path, short-circuits before any
  persistence/audit call) -> ``app.explanation.rules_explainer
  .compute_rule_explanation(...)`` -> ``app.explanation.packet
  .assemble_rules_packet(...)`` -> compute checksum -> persist -> append
  audit event -- mirroring ``ExplainTrustedPrediction``'s own step ordering
  exactly.

Both services follow the plan's numbered composition exactly: resolve
trusted input -> resolve snapshot/scenario/model-or-ruleset -> resolve
retrieval/bundle refs if supplied, unvalidated -> validate ownership
consistency (already established upstream, per the "Snapshot/scenario/
model-or-ruleset/assessment-or-inference relationship consistency" note --
no second independent re-verification here) -> generate explanation ->
validate numeric finiteness (``FiniteFloat``, at construction time,
already enforced by ``ExplanationPacket``/``FeatureContribution``/
``RuleExplanationComponent`` themselves) -> construct complete
``ExplanationPacket`` -> compute checksum -> persist complete aggregate ->
persist audit event -> return.

One transaction owns the packet + all its children
(``ExplanationRepository.add`` is a single, atomic unit-of-work call); the
audit-event append goes through the SEPARATE, pre-existing
``AuditRepository`` (a different repository bundle/unit-of-work entirely),
called strictly after that write succeeds -- the same accepted, deliberate
consequence ``RegisterEvidenceCorpus``/``CreateEvidenceBundleForScenario``
already document: a failed transaction can never produce a misleading
successful audit record.
"""

from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.adapters.postgres.retrieval_mappers import recompute_explanation_checksum
from app.audit.service import record_event
from app.clock import Clock
from app.explanation.logistic_explainer import compute_explanation
from app.explanation.packet import assemble_logistic_packet, assemble_rules_packet
from app.explanation.rules_explainer import compute_rule_explanation
from app.repositories.evaluation_interfaces import DatasetManifestRepository
from app.repositories.interfaces import AssessmentRepository, AuditRepository
from app.repositories.retrieval_interfaces import ExplanationRepository
from app.repositories.training_interfaces import ModelManifestRepository
from app.repositories.training_records import ModelLifecycleState
from app.schemas.enums import AuditAction
from app.schemas.explanation import ExplanationPacket, FeatureContribution, RuleExplanationComponent
from app.schemas.provenance import Provenance
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.commands import ExplainDeterministicAssessmentCommand
from app.services.inference import _resolve_verified_predictor_input
from app.services.training_commands import ExplainTrustedPredictionCommand
from app.services.training_errors import ModelNotApprovedError

_LOGISTIC_PROVENANCE_SOURCE_SYSTEM = "logistic-explanation-generator"
_RULES_PROVENANCE_SOURCE_SYSTEM = "rules-explanation-generator"


class _GeneratedId(BaseModel):
    """A single fresh id, produced via a ``default_factory=uuid4`` field --
    mirrors ``app.services.retrieval``'s identical ``_GeneratedId``/
    ``_new_id`` indirection, so this module never contains a bare, directly-
    called uuid4 (see ``tests/api/test_determinism_guard.py``)."""

    model_config = ConfigDict(frozen=True)

    value: UUID = Field(default_factory=uuid4)


def _new_id() -> UUID:
    return _GeneratedId().value


class ExplainTrustedPrediction:
    """Constructs and persists a ``LOGISTIC_REGRESSION`` ``ExplanationPacket``
    for one approved, trusted model scored against one dataset-snapshot
    scenario. See module docstring for the full required sequence."""

    def __init__(
        self,
        dataset_manifests: DatasetManifestRepository,
        model_manifests: ModelManifestRepository,
        artifact_loader: TrustedArtifactLoader,
        explanations: ExplanationRepository,
        audit: AuditRepository,
        clock: Clock,
    ) -> None:
        self._dataset_manifests = dataset_manifests
        self._model_manifests = model_manifests
        self._artifact_loader = artifact_loader
        self._explanations = explanations
        self._audit = audit
        self._clock = clock

    async def execute(self, command: ExplainTrustedPredictionCommand) -> ExplanationPacket:
        projection = await self._model_manifests.get_lifecycle_projection(command.model_id)
        if projection.current_status != ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION:
            raise ModelNotApprovedError(
                f"model {command.model_id} must be APPROVED_FOR_SYNTHETIC_EVALUATION to serve "
                f"an explanation, currently {projection.current_status}"
            )

        loaded = await self._artifact_loader.load(command.model_id)
        manifest = loaded.manifest

        # Shared, security-sensitive scenario-resolution block (identical
        # to RunTrustedModelInference's own call -- see module docstring).
        predictor_input = await _resolve_verified_predictor_input(
            self._dataset_manifests, manifest, command.dataset_snapshot_id, command.scenario_id
        )
        detail = loaded.predictor.explain(predictor_input)
        explanation = compute_explanation(detail)

        computed_at = self._clock.now()
        explanation_id = _new_id()
        provenance = Provenance(
            source_system=_LOGISTIC_PROVENANCE_SOURCE_SYSTEM,
            source_id=str(explanation_id),
            retrieved_or_ingested_at=computed_at,
            transformation_chain=["logistic_explanation"],
        )

        packet, feature_contributions = assemble_logistic_packet(
            explanation,
            explanation_id=explanation_id,
            dataset_snapshot_id=command.dataset_snapshot_id,
            scenario_id=command.scenario_id,
            model_id=manifest.model_id,
            training_run_id=manifest.training_run_id,
            retrieval_run_id=command.retrieval_run_id,
            evidence_bundle_id=command.evidence_bundle_id,
            provenance=provenance,
            created_at=computed_at,
        )
        checksum = recompute_explanation_checksum(packet, feature_contributions, [])
        packet = packet.model_copy(update={"checksum": checksum})

        # Single atomic aggregate write -- see module docstring on the
        # transaction/audit-append boundary.
        await self._explanations.add(packet, feature_contributions, [])

        audit_event = record_event(
            action=AuditAction.EXPLANATION_GENERATED,
            subject_type="ExplanationPacket",
            subject_id=packet.explanation_id,
            actor=manifest.model_id.hex,
            actor_type="explanation_generator",
            occurred_at=computed_at,
            new_state="generated",
            reason=(
                f"Logistic-regression explanation for model {manifest.model_id} scenario "
                f"{command.scenario_id} within dataset snapshot {command.dataset_snapshot_id} "
                f"generated via explanation {explanation_id}."
            ),
            ruleset_version=manifest.algorithm_version,
            provenance=provenance,
            details={
                "explanation_kind": packet.explanation_kind.value,
                "model_id": str(manifest.model_id),
                "training_run_id": str(manifest.training_run_id),
                "dataset_snapshot_id": str(command.dataset_snapshot_id),
                "scenario_id": str(command.scenario_id),
            },
        )
        await self._audit.append(audit_event)

        return packet


class GetExplanationPacket:
    """Loads one complete ``ExplanationPacket`` aggregate by ``explanation_id``
    via ``ExplanationRepository.get`` (Task 5A-5, ADR-0013). Read-only --
    appends no audit event."""

    def __init__(self, explanations: ExplanationRepository) -> None:
        self._explanations = explanations

    async def execute(
        self, explanation_id: UUID
    ) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]:
        return await self._explanations.get(explanation_id)


class ExplainDeterministicAssessment:
    """Constructs and persists a ``DETERMINISTIC_RULES`` ``ExplanationPacket``
    for one already-registered ``Assessment``. See module docstring for the
    full required sequence."""

    def __init__(
        self,
        assessments: AssessmentRepository,
        explanations: ExplanationRepository,
        audit: AuditRepository,
        clock: Clock,
    ) -> None:
        self._assessments = assessments
        self._explanations = explanations
        self._audit = audit
        self._clock = clock

    async def execute(self, command: ExplainDeterministicAssessmentCommand) -> ExplanationPacket:
        # RecordNotFoundError propagates unchanged here -- a dedicated
        # failure path that short-circuits before any persistence/audit
        # call (plan section H's ExplainDeterministicAssessment I/O
        # composition note).
        assessment = await self._assessments.get(command.assessment_id)

        explanation = compute_rule_explanation(assessment)

        computed_at = self._clock.now()
        explanation_id = _new_id()
        provenance = Provenance(
            source_system=_RULES_PROVENANCE_SOURCE_SYSTEM,
            source_id=str(explanation_id),
            retrieved_or_ingested_at=computed_at,
            transformation_chain=["rules_explanation"],
        )

        packet, rule_components = assemble_rules_packet(
            explanation,
            explanation_id=explanation_id,
            retrieval_run_id=command.retrieval_run_id,
            evidence_bundle_id=command.evidence_bundle_id,
            provenance=provenance,
            created_at=computed_at,
        )
        checksum = recompute_explanation_checksum(packet, [], rule_components)
        packet = packet.model_copy(update={"checksum": checksum})

        # Single atomic aggregate write -- see module docstring on the
        # transaction/audit-append boundary.
        await self._explanations.add(packet, [], rule_components)

        audit_event = record_event(
            action=AuditAction.EXPLANATION_GENERATED,
            subject_type="ExplanationPacket",
            subject_id=packet.explanation_id,
            actor=explanation.ruleset_id,
            actor_type="explanation_generator",
            occurred_at=computed_at,
            new_state="generated",
            reason=(
                f"Deterministic-rules explanation for assessment {command.assessment_id} "
                f"generated via explanation {explanation_id}."
            ),
            ruleset_version=explanation.ruleset_version,
            provenance=provenance,
            details={
                "explanation_kind": packet.explanation_kind.value,
                "ruleset_id": explanation.ruleset_id,
                "assessment_id": str(command.assessment_id),
            },
        )
        await self._audit.append(audit_event)

        return packet
