"""Repository-contract tests for the four Task 5A-2B retrieval-run and
evidence-bundle repositories (ADR-0013): ``retrieval_configurations``,
``retrieval_runs`` (``add_complete_aggregate``/``get``), ``retrieval_results``
(``list_for_run``), and ``evidence_bundles`` (``get``/``get_for_run``).

Written against the ``retrieval_bundle`` fixture (never a concrete adapter
class directly), mirroring ``test_evidence_corpus_repositories.py``'s shape:
add/get round-trips, ``RecordNotFoundError``/``DuplicateIdentifierError``/
``ChecksumIntegrityError``/``OwnershipIntegrityError`` on the documented error
paths, the documented total order ``list_for_run`` must produce, and
returned-object isolation from the underlying store.

Every ``RankedEvidenceItem`` referenced by a valid aggregate below points at
a REAL, separately-persisted ``EvidenceChunk``/``EvidenceDocument`` (via the
Task 5A-2A corpus repositories on this same widened bundle) -- ownership
agreement can only be tested against real, registered corpus data (see this
task's brief). ``_seed_corpus`` seeds a real manifest -> document -> chunk(s)
chain with genuinely valid, recomputed content checksums (the factories' own
``content_checksum="deadbeef"`` default does not match their default content
string -- same Task 5A-1/5A-2A gotcha ``test_evidence_corpus_repositories
.py`` already documents). ``_valid_aggregate``/``_build_aggregate`` build a
config+run+results+bundle with explicit matching id overrides across all
four levels (the factories' own independent-``uuid4``-per-field gotcha) and a
genuinely valid, recomputed bundle checksum via ``recompute_bundle_checksum``
-- a deliberately wrong checksum, or deliberately mismatched ownership field,
is only ever constructed explicitly for the checksum-mismatch/ownership
-violation tests below.

**Postgres session-abort caveat** (mirrors ``test_evidence_corpus_repositories
.py``'s own documented NOTE): a genuine Postgres unique-violation
(``DuplicateIdentifierError`` from ``add``/``add_complete_aggregate``'s run or
bundle INSERT) leaves that pooled contract session's transaction aborted --
this suite never re-queries the same session after one of *those* raises.
``OwnershipIntegrityError``/``ChecksumIntegrityError`` from
``add_complete_aggregate``, by contrast, are raised by pure-Python checks
*before* any row is ever written (see
``app.repositories.retrieval_interfaces.RetrievalRunRepository
.add_complete_aggregate``'s documented three-step order) -- no SQL statement
ever fails for those paths, so the session stays perfectly usable, and this
suite DOES re-query afterward for those cases, per this task's brief, to
confirm no partial write occurred.
"""

import ast
import inspect
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, insert, update

from app.adapters.memory_retrieval import InMemoryEvidenceBundleRepository
from app.adapters.postgres import retrieval_repositories
from app.adapters.postgres.retrieval_mappers import (
    recompute_bundle_checksum,
    recompute_content_checksum,
)
from app.adapters.postgres.retrieval_repositories import PostgresEvidenceBundleRepository
from app.db.retrieval_run_models import retrieval_results
from app.repositories.errors import (
    ChecksumIntegrityError,
    DuplicateIdentifierError,
    OwnershipIntegrityError,
    RecordNotFoundError,
)
from app.repositories.retrieval_bundle import RetrievalRepositoryBundle
from app.schemas.enums import EvidentiaryStance, FictionalSourceCategory, RetrievalWarning
from app.schemas.evidence_corpus import EvidenceChunk, EvidenceCorpusManifest, EvidenceDocument
from app.schemas.retrieval import (
    EvidenceBundle,
    RankedEvidenceItem,
    RetrievalConfiguration,
    RetrievalRun,
)
from tests.unit.schemas.factories import (
    make_evidence_bundle,
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_provenance,
    make_ranked_evidence_item,
    make_retrieval_configuration,
    make_retrieval_run,
)

_DOCUMENT_CONTENT = "Fixture evidence-document content for retrieval-run contract tests."
_CHUNK_CONTENT = "Fixture chunk content for retrieval-run contract tests"


# --- shared aggregate-construction helpers ----------------------------------


async def _seed_corpus(
    retrieval_bundle: RetrievalRepositoryBundle,
    *,
    dataset_snapshot_id: UUID,
    scenario_id: UUID,
    chunk_count: int = 1,
) -> tuple[EvidenceCorpusManifest, EvidenceDocument, list[EvidenceChunk]]:
    """Seeds one real manifest -> document -> chunk(s) chain, registered
    under ``dataset_snapshot_id``/``scenario_id``, each with a genuinely
    valid, recomputed ``content_checksum``."""
    manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=dataset_snapshot_id, scenario_ids=[scenario_id]
    )
    await retrieval_bundle.evidence_corpus_manifests.add(manifest)

    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=_DOCUMENT_CONTENT,
        content_checksum=recompute_content_checksum(_DOCUMENT_CONTENT),
    )
    await retrieval_bundle.evidence_documents.add_many([document])

    chunks = []
    for index in range(chunk_count):
        content = f"{_CHUNK_CONTENT} (chunk {index})."
        chunk = make_evidence_chunk(
            evidence_document_id=document.evidence_document_id,
            evidence_corpus_id=manifest.manifest_id,
            dataset_snapshot_id=dataset_snapshot_id,
            scenario_id=scenario_id,
            chunk_index=index,
            content=content,
            content_checksum=recompute_content_checksum(content),
        )
        chunks.append(chunk)
    await retrieval_bundle.evidence_chunks.add_many(chunks)
    return manifest, document, chunks


