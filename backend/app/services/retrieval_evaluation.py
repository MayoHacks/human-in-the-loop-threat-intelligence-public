"""Retrieval-evaluation-benchmark application services (Phase 5A, Task
5A-5; ADR-0013).

- ``RunRetrievalBenchmark`` -- **state-changing, audited.** For each
  requested, already-labeled ``scenario_id``, calls the already-built,
  non-persisting ``RetrieveEvidenceForScenario`` (Task 5A-3) -- **never**
  ``CreateEvidenceBundleForScenario`` -- to obtain transient ranked results,
  joins them in-process against ``RetrievalGroundTruthRepository``-loaded
  labels for that scenario via the pure ``app.retrieval_evaluation.benchmark
  .compute_scenario_metrics``, and persists only flattened
  ``RetrievalEvaluationResult`` rows -- it creates no new
  ``retrieval_runs``/``evidence_bundles`` row of its own (plan section M's
  2026-08-06 data-flow clarification). ``RetrievalGroundTruthRepository`` is
  injected here and nowhere else in the retrieval/query-path services (plan
  sections K/L/M/X).
- ``GetRetrievalEvaluationResult`` -- **read-only lookup**, no audit event.

One atomic transaction owns every ``retrieval_evaluation_results`` row this
call produces (``RetrievalEvaluationRepository.add_many`` is a single batch
call); the audit-event append goes through the SEPARATE, pre-existing
``AuditRepository``, called strictly after that write succeeds -- the same
accepted, deliberate consequence every other Phase 5A state-changing
service already documents: a failed transaction can never produce a
misleading successful audit record, and zero audit events are appended on
any failure.
"""

import time
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.audit.service import record_event
from app.clock import Clock
from app.repositories.interfaces import AuditRepository
from app.repositories.retrieval_interfaces import (
    EvidenceChunkRepository,
    RetrievalEvaluationRepository,
    RetrievalGroundTruthRepository,
)
from app.retrieval_evaluation.benchmark import compute_scenario_metrics
from app.schemas.enums import AuditAction
from app.schemas.provenance import Provenance
from app.schemas.retrieval_evaluation import (
    RETRIEVAL_EVALUATION_DISCLOSURE_TEXT,
    RetrievalEvaluationResult,
)
from app.services.commands import RunRetrievalBenchmarkCommand
from app.services.retrieval import RetrieveEvidenceForScenario
from app.services.retrieval_errors import NoGroundTruthLabelsForScenarioError

_PROVENANCE_SOURCE_SYSTEM = "retrieval-evaluation-benchmark"


class _GeneratedId(BaseModel):
    """A single fresh id, produced via a ``default_factory=uuid4`` field --
    mirrors ``app.services.retrieval``'s/``app.services.explanation``'s
    identical ``_GeneratedId``/``_new_id`` indirection."""

    model_config = ConfigDict(frozen=True)

    value: UUID = Field(default_factory=uuid4)


def _new_id() -> UUID:
    return _GeneratedId().value


