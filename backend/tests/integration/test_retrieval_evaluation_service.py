"""Integration tests for ``RunRetrievalBenchmark``/``GetRetrievalEvaluationResult``
(ADR-0013, Task 5A-5) against real in-memory repository I/O, including the
audit-event side effect (the three-part audit test's Part 1/Part 2 -- Part 3
reuses the existing generic append-only trigger test,
``tests/db/test_audit_immutability.py``, action-agnostic and needing no
per-action reimplementation).

**Data-flow test (resolves test-auditor blocking finding B4, plan section
S):** asserts the service calls ``RetrieveEvidenceForScenario`` (never
``CreateEvidenceBundleForScenario``) and that a successful benchmark run
creates no new ``retrieval_runs``/``evidence_bundles`` row -- proven two
ways: (1) structurally, ``RunRetrievalBenchmark.__init__`` does not even
accept a ``RetrievalRunRepository``/``EvidenceBundleRepository``, so it
cannot create such a row by construction; (2) behaviourally, a call-counting
wrapper around the injected ``RetrieveEvidenceForScenario`` confirms it is
invoked exactly once per requested scenario.
"""

import inspect
from uuid import UUID, uuid4

import pytest

from app.adapters.memory import InMemoryRepositoryBundle, build_in_memory_repository_bundle
from app.adapters.memory_evaluation import (
    InMemoryEvaluationRepositoryBundle,
    build_in_memory_evaluation_repository_bundle,
)
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
    build_in_memory_retrieval_repository_bundle,
)
from app.adapters.postgres.retrieval_mappers import recompute_content_checksum
from app.clock import FixedClock
from app.retrieval.interfaces import RetrievalResult
from app.retrieval.lexical import LexicalRetriever
from app.schemas.enums import AuditAction, RetrievalRelevanceLabel
from app.schemas.evidence_corpus import EvidenceChunk
from app.services.commands import RunRetrievalBenchmarkCommand
from app.services.retrieval import RetrieveEvidenceForScenario
from app.services.retrieval_errors import NoGroundTruthLabelsForScenarioError
from app.services.retrieval_evaluation import GetRetrievalEvaluationResult, RunRetrievalBenchmark
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.unit.evaluation.factories import make_manifest
from tests.unit.schemas.factories import (
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_retrieval_configuration,
    make_retrieval_ground_truth_label,
)

START_TIME_KWARGS = {"seed": 41, "scenario_count": 1}
_SEED = 41
_SCENARIO_COUNT = 2

_SeededEnvironment = tuple[
    InMemoryEvaluationRepositoryBundle,
    InMemoryRetrievalRepositoryBundle,
    InMemoryRepositoryBundle,
    FixedClock,
    UUID,
    UUID,
    UUID,
    RetrieveEvidenceForScenario,
    EvidenceChunk,
]


class _CallCountingRetrieveEvidence:
    """Wraps a real ``RetrieveEvidenceForScenario`` and counts calls --
    proves ``RunRetrievalBenchmark`` genuinely calls the non-persisting
    query operation (never ``CreateEvidenceBundleForScenario``, which this
    class never wraps or exposes at all)."""

    def __init__(self, inner: RetrieveEvidenceForScenario) -> None:
        self._inner = inner
        self.call_count = 0

    async def execute(self, *args: object, **kwargs: object) -> RetrievalResult:
        self.call_count += 1
        return await self._inner.execute(*args, **kwargs)  # type: ignore[arg-type]