def _build_aggregate(
    *,
    dataset_snapshot_id: UUID,
    scenario_id: UUID,
    results: list[RankedEvidenceItem],
    retrieval_configuration_id: UUID | None = None,
    retrieval_run_id: UUID | None = None,
    bundle_id: UUID | None = None,
    bundle_dataset_snapshot_id: UUID | None = None,
    bundle_scenario_id: UUID | None = None,
    bundle_retrieval_run_id: UUID | None = None,
    checksum_override: str | None = None,
) -> tuple[RetrievalConfiguration, RetrievalRun, list[RankedEvidenceItem], EvidenceBundle]:
    """Builds one internally-consistent config + run + results + bundle,
    with explicit matching id overrides across all four levels. The
    ``bundle_*`` override parameters exist so ownership-violation tests can
    deliberately mismatch the bundle's own ownership fields against its
    run's -- every other test leaves them unset (agreeing with the run).

    The bundle's checksum is always the genuinely correct, recomputed value
    for the (possibly deliberately invalid) ``run``/``results``/``bundle``
    passed in, unless ``checksum_override`` is supplied -- this isolates
    ownership-violation tests from ever being conflated with a checksum
    mismatch (ownership is checked first; see module docstring).
    """
    config_id = retrieval_configuration_id or uuid4()
    run_id = retrieval_run_id or uuid4()
    b_id = bundle_id or uuid4()

    config = make_retrieval_configuration(retrieval_configuration_id=config_id)
    run = make_retrieval_run(
        retrieval_run_id=run_id,
        retrieval_configuration_id=config_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
    )
    bundle = make_evidence_bundle(
        bundle_id=b_id,
        dataset_snapshot_id=bundle_dataset_snapshot_id or dataset_snapshot_id,
        scenario_id=bundle_scenario_id or scenario_id,
        retrieval_configuration_id=config_id,
        retrieval_run_id=bundle_retrieval_run_id or run_id,
        items=results,
    )
    if checksum_override is not None:
        bundle = bundle.model_copy(update={"checksum": checksum_override})
    else:
        checksum = recompute_bundle_checksum(run, results, bundle)
        bundle = bundle.model_copy(update={"checksum": checksum})
    return config, run, results, bundle


async def _valid_aggregate(
    retrieval_bundle: RetrievalRepositoryBundle,
    *,
    dataset_snapshot_id: UUID | None = None,
    scenario_id: UUID | None = None,
) -> tuple[RetrievalConfiguration, RetrievalRun, list[RankedEvidenceItem], EvidenceBundle]:
    """Seeds one real chunk and builds one fully valid, ownership-consistent,
    checksum-correct aggregate referencing it."""
    dataset_snapshot_id = dataset_snapshot_id or uuid4()
    scenario_id = scenario_id or uuid4()
    _manifest, _document, chunks = await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id
    )
    chunk = chunks[0]
    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=chunk.evidence_document_id,
        rank=0,
    )
    return _build_aggregate(
        dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id, results=[item]
    )


async def _persist(
    retrieval_bundle: RetrievalRepositoryBundle,
    config: RetrievalConfiguration,
    run: RetrievalRun,
    results: list[RankedEvidenceItem],
    bundle: EvidenceBundle,
) -> None:
    await retrieval_bundle.retrieval_configurations.add(config)
    await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, results, bundle)


# --- retrieval_configurations ------------------------------------------------


