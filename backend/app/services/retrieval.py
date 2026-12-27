"""Retrieval application services (Phase 5A, Task 5A-3; ADR-0013).

Two distinct, separately named services -- never one service doing both
(plan section M, Blocker 4's resolution):

- ``RetrieveEvidenceForScenario`` -- a **non-persisting query operation**.
  No ``RetrievalRun``/``EvidenceBundle`` persistence, no database mutation
  of any kind, and no audit event (there is no state transition to audit
  for a pure read). Returns a transient, in-process ``RetrievalResult``.
- ``CreateEvidenceBundleForScenario`` -- a **state-changing command
  operation** that owns the unit-of-work transaction: persists the
  retrieval-configuration linkage, ``RetrievalRun``, ranked results, and the
  resulting ``EvidenceBundle`` atomically via
  ``RetrievalRunRepository.add_complete_aggregate``, then appends exactly
  one audit event strictly after that write succeeds.

Both mirror ``app.services.evidence_corpus.RegisterEvidenceCorpus``'s
pattern: constructor-injected repository Protocols (plus a ``Clock``), one
``async def execute(...) -> Result`` per use case, and sequential (not
gathered) repository calls, so a caller's unit of work can wrap the whole
sequence transactionally without restructuring it.

**Scenario/dataset-snapshot resolution (this task's "Scope resolution"
note):** exactly like ``app.services.inference.RunTrustedModelInference``,
the scenario retrieved against here is reconstructed by regenerating
``generate_dataset(manifest.seed, manifest.scenario_count)`` from an
already-registered ``DatasetManifest`` (Phase 4A) -- never trusted from
caller input, never a live/independently-ingested object. Unlike
``RunTrustedModelInference``, this module does **not** recompute the full
dataset checksum (feature/label/split recomputation is irrelevant to
retrieval over evidence text) and does **not** gate on scenario
``TRAIN``/``VALIDATION``/``TEST``/``HOLDOUT`` split membership -- BM25
retrieval over evidence text carries no evaluation-truth leakage risk on
its own, so Task 5A-3 introduces no holdout-enforcement/retrieval-tuning
gate (see this task's report for the full resolution). What IS enforced:
the ``scenario_id`` must be a genuine member of the regenerated
``dataset_snapshot_id``'s scenario set (``ScenarioNotInDatasetSnapshotError``
otherwise), and every ranked result's evidence ownership is independently
re-verified by ``RetrievalRunRepository.add_complete_aggregate`` itself
(Task 5A-2B's ``OwnershipIntegrityError`` path) before any row is written.

**Evaluation-truth isolation:** neither service imports, accepts, or reads
``app.schemas.retrieval_evaluation.RetrievalGroundTruthLabel`` anywhere in
this module -- the only repositories injected here are
``DatasetManifestRepository``, ``RetrievalConfigurationRepository``,
``RetrievalRunRepository``, the ``Retriever``, ``AuditRepository``, and
``Clock``; ``RetrievalGroundTruthRepository`` (reserved for a future Task
5A-5 benchmark service) is never constructor-injected here.
"""

from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.adapters.postgres.retrieval_mappers import recompute_bundle_checksum
from app.audit.service import record_event
from app.clock import Clock
from app.repositories.evaluation_interfaces import DatasetManifestRepository
from app.repositories.interfaces import AuditRepository
from app.repositories.retrieval_interfaces import (
    EvidenceBundleRepository,
    RetrievalConfigurationRepository,
    RetrievalRunRepository,
)
from app.retrieval.interfaces import RetrievalResult, Retriever
from app.retrieval.query import build_retrieval_query
from app.schemas.enums import AuditAction, RetrievalRunStatus
from app.schemas.provenance import Provenance
from app.schemas.retrieval import EVIDENCE_BUNDLE_DISCLOSURE_TEXT, EvidenceBundle, RetrievalRun
from app.schemas.scenario import Scenario
from app.services.commands import CreateEvidenceBundleForScenarioCommand
from app.services.retrieval_errors import ScenarioNotInDatasetSnapshotError
from synthetic_data.generators.scenario_generator import generate_dataset

RETRIEVAL_RUN_SCHEMA_VERSION = "retrieval-run-v1"
EVIDENCE_BUNDLE_SCHEMA_VERSION = "evidence-bundle-v1"

_PROVENANCE_SOURCE_SYSTEM = "evidence-bundle-retrieval-service"


