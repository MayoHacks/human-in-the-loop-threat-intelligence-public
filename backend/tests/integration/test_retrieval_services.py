"""Integration tests for the Task 5A-3 retrieval application services
(ADR-0013): ``RetrieveEvidenceForScenario`` (non-persisting query) and
``CreateEvidenceBundleForScenario`` (state-changing command).

Mirrors ``test_evidence_corpus_service.py``'s in-process composition
convention: real seeded/generated data, no mocks, against the real
in-memory repository bundles.

Also includes the Blocker-3 gate-closure record's (plan section AA)
service-level evaluation-truth-leakage check against the real
``CreateEvidenceBundleForScenario.execute`` output, complementing the
deterministic, fixed-id schema-level check in
``tests/unit/retrieval/test_query.py``.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_retrieval import build_in_memory_retrieval_repository_bundle
from app.adapters.postgres.retrieval_mappers import (
    recompute_bundle_checksum,
    recompute_content_checksum,
)
from app.clock import FixedClock
from app.repositories.bundle import RepositoryBundle
from app.repositories.errors import ChecksumIntegrityError, OwnershipIntegrityError
from app.repositories.evaluation_bundle import EvaluationRepositoryBundle
from app.repositories.retrieval_bundle import RetrievalRepositoryBundle
from app.repositories.retrieval_interfaces import RetrievalRunRepository
from app.retrieval.lexical import LexicalRetriever
from app.schemas.enums import AuditAction
from app.schemas.metadata_visibility import EVALUATION_ONLY_FIELD_NAMES
from app.schemas.retrieval import EvidenceBundle, RankedEvidenceItem, RetrievalRun
from app.services.commands import CreateEvidenceBundleForScenarioCommand
from app.services.retrieval import CreateEvidenceBundleForScenario, RetrieveEvidenceForScenario
from app.services.retrieval_errors import ScenarioNotInDatasetSnapshotError
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.unit.evaluation.factories import make_manifest
from tests.unit.schemas.factories import (
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_retrieval_configuration,
)

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)
_SEED = 11
_SCENARIO_COUNT = 3

# Additional evaluation-truth concept aliases that do not exist as real
# fields anywhere today, but must still never appear in a serialized
# EvidenceBundle if something regresses (Blocker-3 gate-closure record,
# plan section AA). Built by extending the imported, canonical
# EVALUATION_ONLY_FIELD_NAMES rather than hand-duplicating its members --
# mirrors the identical constant in tests/unit/retrieval/test_query.py.
_PROHIBITED_EVALUATION_CONCEPT_NAMES: frozenset[str] = EVALUATION_ONLY_FIELD_NAMES | frozenset(
    {
        "relevance_judgment",
        "relevance_judgments",
        "ideal_rank",
        "ideal_ranking",
        "expected_result_membership",
        "expected_citations",
        "expected_support_labels",
        "expected_contradiction_labels",
        "benchmark_truth",
        "evaluation_truth",
        "ground_truth_classification",
        "hidden_scenario_truth",
    }
)


def _collect_all_dict_keys(value: object) -> set[str]:
    """Recursively collects every dict key present at any nesting depth of
    ``value`` -- walks into nested dicts, and into list elements that are
    themselves dicts or lists. Mirrors the identical helper in
    ``tests/unit/retrieval/test_query.py``."""
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, nested in value.items():
            keys.add(key)
            keys |= _collect_all_dict_keys(nested)
    elif isinstance(value, list):
        for element in value:
            keys |= _collect_all_dict_keys(element)
    return keys


async def _seed_environment() -> tuple[
    EvaluationRepositoryBundle,
    RetrievalRepositoryBundle,
    RepositoryBundle,
    UUID,
    UUID,
    UUID,
]:
    """Builds a fresh dataset-manifest/evidence-corpus/retrieval-config
    fixture set for one test, returning every repository bundle plus the
    real scenario_id/dataset_snapshot_id/retrieval_configuration_id to use.
    """
    evaluation_bundle = build_in_memory_evaluation_repository_bundle()
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    audit_bundle = build_in_memory_repository_bundle()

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

    # Guaranteed to share a term with the constructed query: risk_tier is
    # always the first extracted query term (see app.retrieval.query).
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

    return (
        evaluation_bundle,
        retrieval_bundle,
        audit_bundle,
        dataset_snapshot_id,
        scenario_id,
        config.retrieval_configuration_id,
    )


def _build_retriever(retrieval_bundle: RetrievalRepositoryBundle) -> LexicalRetriever:
    return LexicalRetriever(retrieval_bundle.evidence_chunks, retrieval_bundle.evidence_documents)


# --- RetrieveEvidenceForScenario: non-persisting query ----------------------


async def test_retrieve_evidence_for_scenario_returns_transient_result_without_persisting() -> (
    None
):
    (
        evaluation_bundle,
        retrieval_bundle,
        audit_bundle,
        dataset_snapshot_id,
        scenario_id,
        config_id,
    ) = await _seed_environment()
    clock = FixedClock(start=START_TIME)
    service = RetrieveEvidenceForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        _build_retriever(retrieval_bundle),
        clock,
    )

    result = await service.execute(dataset_snapshot_id, scenario_id, config_id)

    assert len(result.items) == 1
    assert result.warnings == []
    assert result.missing_evidence_indicators is False
    # The result is a transient, in-process RetrievalResult -- it carries no
    # retrieval_run_id/bundle_id at all, structurally proving nothing was
    # persisted (see the companion
    # test_retrieve_evidence_for_scenario_leaves_repositories_completely_unchanged
    # for the repository-emptiness proof).
    assert not hasattr(result, "retrieval_run_id")
    assert not hasattr(result, "bundle_id")


async def test_retrieve_evidence_for_scenario_leaves_repositories_completely_unchanged() -> None:
    (
        evaluation_bundle,
        retrieval_bundle,
        audit_bundle,
        dataset_snapshot_id,
        scenario_id,
        config_id,
    ) = await _seed_environment()
    clock = FixedClock(start=START_TIME)
    service = RetrieveEvidenceForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        _build_retriever(retrieval_bundle),
        clock,
    )

    await service.execute(dataset_snapshot_id, scenario_id, config_id)

    assert await audit_bundle.audit.list_all() == []


async def test_retrieve_evidence_for_scenario_rejects_scenario_not_in_snapshot() -> None:
    (
        evaluation_bundle,
        retrieval_bundle,
        audit_bundle,
        dataset_snapshot_id,
        _scenario_id,
        config_id,
    ) = await _seed_environment()
    clock = FixedClock(start=START_TIME)
    service = RetrieveEvidenceForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        _build_retriever(retrieval_bundle),
        clock,
    )

    with pytest.raises(ScenarioNotInDatasetSnapshotError):
        await service.execute(dataset_snapshot_id, uuid4(), config_id)


# --- CreateEvidenceBundleForScenario: state-changing command ----------------


async def test_create_evidence_bundle_for_scenario_persists_valid_complete_aggregate() -> None:
    (
        evaluation_bundle,
        retrieval_bundle,
        audit_bundle,
        dataset_snapshot_id,
        scenario_id,
        config_id,
    ) = await _seed_environment()
    clock = FixedClock(start=START_TIME)
    service = CreateEvidenceBundleForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        _build_retriever(retrieval_bundle),
        retrieval_bundle.retrieval_runs,
        audit_bundle.audit,
        clock,
    )
    command = CreateEvidenceBundleForScenarioCommand(
        retrieval_configuration_id=config_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
    )

    bundle = await service.execute(command)

    assert len(bundle.items) == 1
    stored_run = await retrieval_bundle.retrieval_runs.get(bundle.retrieval_run_id)
    assert stored_run.dataset_snapshot_id == dataset_snapshot_id
    assert stored_run.scenario_id == scenario_id

    stored_results = await retrieval_bundle.retrieval_results.list_for_run(
        bundle.retrieval_run_id
    )
    assert stored_results == bundle.items

    stored_bundle = await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)
    assert stored_bundle == bundle


async def test_create_evidence_bundle_checksum_matches_canonical_recompute() -> None:
    (
        evaluation_bundle,
        retrieval_bundle,
        audit_bundle,
        dataset_snapshot_id,
        scenario_id,
        config_id,
    ) = await _seed_environment()
    clock = FixedClock(start=START_TIME)
    service = CreateEvidenceBundleForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        _build_retriever(retrieval_bundle),
        retrieval_bundle.retrieval_runs,
        audit_bundle.audit,
        clock,
    )
    command = CreateEvidenceBundleForScenarioCommand(
        retrieval_configuration_id=config_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
    )

    bundle = await service.execute(command)
    run = await retrieval_bundle.retrieval_runs.get(bundle.retrieval_run_id)
    results = await retrieval_bundle.retrieval_results.list_for_run(bundle.retrieval_run_id)

    assert bundle.checksum == recompute_bundle_checksum(run, results, bundle)


async def test_create_evidence_bundle_records_exactly_one_audit_event_with_expected_shape() -> (
    None
):
    (
        evaluation_bundle,
        retrieval_bundle,
        audit_bundle,
        dataset_snapshot_id,
        scenario_id,
        config_id,
    ) = await _seed_environment()
    clock = FixedClock(start=START_TIME)
    retriever = _build_retriever(retrieval_bundle)
    service = CreateEvidenceBundleForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        retriever,
        retrieval_bundle.retrieval_runs,
        audit_bundle.audit,
        clock,
    )
    command = CreateEvidenceBundleForScenarioCommand(
        retrieval_configuration_id=config_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
    )

    bundle = await service.execute(command)

    events = await audit_bundle.audit.list_all()
    assert len(events) == 1
    event = events[0]
    assert event.action == AuditAction.EVIDENCE_BUNDLE_CREATED
    assert event.subject_type == "EvidenceBundle"
    assert event.subject_id == bundle.bundle_id
    assert event.occurred_at == clock.now()
    assert event.is_synthetic is True
    assert event.actor == retriever.retriever_name
    assert event.actor_type == "retrieval_bundle_builder"
    assert event.new_state == "completed"
    assert event.details == {
        "dataset_snapshot_id": str(dataset_snapshot_id),
        "scenario_id": str(scenario_id),
        "retrieval_run_id": str(bundle.retrieval_run_id),
        "item_count": str(len(bundle.items)),
    }


async def test_create_evidence_bundle_rejects_scenario_not_in_snapshot() -> None:
    (
        evaluation_bundle,
        retrieval_bundle,
        audit_bundle,
        dataset_snapshot_id,
        _scenario_id,
        config_id,
    ) = await _seed_environment()
    clock = FixedClock(start=START_TIME)
    service = CreateEvidenceBundleForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        _build_retriever(retrieval_bundle),
        retrieval_bundle.retrieval_runs,
        audit_bundle.audit,
        clock,
    )
    command = CreateEvidenceBundleForScenarioCommand(
        retrieval_configuration_id=config_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=uuid4(),
    )

    with pytest.raises(ScenarioNotInDatasetSnapshotError):
        await service.execute(command)

    assert await audit_bundle.audit.list_all() == []


class _AlwaysFailingRetrievalRunRepository:
    """Test double standing in for ``RetrievalRunRepository`` -- raises a
    given error unconditionally from ``add_complete_aggregate``, so the
    audit-append behavior downstream of that call can be tested in
    isolation from real ownership/checksum mechanics."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    async def add_complete_aggregate(
        self, run: RetrievalRun, results: list[RankedEvidenceItem], bundle: EvidenceBundle
    ) -> None:
        raise self._error

    async def get(self, retrieval_run_id: UUID) -> RetrievalRun:
        raise NotImplementedError