async def test_retrieval_configurations_add_then_get_round_trips(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    config = make_retrieval_configuration()

    await retrieval_bundle.retrieval_configurations.add(config)
    fetched = await retrieval_bundle.retrieval_configurations.get(config.retrieval_configuration_id)

    assert fetched == config
    assert fetched.provenance == config.provenance
    assert fetched.filter_specification == config.filter_specification


async def test_retrieval_configurations_add_duplicate_raises_duplicate_identifier(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    config = make_retrieval_configuration()
    await retrieval_bundle.retrieval_configurations.add(config)

    duplicate = make_retrieval_configuration(
        retrieval_configuration_id=config.retrieval_configuration_id
    )
    # Postgres NOTE: a genuine unique-violation here aborts the pooled
    # session's transaction (see module docstring) -- this test deliberately
    # stops at the raise, no post-failure requery.
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.retrieval_configurations.add(duplicate)


async def test_retrieval_configurations_get_missing_raises_record_not_found(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.retrieval_configurations.get(uuid4())


# --- add_complete_aggregate: happy path and round trip ----------------------


async def test_add_complete_aggregate_valid_persists_and_round_trips(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    config, run, results, bundle = await _valid_aggregate(retrieval_bundle)

    await _persist(retrieval_bundle, config, run, results, bundle)

    fetched_run = await retrieval_bundle.retrieval_runs.get(run.retrieval_run_id)
    assert fetched_run == run

    fetched_results = await retrieval_bundle.retrieval_results.list_for_run(run.retrieval_run_id)
    assert fetched_results == results

    fetched_bundle = await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)
    assert fetched_bundle == bundle

    fetched_bundle_for_run = await retrieval_bundle.evidence_bundles.get_for_run(
        run.retrieval_run_id
    )
    assert fetched_bundle_for_run == bundle


async def test_add_complete_aggregate_empty_items_bundle_round_trips(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """An empty-``items`` ``EvidenceBundle`` -- paired with
    ``RetrievalWarning.EMPTY_QUERY`` and ``missing_evidence_indicators=True``
    -- is a legitimate, required domain state (ADR-0013 plan section K:
    empty query / no matching evidence), not an error case. This proves the
    persistence layer accepts and round-trips it end-to-end with zero
    seeded evidence -- no ownership checks are exercised beyond the
    bundle-level ones, since there are no ``results`` to resolve ownership
    for."""
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    config_id = uuid4()
    run_id = uuid4()
    bundle_id = uuid4()

    config = make_retrieval_configuration(retrieval_configuration_id=config_id)
    run = make_retrieval_run(
        retrieval_run_id=run_id,
        retrieval_configuration_id=config_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        warnings=[RetrievalWarning.EMPTY_QUERY],
    )
    results: list[RankedEvidenceItem] = []
    bundle = make_evidence_bundle(
        bundle_id=bundle_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        retrieval_configuration_id=config_id,
        retrieval_run_id=run_id,
        items=results,
        warnings=[RetrievalWarning.EMPTY_QUERY],
        missing_evidence_indicators=True,
    )
    checksum = recompute_bundle_checksum(run, results, bundle)
    bundle = bundle.model_copy(update={"checksum": checksum})

    await _persist(retrieval_bundle, config, run, results, bundle)

    fetched_results = await retrieval_bundle.retrieval_results.list_for_run(run.retrieval_run_id)
    assert fetched_results == []

    fetched_bundle = await retrieval_bundle.evidence_bundles.get_for_run(run.retrieval_run_id)
    assert fetched_bundle.items == []
    assert fetched_bundle == bundle


async def test_retrieval_results_list_for_run_orders_by_rank_not_insertion_order(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    _manifest, _document, chunks = await _seed_corpus(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        chunk_count=3,
    )
    # Deliberately build items in an order that disagrees with rank.
    item_rank_2 = make_ranked_evidence_item(
        evidence_chunk_id=chunks[2].evidence_chunk_id,
        evidence_document_id=chunks[2].evidence_document_id,
        rank=2,
    )
    item_rank_0 = make_ranked_evidence_item(
        evidence_chunk_id=chunks[0].evidence_chunk_id,
        evidence_document_id=chunks[0].evidence_document_id,
        rank=0,
    )
    item_rank_1 = make_ranked_evidence_item(
        evidence_chunk_id=chunks[1].evidence_chunk_id,
        evidence_document_id=chunks[1].evidence_document_id,
        rank=1,
    )
    results_out_of_order = [item_rank_2, item_rank_0, item_rank_1]
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        results=results_out_of_order,
    )

    await _persist(retrieval_bundle, config, run, results, bundle)

    fetched = await retrieval_bundle.retrieval_results.list_for_run(run.retrieval_run_id)

    assert [item.rank for item in fetched] == [0, 1, 2]
    assert [item.evidence_chunk_id for item in fetched] == [
        chunks[0].evidence_chunk_id,
        chunks[1].evidence_chunk_id,
        chunks[2].evidence_chunk_id,
    ]

    # Bug-fix regression (checksum write/load rank-order mismatch): the
    # bundle above was written with `results` in a deliberately out-of-rank-
    # order list. Both `get` and `get_for_run` recompute the bundle checksum
    # at load time (over rank-sorted results) -- before the fix,
    # `recompute_bundle_checksum` canonicalized whatever order it was given,
    # so a write in caller order (out-of-rank) followed by a load-time
    # recompute in rank order would produce a DIFFERENT checksum and raise a
    # false-positive `ChecksumIntegrityError` against this legitimate,
    # uncorrupted bundle. Both loads below must succeed with no exception,
    # proving `recompute_bundle_checksum`'s internal rank-sort makes the
    # checksum independent of caller order.
    #
    # Adapter-parity regression (load-time item-order normalization): a
    # bundle written with `.items` out of rank order must still come back
    # from `get`/`get_for_run` with `.items` in rank-ascending order --
    # Postgres always reconstructs `.items` via `ORDER BY rank`, and the
    # in-memory adapter must match (see `EvidenceBundle` must "preserve
    # ranked-result ordering").
    fetched_bundle = await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)
    assert fetched_bundle.bundle_id == bundle.bundle_id
    assert [item.rank for item in fetched_bundle.items] == [0, 1, 2]
    assert [item.evidence_chunk_id for item in fetched_bundle.items] == [
        chunks[0].evidence_chunk_id,
        chunks[1].evidence_chunk_id,
        chunks[2].evidence_chunk_id,
    ]

    fetched_bundle_for_run = await retrieval_bundle.evidence_bundles.get_for_run(
        run.retrieval_run_id
    )
    assert fetched_bundle_for_run.bundle_id == bundle.bundle_id
    assert [item.rank for item in fetched_bundle_for_run.items] == [0, 1, 2]
    assert [item.evidence_chunk_id for item in fetched_bundle_for_run.items] == [
        chunks[0].evidence_chunk_id,
        chunks[1].evidence_chunk_id,
        chunks[2].evidence_chunk_id,
    ]


async def test_retrieval_runs_get_missing_raises_record_not_found(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.retrieval_runs.get(uuid4())


async def test_evidence_bundles_get_missing_raises_record_not_found(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_bundles.get(uuid4())


async def test_evidence_bundles_get_for_run_missing_raises_record_not_found(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_bundles.get_for_run(uuid4())


async def test_add_complete_aggregate_duplicate_run_id_also_covers_a_second_bundle_for_that_run(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """Repeat ``retrieval_run_id`` raises ``DuplicateIdentifierError``.

    This single test also demonstrates that "a second bundle for an
    already-bundled run" is structurally unreachable via any OTHER route in
    this API: ``add_complete_aggregate``'s ownership check requires
    ``bundle.retrieval_run_id == run.retrieval_run_id``, so a caller cannot
    attach a second, different bundle to an already-persisted run without
    reusing that exact run id -- which always hits this same
    duplicate-run-id rejection first, in both adapters, before any
    per-run-bundle-uniqueness check is ever reached.
    """
    config, run, results, bundle = await _valid_aggregate(retrieval_bundle)
    await _persist(retrieval_bundle, config, run, results, bundle)

    # Recompute the checksum for the mutated bundle_id -- otherwise a
    # ChecksumIntegrityError (checked before the run INSERT) would mask the
    # duplicate-run-id rejection this test actually targets.
    second_bundle = bundle.model_copy(update={"bundle_id": uuid4()})
    recomputed_checksum = recompute_bundle_checksum(run, results, second_bundle)
    second_bundle = second_bundle.model_copy(update={"checksum": recomputed_checksum})

    # Postgres NOTE: see module docstring -- stops at the raise, no
    # post-failure requery (the run INSERT's unique-violation aborts the
    # pooled session's transaction).
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, results, second_bundle)


async def test_add_complete_aggregate_duplicate_bundle_id_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    config1, run1, results1, bundle1 = await _valid_aggregate(retrieval_bundle)
    await _persist(retrieval_bundle, config1, run1, results1, bundle1)

    # A second, otherwise-independent aggregate that reuses bundle1's
    # bundle_id -- everything else (run id, dataset_snapshot_id, scenario_id)
    # is fresh.
    config2, run2, results2, bundle2 = await _valid_aggregate(retrieval_bundle)
    await retrieval_bundle.retrieval_configurations.add(config2)
    colliding_bundle = bundle2.model_copy(update={"bundle_id": bundle1.bundle_id})
    recomputed_checksum = recompute_bundle_checksum(run2, results2, colliding_bundle)
    colliding_bundle = colliding_bundle.model_copy(update={"checksum": recomputed_checksum})

    # Postgres NOTE: see module docstring -- stops at the raise, no
    # post-failure requery (the bundle INSERT's unique-violation aborts the
    # pooled session's transaction).
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.retrieval_runs.add_complete_aggregate(
            run2, results2, colliding_bundle
        )


# --- ownership validation ----------------------------------------------------


async def test_ownership_item_from_different_scenario_same_snapshot_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    shared_snapshot_id = uuid4()
    run_scenario_id = uuid4()
    other_scenario_id = uuid4()
    await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=shared_snapshot_id, scenario_id=run_scenario_id
    )
    _manifest, _document, other_chunks = await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=shared_snapshot_id, scenario_id=other_scenario_id
    )
    other_chunk = other_chunks[0]

    item = make_ranked_evidence_item(
        evidence_chunk_id=other_chunk.evidence_chunk_id,
        evidence_document_id=other_chunk.evidence_document_id,
        rank=0,
    )
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=shared_snapshot_id, scenario_id=run_scenario_id, results=[item]
    )
    await retrieval_bundle.retrieval_configurations.add(config)

    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, results, bundle)

    # No partial write -- safe to re-query: ownership is checked before any
    # row is written (see module docstring).
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.retrieval_runs.get(run.retrieval_run_id)
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)


async def test_ownership_item_from_different_snapshot_entirely_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    run_snapshot_id = uuid4()
    other_snapshot_id = uuid4()
    scenario_id = uuid4()
    await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=run_snapshot_id, scenario_id=scenario_id
    )
    _manifest, _document, other_chunks = await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=other_snapshot_id, scenario_id=scenario_id
    )
    other_chunk = other_chunks[0]

    item = make_ranked_evidence_item(
        evidence_chunk_id=other_chunk.evidence_chunk_id,
        evidence_document_id=other_chunk.evidence_document_id,
        rank=0,
    )
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=run_snapshot_id, scenario_id=scenario_id, results=[item]
    )
    await retrieval_bundle.retrieval_configurations.add(config)

    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, results, bundle)

    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.retrieval_runs.get(run.retrieval_run_id)
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)