class RunRetrievalBenchmark:
    """Scores one or more already-labeled scenarios' retrieval results
    against their registered ``RetrievalGroundTruthLabel`` rows and persists
    the flattened per-metric results. See module docstring for the exact
    data-flow constraint this composes."""

    def __init__(
        self,
        retrieve_evidence: RetrieveEvidenceForScenario,
        retrieval_ground_truth: RetrievalGroundTruthRepository,
        retrieval_evaluation_results: RetrievalEvaluationRepository,
        evidence_chunks: EvidenceChunkRepository,
        audit: AuditRepository,
        clock: Clock,
    ) -> None:
        self._retrieve_evidence = retrieve_evidence
        self._retrieval_ground_truth = retrieval_ground_truth
        self._retrieval_evaluation_results = retrieval_evaluation_results
        self._evidence_chunks = evidence_chunks
        self._audit = audit
        self._clock = clock

    async def execute(
        self, command: RunRetrievalBenchmarkCommand
    ) -> list[RetrievalEvaluationResult]:
        if not command.scenario_ids:
            raise ValueError("RunRetrievalBenchmarkCommand.scenario_ids must be non-empty")

        run_id = _new_id()
        computed_at = self._clock.now()
        all_results: list[RetrievalEvaluationResult] = []

        for scenario_id in command.scenario_ids:
            labels = await self._retrieval_ground_truth.list_for_scenario(scenario_id)
            if not labels:
                raise NoGroundTruthLabelsForScenarioError(
                    f"scenario {scenario_id} has zero registered RetrievalGroundTruthLabel "
                    "rows -- cannot benchmark retrieval against ground truth that does not "
                    "exist."
                )

            started_at = time.perf_counter()
            # Calls the non-persisting query operation only -- never
            # CreateEvidenceBundleForScenario. See module docstring.
            retrieval_result = await self._retrieve_evidence.execute(
                command.dataset_snapshot_id, scenario_id, command.retrieval_configuration_id
            )
            latency_ms = (time.perf_counter() - started_at) * 1000.0

            source_categories_by_chunk: dict[UUID, str] = {}
            for item in retrieval_result.items:
                chunk = await self._evidence_chunks.get(item.evidence_chunk_id)
                source_categories_by_chunk[item.evidence_chunk_id] = chunk.source_category.value

            metrics_by_name = compute_scenario_metrics(
                items=retrieval_result.items,
                labels=labels,
                source_categories_by_chunk=source_categories_by_chunk,
                claims=[],
                citations=[],
                latency_ms=latency_ms,
            )

            for metric_name, metric_value in metrics_by_name.items():
                result_id = _new_id()
                provenance = Provenance(
                    source_system=_PROVENANCE_SOURCE_SYSTEM,
                    source_id=str(result_id),
                    retrieved_or_ingested_at=computed_at,
                    transformation_chain=["retrieval_evaluation_benchmark"],
                )
                all_results.append(
                    RetrievalEvaluationResult(
                        result_id=result_id,
                        run_id=run_id,
                        scenario_id=scenario_id,
                        metric_name=metric_name,
                        metric_value=metric_value.value,
                        undefined_reason=metric_value.undefined_reason,
                        provenance=provenance,
                        created_at=computed_at,
                        disclosure=RETRIEVAL_EVALUATION_DISCLOSURE_TEXT,
                    )
                )

        # One atomic batch write -- see module docstring on the atomicity
        # boundary.
        await self._retrieval_evaluation_results.add_many(all_results)

        audit_event = record_event(
            action=AuditAction.RETRIEVAL_BENCHMARK_RUN,
            subject_type="RetrievalBenchmarkRun",
            subject_id=run_id,
            actor=_PROVENANCE_SOURCE_SYSTEM,
            actor_type="retrieval_evaluation_benchmark_runner",
            occurred_at=computed_at,
            new_state="completed",
            reason=(
                f"Retrieval-evaluation benchmark run {run_id} scored "
                f"{len(command.scenario_ids)} scenario(s) against registered ground truth, "
                f"producing {len(all_results)} metric result row(s)."
            ),
            details={
                "dataset_snapshot_id": str(command.dataset_snapshot_id),
                "retrieval_configuration_id": str(command.retrieval_configuration_id),
                "run_id": str(run_id),
                "scenario_count": str(len(command.scenario_ids)),
                "result_count": str(len(all_results)),
            },
        )
        await self._audit.append(audit_event)

        return all_results


class GetRetrievalEvaluationResult:
    """Loads every ``RetrievalEvaluationResult`` row for one benchmark
    ``run_id``, in that repository's documented total order. Read-only --
    appends no audit event."""

    def __init__(self, retrieval_evaluation_results: RetrievalEvaluationRepository) -> None:
        self._retrieval_evaluation_results = retrieval_evaluation_results

    async def execute(self, run_id: UUID) -> list[RetrievalEvaluationResult]:
        return await self._retrieval_evaluation_results.list_for_run(run_id)