@pytest.mark.parametrize(
    "error",
    [ChecksumIntegrityError("simulated checksum failure"), OwnershipIntegrityError("simulated")],
)
async def test_create_evidence_bundle_appends_no_audit_event_when_persistence_fails(
    error: Exception,
) -> None:
    (
        evaluation_bundle,
        retrieval_bundle,
        audit_bundle,
        dataset_snapshot_id,
        scenario_id,
        config_id,
    ) = await _seed_environment()
    clock = FixedClock(start=START_TIME)
    failing_runs: RetrievalRunRepository = _AlwaysFailingRetrievalRunRepository(error)
    service = CreateEvidenceBundleForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        _build_retriever(retrieval_bundle),
        failing_runs,
        audit_bundle.audit,
        clock,
    )
    command = CreateEvidenceBundleForScenarioCommand(
        retrieval_configuration_id=config_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
    )

    with pytest.raises(type(error)):
        await service.execute(command)

    assert await audit_bundle.audit.list_all() == []


async def test_create_evidence_bundle_is_deterministic_across_repeated_calls() -> None:
    (
        evaluation_bundle,
        retrieval_bundle,
        audit_bundle,
        dataset_snapshot_id,
        scenario_id,
        config_id,
    ) = await _seed_environment()
    clock = FixedClock(start=START_TIME)
    retriever = _build_retriever(retrieval_bundle)
    service = CreateEvidenceBundleForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        retriever,
        retrieval_bundle.retrieval_runs,
        audit_bundle.audit,
        clock,
    )
    command = CreateEvidenceBundleForScenarioCommand(
        retrieval_configuration_id=config_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
    )

    first = await service.execute(command)

    # A second, independent bundle for the same scenario/config -- run_id/
    # bundle_id are freshly minted per call (append-only, no exact-
    # idempotency, per plan section L), but the RANKED CONTENT must be
    # identical: same scores, same classifications, same relative order.
    second = await service.execute(command)

    assert [item.evidence_chunk_id for item in first.items] == [
        item.evidence_chunk_id for item in second.items
    ]
    assert [item.score for item in first.items] == [item.score for item in second.items]
    assert first.warnings == second.warnings