async def test_ownership_item_document_id_disagreement_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    _manifest, _document, chunks = await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id
    )
    chunk = chunks[0]

    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=uuid4(),  # Disagrees with chunk's real evidence_document_id.
        rank=0,
    )
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id, results=[item]
    )
    await retrieval_bundle.retrieval_configurations.add(config)

    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, results, bundle)

    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.retrieval_runs.get(run.retrieval_run_id)
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)


async def test_ownership_bundle_scenario_id_disagrees_with_run_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    _manifest, _document, chunks = await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id
    )
    chunk = chunks[0]
    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=chunk.evidence_document_id,
        rank=0,
    )
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        results=[item],
        bundle_scenario_id=uuid4(),
    )
    await retrieval_bundle.retrieval_configurations.add(config)

    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, results, bundle)

    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.retrieval_runs.get(run.retrieval_run_id)
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)


async def test_ownership_bundle_dataset_snapshot_id_disagrees_with_run_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    _manifest, _document, chunks = await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id
    )
    chunk = chunks[0]
    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=chunk.evidence_document_id,
        rank=0,
    )
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        results=[item],
        bundle_dataset_snapshot_id=uuid4(),
    )
    await retrieval_bundle.retrieval_configurations.add(config)

    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, results, bundle)

    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.retrieval_runs.get(run.retrieval_run_id)
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)


async def test_ownership_mixed_batch_multiple_scenarios_raises_and_nothing_persisted(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    run_scenario_id = uuid4()
    other_scenario_id = uuid4()
    _manifest, _document, valid_chunks = await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=dataset_snapshot_id, scenario_id=run_scenario_id
    )
    _manifest2, _document2, other_chunks = await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=dataset_snapshot_id, scenario_id=other_scenario_id
    )
    valid_chunk = valid_chunks[0]
    other_chunk = other_chunks[0]

    valid_item = make_ranked_evidence_item(
        evidence_chunk_id=valid_chunk.evidence_chunk_id,
        evidence_document_id=valid_chunk.evidence_document_id,
        rank=0,
    )
    other_item = make_ranked_evidence_item(
        evidence_chunk_id=other_chunk.evidence_chunk_id,
        evidence_document_id=other_chunk.evidence_document_id,
        rank=1,
    )
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=run_scenario_id,
        results=[valid_item, other_item],
    )
    await retrieval_bundle.retrieval_configurations.add(config)

    with pytest.raises(OwnershipIntegrityError):
        await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, results, bundle)

    # All-or-nothing: NOTHING was persisted, not even the run or the item
    # that was individually valid.
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.retrieval_runs.get(run.retrieval_run_id)
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)
    assert await retrieval_bundle.retrieval_results.list_for_run(run.retrieval_run_id) == []