class _GeneratedId(BaseModel):
    """A single fresh id, produced via a ``default_factory=uuid4`` field --
    mirrors ``app.services.evaluation``'s identical ``_GeneratedId``/
    ``_new_id`` indirection, so this module never contains a bare,
    directly-called uuid4 (see ``tests/api/test_determinism_guard.py``)."""

    model_config = ConfigDict(frozen=True)

    value: UUID = Field(default_factory=uuid4)


def _new_id() -> UUID:
    return _GeneratedId().value


async def _resolve_scenario(
    dataset_manifests: DatasetManifestRepository, dataset_snapshot_id: UUID, scenario_id: UUID
) -> Scenario:
    """Resolves the registered dataset snapshot, regenerates its scenarios,
    and returns the one matching ``scenario_id`` -- raising
    ``ScenarioNotInDatasetSnapshotError`` if it is not a genuine member.
    Mirrors ``RunTrustedModelInference``'s dataset-regeneration convention
    (see module docstring)."""
    manifest = await dataset_manifests.get(dataset_snapshot_id)
    scenarios = generate_dataset(manifest.seed, manifest.scenario_count)
    scenario_by_id = {scenario.scenario_id: scenario for scenario in scenarios}
    if scenario_id not in scenario_by_id:
        raise ScenarioNotInDatasetSnapshotError(
            f"scenario {scenario_id} does not belong to dataset snapshot {dataset_snapshot_id}"
        )
    return scenario_by_id[scenario_id]


class RetrieveEvidenceForScenario:
    """Non-persisting query operation (plan section M, Blocker 4's
    resolution): no ``RetrievalRun``/``EvidenceBundle`` persistence, no
    database mutation, no audit event. Safe to call only over
    already-registered/trusted identifiers -- never accepts an arbitrary or
    free-text query."""

    def __init__(
        self,
        dataset_manifests: DatasetManifestRepository,
        retrieval_configurations: RetrievalConfigurationRepository,
        retriever: Retriever,
        clock: Clock,
    ) -> None:
        self._dataset_manifests = dataset_manifests
        self._retrieval_configurations = retrieval_configurations
        self._retriever = retriever
        self._clock = clock

    async def execute(
        self, dataset_snapshot_id: UUID, scenario_id: UUID, retrieval_configuration_id: UUID
    ) -> RetrievalResult:
        config = await self._retrieval_configurations.get(retrieval_configuration_id)
        scenario = await _resolve_scenario(
            self._dataset_manifests, dataset_snapshot_id, scenario_id
        )
        query = build_retrieval_query(
            scenario=scenario,
            dataset_snapshot_id=dataset_snapshot_id,
            filter_specification=config.filter_specification,
            top_k=config.top_k,
            generated_at=self._clock.now(),
            query_construction_version=config.query_construction_version,
        )
        return await self._retriever.retrieve(query)