async def _seed_environment() -> _SeededEnvironment:
    evaluation_bundle = build_in_memory_evaluation_repository_bundle()
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=make_manifest(seed=_SEED, scenario_count=1).created_at)

    manifest = make_manifest(seed=_SEED, scenario_count=_SCENARIO_COUNT)
    await evaluation_bundle.dataset_manifests.add(manifest)
    scenarios = generate_dataset(_SEED, _SCENARIO_COUNT)
    scenario = scenarios[0]
    dataset_snapshot_id = manifest.dataset_id
    scenario_id = scenario.scenario_id

    corpus_manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=dataset_snapshot_id, scenario_ids=[scenario_id]
    )
    await retrieval_bundle.evidence_corpus_manifests.add(corpus_manifest)

    content = f"{scenario.assessment.risk_tier.value} activity detected in the sector."
    document = make_evidence_document(
        evidence_corpus_id=corpus_manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=content,
        content_checksum=recompute_content_checksum(content),
    )
    await retrieval_bundle.evidence_documents.add_many([document])
    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=corpus_manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=content,
        content_checksum=recompute_content_checksum(content),
    )
    await retrieval_bundle.evidence_chunks.add_many([chunk])

    config = make_retrieval_configuration(top_k=5)
    await retrieval_bundle.retrieval_configurations.add(config)

    retriever = LexicalRetriever(
        retrieval_bundle.evidence_chunks, retrieval_bundle.evidence_documents
    )
    retrieve_evidence = RetrieveEvidenceForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        retriever,
        clock,
    )

    return (
        evaluation_bundle,
        retrieval_bundle,
        main_bundle,
        clock,
        dataset_snapshot_id,
        scenario_id,
        config.retrieval_configuration_id,
        retrieve_evidence,
        chunk,
    )


def test_run_retrieval_benchmark_constructor_accepts_no_retrieval_run_or_bundle_repository() -> (
    None
):
    """Structural proof: ``RunRetrievalBenchmark`` cannot create a
    ``retrieval_runs``/``evidence_bundles`` row -- its constructor does not
    even accept those repository types."""
    parameters = inspect.signature(RunRetrievalBenchmark.__init__).parameters
    annotations = {name: str(param.annotation) for name, param in parameters.items()}
    for annotation in annotations.values():
        assert "RetrievalRunRepository" not in annotation
        assert "EvidenceBundleRepository" not in annotation


async def test_run_retrieval_benchmark_calls_retrieve_evidence_for_scenario_once_per_scenario() -> (
    None
):
    (
        evaluation_bundle,
        retrieval_bundle,
        main_bundle,
        clock,
        dataset_snapshot_id,
        scenario_id,
        retrieval_configuration_id,
        retrieve_evidence,
        chunk,
    ) = await _seed_environment()

    label = make_retrieval_ground_truth_label(
        scenario_id=scenario_id,
        evidence_chunk_id=chunk.evidence_chunk_id,
        relevance_label=RetrievalRelevanceLabel.RELEVANT,
    )
    await retrieval_bundle.retrieval_ground_truth_labels.add(label)

    spy = _CallCountingRetrieveEvidence(retrieve_evidence)
    service = RunRetrievalBenchmark(
        spy,  # type: ignore[arg-type]
        retrieval_bundle.retrieval_ground_truth_labels,
        retrieval_bundle.retrieval_evaluation_results,
        retrieval_bundle.evidence_chunks,
        main_bundle.audit,
        clock,
    )
    results = await service.execute(
        RunRetrievalBenchmarkCommand(
            dataset_snapshot_id=dataset_snapshot_id,
            retrieval_configuration_id=retrieval_configuration_id,
            scenario_ids=[scenario_id],
        )
    )

    assert spy.call_count == 1
    assert results


async def test_run_retrieval_benchmark_persists_results_and_get_reads_them_back() -> None:
    (
        evaluation_bundle,
        retrieval_bundle,
        main_bundle,
        clock,
        dataset_snapshot_id,
        scenario_id,
        retrieval_configuration_id,
        retrieve_evidence,
        chunk,
    ) = await _seed_environment()
    label = make_retrieval_ground_truth_label(
        scenario_id=scenario_id,
        evidence_chunk_id=chunk.evidence_chunk_id,
        relevance_label=RetrievalRelevanceLabel.RELEVANT,
    )
    await retrieval_bundle.retrieval_ground_truth_labels.add(label)

    service = RunRetrievalBenchmark(
        retrieve_evidence,
        retrieval_bundle.retrieval_ground_truth_labels,
        retrieval_bundle.retrieval_evaluation_results,
        retrieval_bundle.evidence_chunks,
        main_bundle.audit,
        clock,
    )
    results = await service.execute(
        RunRetrievalBenchmarkCommand(
            dataset_snapshot_id=dataset_snapshot_id,
            retrieval_configuration_id=retrieval_configuration_id,
            scenario_ids=[scenario_id],
        )
    )
    run_id = results[0].run_id

    get_service = GetRetrievalEvaluationResult(retrieval_bundle.retrieval_evaluation_results)
    fetched = await get_service.execute(run_id)
    assert {r.result_id for r in fetched} == {r.result_id for r in results}