async def test_ownership_unknown_evidence_chunk_id_raises_record_not_found(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()

    item = make_ranked_evidence_item(
        evidence_chunk_id=uuid4(),  # Never seeded anywhere.
        evidence_document_id=uuid4(),
        rank=0,
    )
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id, results=[item]
    )
    await retrieval_bundle.retrieval_configurations.add(config)

    # Existence is checked BEFORE the ownership comparisons -- an unknown
    # evidence_chunk_id raises RecordNotFoundError, not OwnershipIntegrityError.
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, results, bundle)

    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.retrieval_runs.get(run.retrieval_run_id)
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)


# --- bundle checksum: write-time rejection -----------------------------------


async def test_add_complete_aggregate_mismatched_checksum_rejected_before_any_write(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    _manifest, _document, chunks = await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id
    )
    chunk = chunks[0]
    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=chunk.evidence_document_id,
        rank=0,
    )
    # Deliberately wrong checksum -- never matches recompute_bundle_checksum's
    # real output for this (otherwise fully ownership-valid) aggregate.
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        results=[item],
        checksum_override="f" * 64,
    )
    await retrieval_bundle.retrieval_configurations.add(config)

    # Checksum is checked after ownership but before any row is written (see
    # module docstring) -- safe to re-query afterward, no aborted session.
    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.retrieval_runs.add_complete_aggregate(run, results, bundle)

    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.retrieval_runs.get(run.retrieval_run_id)
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)
    # The repository never silently recalculates/overwrites a mismatched
    # checksum: nothing at all was stored, so there is no "repaired" bundle
    # to find under this id -- the RecordNotFoundError above already proves
    # this, no separate test needed (see this task's brief).


# --- bundle checksum: pure-function determinism / sensitivity ---------------
#
# These exercise `recompute_bundle_checksum` directly -- a pure function with
# zero I/O, reused unchanged by both adapters (see
# `app.adapters.postgres.retrieval_mappers`'s module docstring on the
# "adapter parity guaranteed by construction" design) -- so they need no
# `retrieval_bundle` fixture and are not parametrized across adapters.


def _canonical_checksum_inputs() -> tuple[RetrievalRun, list[RankedEvidenceItem], EvidenceBundle]:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    config_id = uuid4()
    run_id = uuid4()
    bundle_id = uuid4()
    run = make_retrieval_run(
        retrieval_run_id=run_id,
        retrieval_configuration_id=config_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
    )
    item_a = make_ranked_evidence_item(
        rank=0, evidence_chunk_id=uuid4(), evidence_document_id=uuid4()
    )
    item_b = make_ranked_evidence_item(
        rank=1, evidence_chunk_id=uuid4(), evidence_document_id=uuid4()
    )
    results = [item_a, item_b]
    bundle = make_evidence_bundle(
        bundle_id=bundle_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        retrieval_configuration_id=config_id,
        retrieval_run_id=run_id,
        items=results,
        warnings=[RetrievalWarning.EMPTY_QUERY],
    )
    return run, results, bundle


def test_recompute_bundle_checksum_is_deterministic_for_identical_input() -> None:
    run, results, bundle = _canonical_checksum_inputs()

    first = recompute_bundle_checksum(run, results, bundle)
    second = recompute_bundle_checksum(run, results, bundle)

    assert first == second


def test_recompute_bundle_checksum_is_insensitive_to_results_list_order_for_fixed_ranks() -> None:
    """Bug-fix regression (checksum write/load rank-order mismatch):
    ``recompute_bundle_checksum`` sorts its own local copy of ``results`` by
    ``rank`` internally before hashing (see its docstring) -- so a caller
    passing the exact same items in a different LIST position, with ranks
    unchanged, must produce the IDENTICAL checksum. This is what makes
    write-time (caller-supplied order) and load-time (always reconstructed
    pre-sorted by rank) call sites agree regardless of incidental list
    order. This replaces a prior version of this test that asserted the
    opposite (raw list-order sensitivity) -- that was the bug: the checksum
    must depend on which *content* sits at which *rank*, never on
    incidental caller/insertion order."""
    run, results, bundle = _canonical_checksum_inputs()
    reordered_results = [results[1], results[0]]

    original_checksum = recompute_bundle_checksum(run, results, bundle)
    reordered_checksum = recompute_bundle_checksum(run, reordered_results, bundle)

    assert original_checksum == reordered_checksum


def test_recompute_bundle_checksum_is_sensitive_to_which_content_sits_at_which_rank() -> None:
    """Complement to the list-order-insensitivity test above: swapping which
    item's *content* occupies which *rank* (as opposed to merely swapping
    two already-correctly-ranked items' list positions) still changes the
    sorted canonical sequence, so the checksum still changes -- this is the
    genuine reordering the docstring says remains detected."""
    run, results, bundle = _canonical_checksum_inputs()
    item_a, item_b = results
    swapped_results = [
        item_a.model_copy(update={"rank": item_b.rank}),
        item_b.model_copy(update={"rank": item_a.rank}),
    ]

    original_checksum = recompute_bundle_checksum(run, results, bundle)
    swapped_checksum = recompute_bundle_checksum(run, swapped_results, bundle)

    assert original_checksum != swapped_checksum


_MutationInput = tuple[RetrievalRun, list[RankedEvidenceItem], EvidenceBundle]