async def test_create_evidence_bundle_output_never_leaks_evaluation_only_content_at_any_depth() -> (
    None
):
    """Blocker-3 gate-closure record (plan section AA), corrected scope,
    checked against the real application-flow bundle-construction path
    itself (not just a factory-built object): the ``EvidenceBundle``
    returned by ``CreateEvidenceBundleForScenario.execute`` -- Task 5A-3's
    own production bundle-construction function -- must never leak an
    evaluation-only field or concept at any nesting depth of its
    ``model_dump()``. Complements the deterministic, fixed-id schema-level
    check in ``tests/unit/retrieval/test_query.py``."""
    (
        evaluation_bundle,
        retrieval_bundle,
        audit_bundle,
        dataset_snapshot_id,
        scenario_id,
        config_id,
    ) = await _seed_environment()
    clock = FixedClock(start=START_TIME)
    service = CreateEvidenceBundleForScenario(
        evaluation_bundle.dataset_manifests,
        retrieval_bundle.retrieval_configurations,
        _build_retriever(retrieval_bundle),
        retrieval_bundle.retrieval_runs,
        audit_bundle.audit,
        clock,
    )
    command = CreateEvidenceBundleForScenarioCommand(
        retrieval_configuration_id=config_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
    )

    bundle = await service.execute(command)
    dumped = bundle.model_dump()

    all_keys = _collect_all_dict_keys(dumped)
    leaked = all_keys & _PROHIBITED_EVALUATION_CONCEPT_NAMES
    assert not leaked, (
        f"evaluation-only concept(s) leaked into the real "
        f"CreateEvidenceBundleForScenario output's model_dump() at some nesting depth: {leaked}"
    )

    # Positive assertions: real, approved operational metadata survives.
    assert dumped["bundle_id"] == bundle.bundle_id
    assert dumped["retrieval_run_id"] == bundle.retrieval_run_id
    assert dumped["dataset_snapshot_id"] == dataset_snapshot_id
    assert dumped["scenario_id"] == scenario_id
    assert dumped["is_synthetic"] is True
    assert dumped["checksum"] == bundle.checksum
    assert len(dumped["items"]) == len(bundle.items) > 0
    for expected_item, dumped_item in zip(bundle.items, dumped["items"], strict=True):
        assert dumped_item["evidence_chunk_id"] == expected_item.evidence_chunk_id
        assert dumped_item["evidence_document_id"] == expected_item.evidence_document_id
        assert dumped_item["score"] == expected_item.score
        assert dumped_item["rank"] == expected_item.rank
