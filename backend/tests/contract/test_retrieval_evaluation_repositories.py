"""Repository-contract tests for the two Task 5A-5 retrieval-evaluation
repositories (ADR-0013): ``retrieval_evaluation_results``
(``add_many``/``list_for_run``) and ``retrieval_ground_truth_labels``
(``add``/``list_for_scenario``).

Written against the ``retrieval_bundle`` fixture (never a concrete adapter
class directly), mirroring ``test_retrieval_run_repositories.py``'s shape:
add/get round-trips, ``DuplicateIdentifierError`` on the documented error
path, the documented total order each ``list_*`` method must produce, and
returned-object isolation from the underlying store. Also covers Decision 5's
own named test bullets (plan section L/S): no-checksum-by-design (structural
-- no ``checksum`` field/column exists on either domain type), update/
delete-path-absence for both tables, and a regenerate-inserts-a-new-row test
for both tables.
"""

from uuid import uuid4

import pytest

from app.adapters.postgres.retrieval_mappers import recompute_content_checksum
from app.repositories.errors import DuplicateIdentifierError
from app.repositories.retrieval_bundle import RetrievalRepositoryBundle
from app.schemas.enums import RetrievalRelevanceLabel
from app.schemas.evidence_corpus import EvidenceChunk
from app.schemas.retrieval_evaluation import RetrievalEvaluationResult, RetrievalGroundTruthLabel
from tests.unit.schemas.factories import (
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_retrieval_evaluation_result,
    make_retrieval_ground_truth_label,
)

_DOCUMENT_CONTENT = "Fixture evidence-document content for retrieval-evaluation contract tests."
_CHUNK_CONTENT = "Fixture chunk content for retrieval-evaluation contract tests."


async def _seed_chunk(retrieval_bundle: RetrievalRepositoryBundle) -> EvidenceChunk:
    manifest = make_evidence_corpus_manifest()
    await retrieval_bundle.evidence_corpus_manifests.add(manifest)
    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        content=_DOCUMENT_CONTENT,
        content_checksum=recompute_content_checksum(_DOCUMENT_CONTENT),
    )
    await retrieval_bundle.evidence_documents.add_many([document])
    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        content=_CHUNK_CONTENT,
        content_checksum=recompute_content_checksum(_CHUNK_CONTENT),
    )
    await retrieval_bundle.evidence_chunks.add_many([chunk])
    return chunk


# --- Decision 5: no checksum field/column exists (structural) -----------------


def test_retrieval_evaluation_result_carries_no_checksum_field() -> None:
    assert "checksum" not in RetrievalEvaluationResult.model_fields


def test_retrieval_ground_truth_label_carries_no_checksum_field() -> None:
    assert "checksum" not in RetrievalGroundTruthLabel.model_fields


# --- retrieval_evaluation_results: add_many / list_for_run --------------------