def _mutate_bundle_id(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    return r, res, b.model_copy(update={"bundle_id": uuid4()})


def _mutate_schema_version(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    return r, res, b.model_copy(update={"schema_version": f"{b.schema_version}-mutated"})


def _mutate_dataset_snapshot_id(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    return r, res, b.model_copy(update={"dataset_snapshot_id": uuid4()})


def _mutate_scenario_id(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    return r, res, b.model_copy(update={"scenario_id": uuid4()})


def _mutate_retrieval_configuration_id(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    return r, res, b.model_copy(update={"retrieval_configuration_id": uuid4()})


def _mutate_retrieval_run_id(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    return r, res, b.model_copy(update={"retrieval_run_id": uuid4()})


def _mutate_item_rank(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    return r, [res[0].model_copy(update={"rank": 7}), res[1]], b


def _mutate_item_score(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    return r, [res[0].model_copy(update={"score": res[0].score + 1.0}), res[1]], b


def _mutate_item_evidence_chunk_id(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    return r, [res[0].model_copy(update={"evidence_chunk_id": uuid4()}), res[1]], b


def _mutate_item_evidence_document_id(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    return r, [res[0].model_copy(update={"evidence_document_id": uuid4()}), res[1]], b


def _mutate_item_classification(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    # `_canonical_checksum_inputs`'s items default to `EvidentiaryStance
    # .NEUTRAL` (via `make_ranked_evidence_item`) -- no obstacle to
    # constructing a different real value here (unlike `is_synthetic`
    # below), since `EvidentiaryStance` has multiple legitimate members.
    new_classification = EvidentiaryStance.CONTRADICTING
    assert res[0].classification != new_classification
    return r, [res[0].model_copy(update={"classification": new_classification}), res[1]], b


def _mutate_bundle_is_synthetic(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    # `EvidenceBundle.is_synthetic` is `Literal[True]` -- the public
    # constructor rejects any other value with a `ValidationError`, so there
    # is no way to build an alternate-value bundle via `EvidenceBundle(...)`.
    # `model_copy(update={...})`, however, is an unvalidated shallow copy
    # (unlike the constructor) and is already this exact test module's own
    # technique for every other `_mutate_*` helper above -- it bypasses
    # validation just like a `model_construct`-level bypass would, without
    # needing a separate technique. This is confirmed to work: `model_copy`
    # does not re-run pydantic validators, so `b.is_synthetic` can be
    # legitimately forced to `False` here purely to prove the checksum
    # envelope is sensitive to this field's value.
    return r, res, b.model_copy(update={"is_synthetic": False})


def _mutate_warning(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    new_warnings = [*b.warnings, RetrievalWarning.NO_MATCHING_EVIDENCE]
    return r, res, b.model_copy(update={"warnings": new_warnings})


def _mutate_missing_evidence_indicators(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    flipped = not b.missing_evidence_indicators
    return r, res, b.model_copy(update={"missing_evidence_indicators": flipped})


def _mutate_provenance(
    r: RetrievalRun, res: list[RankedEvidenceItem], b: EvidenceBundle
) -> _MutationInput:
    new_provenance = make_provenance(source_id="different-fixture-source")
    return r, res, b.model_copy(update={"provenance": new_provenance})


_CHECKSUM_FIELD_MUTATIONS: list[tuple[str, Any]] = [
    ("bundle_id", _mutate_bundle_id),
    ("schema_version", _mutate_schema_version),
    ("dataset_snapshot_id", _mutate_dataset_snapshot_id),
    ("scenario_id", _mutate_scenario_id),
    ("retrieval_configuration_id", _mutate_retrieval_configuration_id),
    ("retrieval_run_id", _mutate_retrieval_run_id),
    ("item_rank", _mutate_item_rank),
    ("item_score", _mutate_item_score),
    ("item_evidence_chunk_id", _mutate_item_evidence_chunk_id),
    ("item_evidence_document_id", _mutate_item_evidence_document_id),
    ("item_classification", _mutate_item_classification),
    ("warning", _mutate_warning),
    ("missing_evidence_indicators", _mutate_missing_evidence_indicators),
    ("provenance", _mutate_provenance),
    ("is_synthetic", _mutate_bundle_is_synthetic),
]

assert len(_CHECKSUM_FIELD_MUTATIONS) == 15


@pytest.mark.parametrize(
    "label,mutate",
    _CHECKSUM_FIELD_MUTATIONS,
    ids=[label for label, _ in _CHECKSUM_FIELD_MUTATIONS],
)
def test_recompute_bundle_checksum_is_sensitive_to_each_canonical_field(
    label: str, mutate: Any
) -> None:
    run, results, bundle = _canonical_checksum_inputs()
    baseline = recompute_bundle_checksum(run, results, bundle)

    mutated_run, mutated_results, mutated_bundle = mutate(run, results, bundle)
    mutated_checksum = recompute_bundle_checksum(mutated_run, mutated_results, mutated_bundle)

    assert mutated_checksum != baseline, f"checksum did not change when mutating {label!r}"


# --- bundle checksum: load-time corruption detection ------------------------


def _corruption_target(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> InMemoryEvidenceBundleRepository | PostgresEvidenceBundleRepository:
    repo = retrieval_bundle.evidence_bundles
    if isinstance(repo, InMemoryEvidenceBundleRepository | PostgresEvidenceBundleRepository):
        return repo
    pytest.fail(f"Unrecognized adapter: {type(repo)!r}")  # pragma: no cover


async def test_reordered_persisted_results_are_detected_on_load(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    _manifest, _document, chunks = await _seed_corpus(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        chunk_count=2,
    )
    item0 = make_ranked_evidence_item(
        evidence_chunk_id=chunks[0].evidence_chunk_id,
        evidence_document_id=chunks[0].evidence_document_id,
        rank=0,
    )
    item1 = make_ranked_evidence_item(
        evidence_chunk_id=chunks[1].evidence_chunk_id,
        evidence_document_id=chunks[1].evidence_document_id,
        rank=1,
    )
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id, results=[item0, item1]
    )
    await _persist(retrieval_bundle, config, run, results, bundle)

    repo = _corruption_target(retrieval_bundle)
    if isinstance(repo, InMemoryEvidenceBundleRepository):
        stored = repo._results[run.retrieval_run_id]
        rank_by_id = {item.evidence_chunk_id: item.rank for item in stored}
        swapped_rank_0 = stored[0].rank
        swapped_rank_1 = stored[1].rank
        repo._results[run.retrieval_run_id] = [
            stored[0].model_copy(update={"rank": swapped_rank_1}),
            stored[1].model_copy(update={"rank": swapped_rank_0}),
        ]
        del rank_by_id
    else:
        assert isinstance(repo, PostgresEvidenceBundleRepository)
        session = repo._session
        # Two-statement swap via a temporary out-of-range rank, avoiding any
        # intermediate violation of uq_retrieval_results_run_rank.
        await session.execute(
            update(retrieval_results)
            .where(
                (retrieval_results.c.retrieval_run_id == run.retrieval_run_id)
                & (retrieval_results.c.rank == 0)
            )
            .values(rank=-1)
        )
        await session.execute(
            update(retrieval_results)
            .where(
                (retrieval_results.c.retrieval_run_id == run.retrieval_run_id)
                & (retrieval_results.c.rank == 1)
            )
            .values(rank=0)
        )
        await session.execute(
            update(retrieval_results)
            .where(
                (retrieval_results.c.retrieval_run_id == run.retrieval_run_id)
                & (retrieval_results.c.rank == -1)
            )
            .values(rank=1)
        )

    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)
    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.evidence_bundles.get_for_run(run.retrieval_run_id)


async def test_missing_persisted_result_is_detected_on_load(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    _manifest, _document, chunks = await _seed_corpus(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        chunk_count=2,
    )
    item0 = make_ranked_evidence_item(
        evidence_chunk_id=chunks[0].evidence_chunk_id,
        evidence_document_id=chunks[0].evidence_document_id,
        rank=0,
    )
    item1 = make_ranked_evidence_item(
        evidence_chunk_id=chunks[1].evidence_chunk_id,
        evidence_document_id=chunks[1].evidence_document_id,
        rank=1,
    )
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id, results=[item0, item1]
    )
    await _persist(retrieval_bundle, config, run, results, bundle)

    repo = _corruption_target(retrieval_bundle)
    if isinstance(repo, InMemoryEvidenceBundleRepository):
        stored = repo._results[run.retrieval_run_id]
        del stored[0]
    else:
        assert isinstance(repo, PostgresEvidenceBundleRepository)
        await repo._session.execute(
            delete(retrieval_results).where(
                (retrieval_results.c.retrieval_run_id == run.retrieval_run_id)
                & (retrieval_results.c.rank == 0)
            )
        )

    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)


async def test_extra_persisted_result_is_detected_on_load(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    _manifest, _document, chunks = await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id
    )
    chunk = chunks[0]
    item0 = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=chunk.evidence_document_id,
        rank=0,
    )
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id, results=[item0]
    )
    await _persist(retrieval_bundle, config, run, results, bundle)

    extra_item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=chunk.evidence_document_id,
        rank=99,
    )
    repo = _corruption_target(retrieval_bundle)
    if isinstance(repo, InMemoryEvidenceBundleRepository):
        repo._results[run.retrieval_run_id].append(extra_item)
    else:
        assert isinstance(repo, PostgresEvidenceBundleRepository)
        await repo._session.execute(
            insert(retrieval_results).values(
                retrieval_result_id=uuid4(),
                retrieval_run_id=run.retrieval_run_id,
                evidence_chunk_id=extra_item.evidence_chunk_id,
                evidence_document_id=extra_item.evidence_document_id,
                rank=extra_item.rank,
                score=extra_item.score,
                classification=extra_item.classification.value,
            )
        )

    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)


async def test_corrupted_persisted_result_data_is_detected_on_load(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    _manifest, _document, chunks = await _seed_corpus(
        retrieval_bundle, dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id
    )
    chunk = chunks[0]
    item0 = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=chunk.evidence_document_id,
        rank=0,
        score=0.5,
    )
    config, run, results, bundle = _build_aggregate(
        dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id, results=[item0]
    )
    await _persist(retrieval_bundle, config, run, results, bundle)

    repo = _corruption_target(retrieval_bundle)
    if isinstance(repo, InMemoryEvidenceBundleRepository):
        stored = repo._results[run.retrieval_run_id]
        repo._results[run.retrieval_run_id] = [stored[0].model_copy(update={"score": 999.0})]
    else:
        assert isinstance(repo, PostgresEvidenceBundleRepository)
        await repo._session.execute(
            update(retrieval_results)
            .where(
                (retrieval_results.c.retrieval_run_id == run.retrieval_run_id)
                & (retrieval_results.c.rank == 0)
            )
            .values(score=999.0)
        )

    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)


# --- repository hygiene: returned-object isolation / no mutable aliasing ----


async def test_retrieval_configurations_get_returns_a_copy_isolated_from_the_store(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    config = make_retrieval_configuration()
    await retrieval_bundle.retrieval_configurations.add(config)

    fetched = await retrieval_bundle.retrieval_configurations.get(config.retrieval_configuration_id)
    fetched.filter_specification.allowed_source_categories.append(
        FictionalSourceCategory.FIELD_SENSOR_NETWORK
    )
    fetched.provenance.transformation_chain.append("tampered")

    refetched = await retrieval_bundle.retrieval_configurations.get(
        config.retrieval_configuration_id
    )
    assert refetched.provenance.transformation_chain == config.provenance.transformation_chain
    assert (
        refetched.filter_specification.allowed_source_categories
        == config.filter_specification.allowed_source_categories
    )


async def test_retrieval_runs_get_returns_a_copy_isolated_from_the_store(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    config, run, results, bundle = await _valid_aggregate(retrieval_bundle)
    await _persist(retrieval_bundle, config, run, results, bundle)

    fetched = await retrieval_bundle.retrieval_runs.get(run.retrieval_run_id)
    fetched.warnings.append(RetrievalWarning.EMPTY_QUERY)
    fetched.provenance.transformation_chain.append("tampered")

    refetched = await retrieval_bundle.retrieval_runs.get(run.retrieval_run_id)
    assert refetched.warnings == run.warnings
    assert refetched.provenance.transformation_chain == run.provenance.transformation_chain


async def test_retrieval_results_list_for_run_returns_a_list_isolated_from_the_store(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    config, run, results, bundle = await _valid_aggregate(retrieval_bundle)
    await _persist(retrieval_bundle, config, run, results, bundle)

    fetched = await retrieval_bundle.retrieval_results.list_for_run(run.retrieval_run_id)
    # Mutating the returned list itself must never alias the underlying
    # store's own list (in-memory) / affect the next query (Postgres).
    fetched.append(
        make_ranked_evidence_item(
            evidence_chunk_id=uuid4(), evidence_document_id=uuid4(), rank=999
        )
    )

    refetched = await retrieval_bundle.retrieval_results.list_for_run(run.retrieval_run_id)
    assert refetched == results


async def test_evidence_bundles_get_returns_a_copy_isolated_from_the_store(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    config, run, results, bundle = await _valid_aggregate(retrieval_bundle)
    await _persist(retrieval_bundle, config, run, results, bundle)

    fetched = await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)
    fetched.warnings.append(RetrievalWarning.EMPTY_QUERY)
    fetched.provenance.transformation_chain.append("tampered")

    refetched = await retrieval_bundle.evidence_bundles.get(bundle.bundle_id)
    assert refetched.warnings == bundle.warnings
    assert refetched.provenance.transformation_chain == bundle.provenance.transformation_chain


# --- layer-2 evaluation-truth isolation (ADR-0013 plan section K; Task
# 5A-2B's own assigned layer of the four-layer leakage-test guarantee -- see
# the module docstring update in
# tests/unit/schemas/test_retrieval_evaluation_isolation.py) -------------------


def test_postgres_retrieval_repositories_module_never_references_ground_truth_labels() -> None:
    """Structural regression backstop, not a live-data-leak check:
    ``retrieval_ground_truth_labels`` (the table) and
    ``RetrievalGroundTruthLabel`` (the schema type) are the one Phase 5A
    evaluation-truth concept a single, narrowly-scoped repository is
    authorized to read -- this confirms every OTHER class in
    ``app.adapters.postgres.retrieval_repositories`` (the retrieval/bundle/
    explanation/claim/human-review-packet query-building code --
    ``PostgresEvidenceBundleRepository``/``PostgresRetrievalResultRepository``
    and every other class except the two Task 5A-5 evaluation-only
    repositories below) never joins, selects from, or otherwise references
    that table/type, so a future task cannot introduce an evaluation-truth
    leak into any of THOSE queries without this test catching it first.

    **Updated for Task 5A-5 (ADR-0013):** this module now also hosts
    ``PostgresRetrievalEvaluationRepository``/
    ``PostgresRetrievalGroundTruthRepository`` -- the one component pair
    plan section K/L/M/X explicitly authorizes to read
    ``RetrievalGroundTruthLabel`` -- per the plan's own instruction that
    Postgres implementations for every Phase 5A repository "grow
    incrementally" in this same shared file. The check therefore narrows
    from a whole-module import scan (correct only when no class in this
    file had any legitimate reason to reference ground truth) to a
    per-class source scan, excluding exactly those two authorized classes
    by name -- preserving the original guarantee for every retrieval/
    bundle/explanation/claim/human-review-packet class unchanged.

    AST-based import scan, mirroring
    ``test_evidence_corpus_module_does_not_import_retrieval_evaluation``'s
    exact technique, applied per-class via ``inspect.getsource`` (each
    class's own docstring may legitimately mention
    "retrieval_evaluation"/"RetrievalGroundTruthLabel" in prose without
    that being a leak -- a naive substring search over raw source would
    false-positive on documentation, so this uses the same AST-based name
    scan the whole-module precedent used, scoped per class instead).
    """
    authorized_ground_truth_reader_classes = {
        "PostgresRetrievalEvaluationRepository",
        "PostgresRetrievalGroundTruthRepository",
    }
    isolated_class_names = [
        name
        for name, obj in vars(retrieval_repositories).items()
        if inspect.isclass(obj)
        and obj.__module__ == retrieval_repositories.__name__
        and name not in authorized_ground_truth_reader_classes
    ]
    assert isolated_class_names, "expected at least one isolated repository class to scan"

    for class_name in isolated_class_names:
        class_source = inspect.getsource(getattr(retrieval_repositories, class_name))
        tree = ast.parse(class_source)

        imported_names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                imported_names.add(node.id)
            elif isinstance(node, ast.Attribute):
                imported_names.add(node.attr)

        assert "RetrievalGroundTruthLabel" not in imported_names, (
            f"{class_name} must not reference RetrievalGroundTruthLabel"
        )

        # Plain-text scan for the bare table-name string, excluding this
        # class's own docstring (which may legitimately discuss the table
        # in prose) -- mirroring the whole-module precedent's identical
        # false-positive concern, scoped per class instead.
        class_node = next(
            node
            for node in ast.walk(ast.parse(class_source))
            if isinstance(node, ast.ClassDef) and node.name == class_name
        )
        class_docstring = ast.get_docstring(class_node) or ""
        source_without_docstring = class_source.replace(class_docstring, "", 1)
        assert "retrieval_ground_truth_labels" not in source_without_docstring, (
            f"{class_name} must not reference the retrieval_ground_truth_labels table"
        )