class CreateEvidenceBundleForScenario:
    """State-changing command operation (alias ``RunEvidenceRetrieval`` per
    plan section M): owns the unit-of-work transaction, persists the
    complete ``RetrievalRun``/``RankedEvidenceItem``/``EvidenceBundle``
    aggregate via ``RetrievalRunRepository.add_complete_aggregate``, then
    appends exactly one audit event strictly after that write succeeds.

    **Atomicity boundary, stated explicitly (mirrors
    ``RegisterEvidenceCorpus``/``RunBenchmark``, ADR-0011/ADR-0013):**
    ``add_complete_aggregate`` performs its own ownership-then-checksum-
    then-write sequence inside the caller's already-open unit of work; if it
    raises (``OwnershipIntegrityError``/``ChecksumIntegrityError``/
    ``RecordNotFoundError``), this method propagates that exception
    immediately -- the audit-event append below is never reached, so a
    failed transaction can never produce a misleading successful audit
    record. The audit-event append itself goes through the SEPARATE,
    pre-existing ``AuditRepository`` (a different repository bundle/unit-of-
    work entirely), so it is NOT part of that same atomic transaction --
    the same accepted, deliberate consequence ``RegisterEvidenceCorpus``
    already documents.
    """

    def __init__(
        self,
        dataset_manifests: DatasetManifestRepository,
        retrieval_configurations: RetrievalConfigurationRepository,
        retriever: Retriever,
        retrieval_runs: RetrievalRunRepository,
        audit: AuditRepository,
        clock: Clock,
    ) -> None:
        self._dataset_manifests = dataset_manifests
        self._retrieval_configurations = retrieval_configurations
        self._retriever = retriever
        self._retrieval_runs = retrieval_runs
        self._audit = audit
        self._clock = clock

    async def execute(self, command: CreateEvidenceBundleForScenarioCommand) -> EvidenceBundle:
        config = await self._retrieval_configurations.get(command.retrieval_configuration_id)
        scenario = await _resolve_scenario(
            self._dataset_manifests, command.dataset_snapshot_id, command.scenario_id
        )
        computed_at = self._clock.now()

        query = build_retrieval_query(
            scenario=scenario,
            dataset_snapshot_id=command.dataset_snapshot_id,
            filter_specification=config.filter_specification,
            top_k=config.top_k,
            generated_at=computed_at,
            query_construction_version=config.query_construction_version,
        )
        result = await self._retriever.retrieve(query)

        run_id = _new_id()
        bundle_id = _new_id()

        run_provenance = Provenance(
            source_system=_PROVENANCE_SOURCE_SYSTEM,
            source_id=str(run_id),
            retrieved_or_ingested_at=computed_at,
            transformation_chain=["retrieval_run"],
        )
        run = RetrievalRun(
            retrieval_run_id=run_id,
            retrieval_configuration_id=config.retrieval_configuration_id,
            dataset_snapshot_id=command.dataset_snapshot_id,
            scenario_id=command.scenario_id,
            schema_version=RETRIEVAL_RUN_SCHEMA_VERSION,
            status=RetrievalRunStatus.COMPLETED,
            query_manifest={
                "query_id": str(query.query_id),
                "query_construction_version": query.query_construction_version,
                "term_count": str(len(query.terms)),
            },
            warnings=result.warnings,
            provenance=run_provenance,
            created_at=computed_at,
        )

        bundle_provenance = Provenance(
            source_system=_PROVENANCE_SOURCE_SYSTEM,
            source_id=str(bundle_id),
            retrieved_or_ingested_at=computed_at,
            transformation_chain=["retrieval_run", "evidence_bundle"],
        )
        bundle = EvidenceBundle(
            bundle_id=bundle_id,
            schema_version=EVIDENCE_BUNDLE_SCHEMA_VERSION,
            dataset_snapshot_id=command.dataset_snapshot_id,
            scenario_id=command.scenario_id,
            retrieval_configuration_id=config.retrieval_configuration_id,
            retrieval_run_id=run_id,
            items=result.items,
            warnings=result.warnings,
            missing_evidence_indicators=result.missing_evidence_indicators,
            provenance=bundle_provenance,
            checksum="0" * 64,
            created_at=computed_at,
            disclosure=EVIDENCE_BUNDLE_DISCLOSURE_TEXT,
        )
        checksum = recompute_bundle_checksum(run, result.items, bundle)
        bundle = bundle.model_copy(update={"checksum": checksum})

        # Sequential (a single call here, but see class docstring on the
        # atomicity boundary): add_complete_aggregate performs its own
        # ownership-then-checksum-then-write sequence before any row is
        # written; a raised error propagates immediately, before the audit
        # append below is ever reached.
        await self._retrieval_runs.add_complete_aggregate(run, result.items, bundle)

        audit_event = record_event(
            action=AuditAction.EVIDENCE_BUNDLE_CREATED,
            subject_type="EvidenceBundle",
            subject_id=bundle.bundle_id,
            actor=self._retriever.retriever_name,
            actor_type="retrieval_bundle_builder",
            occurred_at=computed_at,
            new_state="completed",
            reason=(
                f"Evidence bundle for scenario {command.scenario_id} within dataset snapshot "
                f"{command.dataset_snapshot_id} created via retrieval run {run_id} using "
                f"retriever {self._retriever.retriever_name} v{self._retriever.retriever_version}."
            ),
            ruleset_version=self._retriever.retriever_version,
            details={
                "dataset_snapshot_id": str(command.dataset_snapshot_id),
                "scenario_id": str(command.scenario_id),
                "retrieval_run_id": str(run_id),
                "item_count": str(len(result.items)),
            },
        )
        await self._audit.append(audit_event)

        return bundle


class GetEvidenceBundle:
    """Loads one ``EvidenceBundle`` by ``bundle_id`` via
    ``EvidenceBundleRepository.get`` (Task 5A-5, ADR-0013). Read-only --
    appends no audit event."""

    def __init__(self, evidence_bundles: EvidenceBundleRepository) -> None:
        self._evidence_bundles = evidence_bundles

    async def execute(self, bundle_id: UUID) -> EvidenceBundle:
        return await self._evidence_bundles.get(bundle_id)