async def test_retrieval_evaluation_results_add_many_then_list_for_run_round_trips(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    run_id = uuid4()
    scenario_id = uuid4()
    results = [
        make_retrieval_evaluation_result(run_id=run_id, scenario_id=scenario_id, metric_name="mrr"),
        make_retrieval_evaluation_result(
            run_id=run_id, scenario_id=scenario_id, metric_name="recall_at_5"
        ),
    ]

    await retrieval_bundle.retrieval_evaluation_results.add_many(results)
    fetched = await retrieval_bundle.retrieval_evaluation_results.list_for_run(run_id)

    assert {r.result_id for r in fetched} == {r.result_id for r in results}


async def test_retrieval_evaluation_results_list_for_run_orders_by_scenario_then_metric_name(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """Deterministic-ordering test (plan section N/S): fixture rows seeded
    in scrambled order, response asserted to return them in
    ``(scenario_id, metric_name)`` order regardless."""
    run_id = uuid4()
    scenario_a = uuid4()
    scenario_b = uuid4()
    # Seed in deliberately scrambled order relative to the expected sort key.
    results = [
        make_retrieval_evaluation_result(
            run_id=run_id, scenario_id=max(scenario_a, scenario_b), metric_name="z_metric"
        ),
        make_retrieval_evaluation_result(
            run_id=run_id, scenario_id=min(scenario_a, scenario_b), metric_name="b_metric"
        ),
        make_retrieval_evaluation_result(
            run_id=run_id, scenario_id=min(scenario_a, scenario_b), metric_name="a_metric"
        ),
    ]
    await retrieval_bundle.retrieval_evaluation_results.add_many(results)

    fetched = await retrieval_bundle.retrieval_evaluation_results.list_for_run(run_id)

    expected_order = sorted(results, key=lambda r: (str(r.scenario_id), r.metric_name))
    assert [r.result_id for r in fetched] == [r.result_id for r in expected_order]


async def test_retrieval_evaluation_results_list_for_run_unknown_run_returns_empty_list(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    assert await retrieval_bundle.retrieval_evaluation_results.list_for_run(uuid4()) == []


async def test_retrieval_evaluation_results_add_many_empty_batch_is_a_noop(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    await retrieval_bundle.retrieval_evaluation_results.add_many([])


async def test_retrieval_evaluation_results_add_many_duplicate_result_id_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    result = make_retrieval_evaluation_result()
    await retrieval_bundle.retrieval_evaluation_results.add_many([result])

    duplicate = make_retrieval_evaluation_result(
        result_id=result.result_id, run_id=uuid4(), scenario_id=uuid4(), metric_name="mrr"
    )
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.retrieval_evaluation_results.add_many([duplicate])


async def test_retrieval_evaluation_results_regenerate_inserts_a_new_row_never_overwrites(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """Decision 5, point 2: re-running a benchmark always inserts a new
    versioned batch of rows, never overwrites."""
    scenario_id = uuid4()
    first_run_id = uuid4()
    second_run_id = uuid4()
    first = make_retrieval_evaluation_result(
        run_id=first_run_id, scenario_id=scenario_id, metric_name="mrr", metric_value=0.5
    )
    second = make_retrieval_evaluation_result(
        run_id=second_run_id, scenario_id=scenario_id, metric_name="mrr", metric_value=0.75
    )
    await retrieval_bundle.retrieval_evaluation_results.add_many([first])
    await retrieval_bundle.retrieval_evaluation_results.add_many([second])

    first_fetched = await retrieval_bundle.retrieval_evaluation_results.list_for_run(first_run_id)
    second_fetched = await retrieval_bundle.retrieval_evaluation_results.list_for_run(
        second_run_id
    )
    assert [r.result_id for r in first_fetched] == [first.result_id]
    assert [r.result_id for r in second_fetched] == [second.result_id]
    assert first_fetched[0].metric_value == 0.5
    assert second_fetched[0].metric_value == 0.75


def test_retrieval_evaluation_repository_protocol_exposes_no_update_or_delete_method() -> None:
    """Decision 5, point 2: no ``UPDATE``/``DELETE`` path exists anywhere in
    the repository layer -- a structural, total-absence-of-method check."""
    from app.repositories.retrieval_interfaces import RetrievalEvaluationRepository

    protocol_methods = {
        name for name in dir(RetrievalEvaluationRepository) if not name.startswith("_")
    }
    assert protocol_methods == {"add_many", "list_for_run"}


# --- retrieval_ground_truth_labels: add / list_for_scenario -------------------


async def test_retrieval_ground_truth_labels_add_then_list_for_scenario_round_trips(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    chunk = await _seed_chunk(retrieval_bundle)
    label = make_retrieval_ground_truth_label(
        scenario_id=chunk.scenario_id, evidence_chunk_id=chunk.evidence_chunk_id
    )

    await retrieval_bundle.retrieval_ground_truth_labels.add(label)
    fetched = await retrieval_bundle.retrieval_ground_truth_labels.list_for_scenario(
        chunk.scenario_id
    )

    assert len(fetched) == 1
    assert fetched[0].label_id == label.label_id
    assert fetched[0].relevance_label == RetrievalRelevanceLabel.RELEVANT


async def test_retrieval_ground_truth_labels_list_for_scenario_orders_by_chunk_then_label(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    scenario_id = uuid4()
    chunk_a = await _seed_chunk(retrieval_bundle)
    chunk_b = await _seed_chunk(retrieval_bundle)
    higher_chunk_id = max(chunk_a.evidence_chunk_id, chunk_b.evidence_chunk_id)
    lower_chunk_id = min(chunk_a.evidence_chunk_id, chunk_b.evidence_chunk_id)
    labels = [
        make_retrieval_ground_truth_label(
            scenario_id=scenario_id, evidence_chunk_id=higher_chunk_id
        ),
        make_retrieval_ground_truth_label(
            scenario_id=scenario_id, evidence_chunk_id=lower_chunk_id
        ),
    ]
    for label in labels:
        await retrieval_bundle.retrieval_ground_truth_labels.add(label)

    fetched = await retrieval_bundle.retrieval_ground_truth_labels.list_for_scenario(scenario_id)
    expected_order = sorted(
        labels, key=lambda label: (str(label.evidence_chunk_id), str(label.label_id))
    )
    assert [label.label_id for label in fetched] == [label.label_id for label in expected_order]


async def test_retrieval_ground_truth_labels_list_for_scenario_unknown_returns_empty_list(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    assert await retrieval_bundle.retrieval_ground_truth_labels.list_for_scenario(uuid4()) == []


async def test_retrieval_ground_truth_labels_add_duplicate_label_id_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    chunk = await _seed_chunk(retrieval_bundle)
    label = make_retrieval_ground_truth_label(evidence_chunk_id=chunk.evidence_chunk_id)
    await retrieval_bundle.retrieval_ground_truth_labels.add(label)

    duplicate = make_retrieval_ground_truth_label(
        label_id=label.label_id, evidence_chunk_id=chunk.evidence_chunk_id
    )
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.retrieval_ground_truth_labels.add(duplicate)


async def test_retrieval_ground_truth_labels_regenerate_inserts_a_new_row_never_overwrites(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """Decision 5, point 2: re-registering a ground-truth label always
    inserts a new row, never overwrites."""
    chunk = await _seed_chunk(retrieval_bundle)
    first = make_retrieval_ground_truth_label(
        scenario_id=chunk.scenario_id,
        evidence_chunk_id=chunk.evidence_chunk_id,
        relevance_label=RetrievalRelevanceLabel.RELEVANT,
    )
    second = make_retrieval_ground_truth_label(
        scenario_id=chunk.scenario_id,
        evidence_chunk_id=chunk.evidence_chunk_id,
        relevance_label=RetrievalRelevanceLabel.CONTRADICTING,
    )
    await retrieval_bundle.retrieval_ground_truth_labels.add(first)
    await retrieval_bundle.retrieval_ground_truth_labels.add(second)

    fetched = await retrieval_bundle.retrieval_ground_truth_labels.list_for_scenario(
        chunk.scenario_id
    )
    assert {label.label_id for label in fetched} == {first.label_id, second.label_id}


def test_retrieval_ground_truth_repository_protocol_exposes_no_update_or_delete_method() -> None:
    """Decision 5, point 2: no ``UPDATE``/``DELETE`` path exists anywhere in
    the repository layer -- a structural, total-absence-of-method check."""
    from app.repositories.retrieval_interfaces import RetrievalGroundTruthRepository

    protocol_methods = {
        name for name in dir(RetrievalGroundTruthRepository) if not name.startswith("_")
    }
    assert protocol_methods == {"add", "list_for_scenario"}


# --- returned-object isolation -------------------------------------------------


async def test_retrieval_evaluation_results_list_for_run_returns_isolated_copies(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    run_id = uuid4()
    result = make_retrieval_evaluation_result(run_id=run_id)
    await retrieval_bundle.retrieval_evaluation_results.add_many([result])

    first = await retrieval_bundle.retrieval_evaluation_results.list_for_run(run_id)
    second = await retrieval_bundle.retrieval_evaluation_results.list_for_run(run_id)
    assert first == second
    assert first is not second