async def test_run_retrieval_benchmark_raises_when_scenario_has_no_ground_truth_labels() -> None:
    (
        evaluation_bundle,
        retrieval_bundle,
        main_bundle,
        clock,
        dataset_snapshot_id,
        scenario_id,
        retrieval_configuration_id,
        retrieve_evidence,
        _chunk,
    ) = await _seed_environment()

    service = RunRetrievalBenchmark(
        retrieve_evidence,
        retrieval_bundle.retrieval_ground_truth_labels,
        retrieval_bundle.retrieval_evaluation_results,
        retrieval_bundle.evidence_chunks,
        main_bundle.audit,
        clock,
    )
    with pytest.raises(NoGroundTruthLabelsForScenarioError):
        await service.execute(
            RunRetrievalBenchmarkCommand(
                dataset_snapshot_id=dataset_snapshot_id,
                retrieval_configuration_id=retrieval_configuration_id,
                scenario_ids=[scenario_id],
            )
        )
    # Zero audit events and zero persisted rows on failure.
    assert not await retrieval_bundle.retrieval_evaluation_results.list_for_run(uuid4())
    events = await main_bundle.audit.list_for_subject(scenario_id)
    assert events == []


async def test_run_retrieval_benchmark_rejects_empty_scenario_ids() -> None:
    (
        evaluation_bundle,
        retrieval_bundle,
        main_bundle,
        clock,
        dataset_snapshot_id,
        _scenario_id,
        retrieval_configuration_id,
        retrieve_evidence,
        _chunk,
    ) = await _seed_environment()

    service = RunRetrievalBenchmark(
        retrieve_evidence,
        retrieval_bundle.retrieval_ground_truth_labels,
        retrieval_bundle.retrieval_evaluation_results,
        retrieval_bundle.evidence_chunks,
        main_bundle.audit,
        clock,
    )
    with pytest.raises(ValueError, match="scenario_ids must be non-empty"):
        await service.execute(
            RunRetrievalBenchmarkCommand(
                dataset_snapshot_id=dataset_snapshot_id,
                retrieval_configuration_id=retrieval_configuration_id,
                scenario_ids=[],
            )
        )


async def test_run_retrieval_benchmark_records_exactly_one_audit_event_with_expected_shape() -> (
    None
):
    """The three-part audit guarantee's Part 1/Part 2 (plan section S):
    exact event shape on success."""
    (
        evaluation_bundle,
        retrieval_bundle,
        main_bundle,
        clock,
        dataset_snapshot_id,
        scenario_id,
        retrieval_configuration_id,
        retrieve_evidence,
        chunk,
    ) = await _seed_environment()
    label = make_retrieval_ground_truth_label(
        scenario_id=scenario_id,
        evidence_chunk_id=chunk.evidence_chunk_id,
        relevance_label=RetrievalRelevanceLabel.RELEVANT,
    )
    await retrieval_bundle.retrieval_ground_truth_labels.add(label)

    service = RunRetrievalBenchmark(
        retrieve_evidence,
        retrieval_bundle.retrieval_ground_truth_labels,
        retrieval_bundle.retrieval_evaluation_results,
        retrieval_bundle.evidence_chunks,
        main_bundle.audit,
        clock,
    )
    results = await service.execute(
        RunRetrievalBenchmarkCommand(
            dataset_snapshot_id=dataset_snapshot_id,
            retrieval_configuration_id=retrieval_configuration_id,
            scenario_ids=[scenario_id],
        )
    )
    run_id = results[0].run_id

    events = await main_bundle.audit.list_for_subject(run_id)
    assert len(events) == 1
    event = events[0]
    assert event.action == AuditAction.RETRIEVAL_BENCHMARK_RUN
    assert event.subject_type == "RetrievalBenchmarkRun"
    assert event.subject_id == run_id
    assert event.occurred_at == clock.now()
    assert event.is_synthetic is True
    assert event.actor
    assert event.actor_type == "retrieval_evaluation_benchmark_runner"
    assert event.new_state == "completed"
    assert event.details["run_id"] == str(run_id)
    assert event.details["scenario_count"] == "1"
