"""Transaction-boundary atomicity for ``RetrievalPostgresUnitOfWork``'s
retrieval-run/evidence-bundle repositories (Phase 5A, Task 5A-2B; ADR-0013).

Mirrors ``tests/db/test_evidence_corpus_atomicity.py``'s exact pattern,
applied to ``PostgresRetrievalRunRepository.add_complete_aggregate``'s
run+results+bundle write sequence instead of
``RegisterEvidenceCorpus.execute``'s manifest+documents+chunks sequence. The
in-memory adapter has no transaction concept to test this against; this is
Postgres-only.

``add_complete_aggregate`` is documented (see
``app.adapters.postgres.retrieval_repositories``'s module docstring) to be
atomic-or-nothing internally: ownership is verified, then the checksum, and
only once both pass are ``run``, then ``results``, then ``bundle`` inserted,
sequentially, inside whatever transaction the caller's
``RetrievalPostgresUnitOfWork`` owns. There is therefore no seam to inject a
failure *between* two of its own internal steps without editing that
production method itself (out of scope for this dispatch -- see the repo's
`app.repositories.retrieval_interfaces.RetrievalRunRepository
.add_complete_aggregate` contract). This module's
``test_partial_failure_after_run_write_rolls_back_everything`` therefore
instead proves the *unit of work's own* transaction boundary: a fully
successful ``add_complete_aggregate`` call, followed by a later failure
still inside the same ``RetrievalPostgresUnitOfWork`` context, rolls
everything back together -- mirroring
``test_retrieval_postgres_unit_of_work_rolls_back_everything_on_mid_sequence_failure``'s
actual pattern from the Task 5A-2A precedent file.

Every ``RankedEvidenceItem`` referenced by a valid aggregate below points at
a REAL, separately-persisted ``EvidenceChunk``/``EvidenceDocument`` (seeded
via the same widened bundle's Task 5A-2A corpus repositories, inside the
SAME unit-of-work transaction) -- ownership agreement, and its genuine
violation, can only be tested against real, registered corpus data (see this
task's brief), not just mismatched factory defaults.
"""

from uuid import UUID, uuid4

import pytest

from app.adapters.postgres.retrieval_mappers import (
    recompute_bundle_checksum,
    recompute_content_checksum,
)
from app.adapters.postgres.retrieval_unit_of_work import (
    RetrievalPostgresRepositoryBundle,
    RetrievalPostgresUnitOfWork,
)
from app.repositories.errors import (
    ChecksumIntegrityError,
    OwnershipIntegrityError,
    RecordNotFoundError,
)
from app.schemas.evidence_corpus import EvidenceChunk
from app.schemas.retrieval import (
    EvidenceBundle,
    RankedEvidenceItem,
    RetrievalConfiguration,
    RetrievalRun,
)
from tests.db.conftest import MigratedDatabase
from tests.unit.schemas.factories import (
    make_evidence_bundle,
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_ranked_evidence_item,
    make_retrieval_configuration,
    make_retrieval_run,
)

_DOCUMENT_CONTENT = "Fixture evidence-document content for retrieval-run atomicity tests."
_CHUNK_CONTENT = "Fixture chunk content for retrieval-run atomicity tests."


class _DeliberateFailure(Exception):
    """Raised deliberately, still inside an otherwise-fully-successful unit-
    of-work context, to simulate a failure occurring later in the same
    logical transaction -- after ``add_complete_aggregate``'s own internal
    writes already succeeded."""


async def _seed_corpus(
    bundle: RetrievalPostgresRepositoryBundle,
    *,
    dataset_snapshot_id: UUID,
    scenario_id: UUID,
) -> EvidenceChunk:
    """Seeds one real manifest -> document -> chunk chain, registered under
    ``dataset_snapshot_id``/``scenario_id``, with a genuinely valid,
    recomputed ``content_checksum`` -- mirrors
    ``tests/contract/test_retrieval_run_repositories.py``'s ``_seed_corpus``,
    reduced to exactly one chunk (all this module's tests need)."""
    manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=dataset_snapshot_id, scenario_ids=[scenario_id]
    )
    await bundle.evidence_corpus_manifests.add(manifest)

    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=_DOCUMENT_CONTENT,
        content_checksum=recompute_content_checksum(_DOCUMENT_CONTENT),
    )
    await bundle.evidence_documents.add_many([document])

    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content=_CHUNK_CONTENT,
        content_checksum=recompute_content_checksum(_CHUNK_CONTENT),
    )
    await bundle.evidence_chunks.add_many([chunk])
    return chunk


def _build_aggregate(
    *,
    dataset_snapshot_id: UUID,
    scenario_id: UUID,
    chunk: EvidenceChunk,
    checksum_override: str | None = None,
) -> tuple[RetrievalConfiguration, RetrievalRun, list[RankedEvidenceItem], EvidenceBundle]:
    """Builds one internally-consistent config + run + one-item results +
    bundle referencing ``chunk``, with explicit matching id overrides across
    every level, and a genuinely correct, recomputed bundle checksum unless
    ``checksum_override`` is supplied."""
    config_id = uuid4()
    run_id = uuid4()
    config = make_retrieval_configuration(retrieval_configuration_id=config_id)
    run = make_retrieval_run(
        retrieval_run_id=run_id,
        retrieval_configuration_id=config_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
    )
    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=chunk.evidence_document_id,
        rank=0,
    )
    results: list[RankedEvidenceItem] = [item]
    bundle = make_evidence_bundle(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        retrieval_configuration_id=config_id,
        retrieval_run_id=run_id,
        items=results,
    )
    if checksum_override is not None:
        bundle = bundle.model_copy(update={"checksum": checksum_override})
    else:
        checksum = recompute_bundle_checksum(run, results, bundle)
        bundle = bundle.model_copy(update={"checksum": checksum})
    return config, run, results, bundle


async def test_add_complete_aggregate_commits_run_results_and_bundle_together(
    migrated_database: MigratedDatabase,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        chunk = await _seed_corpus(
            bundle, dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id
        )
        config, run, results, evidence_bundle = _build_aggregate(
            dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id, chunk=chunk
        )
        await bundle.retrieval_configurations.add(config)
        await bundle.retrieval_runs.add_complete_aggregate(run, results, evidence_bundle)

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        stored_run = await bundle.retrieval_runs.get(run.retrieval_run_id)
        assert stored_run == run

        stored_results = await bundle.retrieval_results.list_for_run(run.retrieval_run_id)
        assert stored_results == results

        stored_bundle = await bundle.evidence_bundles.get(evidence_bundle.bundle_id)
        assert stored_bundle == evidence_bundle


async def test_ownership_failure_rolls_back_the_whole_transaction(
    migrated_database: MigratedDatabase,
) -> None:
    shared_snapshot_id = uuid4()
    run_scenario_id = uuid4()
    other_scenario_id = uuid4()

    with pytest.raises(OwnershipIntegrityError):
        async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await _seed_corpus(
                bundle, dataset_snapshot_id=shared_snapshot_id, scenario_id=run_scenario_id
            )
            # `other_chunk` genuinely belongs to a different, real,
            # separately-persisted scenario than the run/bundle below claim
            # -- a real ownership violation against registered corpus data,
            # not a mismatched factory default.
            other_chunk = await _seed_corpus(
                bundle, dataset_snapshot_id=shared_snapshot_id, scenario_id=other_scenario_id
            )
            config, run, results, evidence_bundle = _build_aggregate(
                dataset_snapshot_id=shared_snapshot_id,
                scenario_id=run_scenario_id,
                chunk=other_chunk,
            )
            await bundle.retrieval_configurations.add(config)
            await bundle.retrieval_runs.add_complete_aggregate(run, results, evidence_bundle)

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        # Neither the run, NOR any result, NOR the bundle persisted -- three
        # separate re-fetch assertions, proving the whole transaction
        # (including the corpus seeded moments earlier in the same
        # transaction) rolled back together.
        with pytest.raises(RecordNotFoundError):
            await bundle.retrieval_runs.get(run.retrieval_run_id)
        assert await bundle.retrieval_results.list_for_run(run.retrieval_run_id) == []
        with pytest.raises(RecordNotFoundError):
            await bundle.evidence_bundles.get(evidence_bundle.bundle_id)


async def test_checksum_failure_rolls_back_the_whole_transaction(
    migrated_database: MigratedDatabase,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()

    with pytest.raises(ChecksumIntegrityError):
        async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            chunk = await _seed_corpus(
                bundle, dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id
            )
            # Ownership is fully valid here -- only the checksum is
            # deliberately wrong, isolating this test from the ownership
            # path (checked first; see
            # app.adapters.postgres.retrieval_repositories's module
            # docstring).
            config, run, results, evidence_bundle = _build_aggregate(
                dataset_snapshot_id=dataset_snapshot_id,
                scenario_id=scenario_id,
                chunk=chunk,
                checksum_override="f" * 64,
            )
            await bundle.retrieval_configurations.add(config)
            await bundle.retrieval_runs.add_complete_aggregate(run, results, evidence_bundle)

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(RecordNotFoundError):
            await bundle.retrieval_runs.get(run.retrieval_run_id)
        assert await bundle.retrieval_results.list_for_run(run.retrieval_run_id) == []
        with pytest.raises(RecordNotFoundError):
            await bundle.evidence_bundles.get(evidence_bundle.bundle_id)


async def test_partial_failure_after_run_write_rolls_back_everything(
    migrated_database: MigratedDatabase,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()

    with pytest.raises(_DeliberateFailure):
        async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            chunk = await _seed_corpus(
                bundle, dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id
            )
            config, run, results, evidence_bundle = _build_aggregate(
                dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id, chunk=chunk
            )
            await bundle.retrieval_configurations.add(config)
            # add_complete_aggregate itself succeeds completely here (it is
            # atomic-or-nothing internally -- see module docstring) -- but
            # something LATER in this same logical transaction then fails,
            # simulating e.g. a subsequent step in a larger use case this
            # repository call is embedded in.
            await bundle.retrieval_runs.add_complete_aggregate(run, results, evidence_bundle)
            raise _DeliberateFailure(
                "simulated failure after add_complete_aggregate already succeeded"
            )

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        # Proves the unit-of-work's OWN transaction boundary, not
        # add_complete_aggregate's internal atomicity, rolled everything
        # back: the run/results/bundle writes had already fully succeeded
        # inside add_complete_aggregate by the time _DeliberateFailure was
        # raised, yet none of them survived the enclosing rollback.
        with pytest.raises(RecordNotFoundError):
            await bundle.retrieval_runs.get(run.retrieval_run_id)
        assert await bundle.retrieval_results.list_for_run(run.retrieval_run_id) == []
        with pytest.raises(RecordNotFoundError):
            await bundle.evidence_bundles.get(evidence_bundle.bundle_id)


# --- reordered/corrupted-result detection against real Postgres -------------
#
# NOT duplicated here: `tests/contract/test_retrieval_run_repositories.py`'s
# `test_reordered_persisted_results_are_detected_on_load`,
# `test_missing_persisted_result_is_detected_on_load`,
# `test_extra_persisted_result_is_detected_on_load`, and
# `test_corrupted_persisted_result_data_is_detected_on_load` already run
# against a REAL Postgres session for every parametrization of the
# `retrieval_bundle` fixture that includes `id="postgres"`
# (`tests/contract/conftest.py`'s `retrieval_bundle_factory`, `postgres`
# branch, backed by `_build_pooled_postgres_retrieval_bundle` over a real,
# Testcontainers-provisioned database) -- each of those four tests issues a
# raw `sqlalchemy.update`/`delete`/`insert` directly against the
# `retrieval_results` table via `PostgresEvidenceBundleRepository._session`
# whenever `isinstance(repo, PostgresEvidenceBundleRepository)`, then
# asserts `ChecksumIntegrityError` on the next real Postgres `get`/
# `get_for_run`. This is a genuine real-transaction exercise, not merely
# schema-shape or in-memory coverage, so writing an equivalent test here
# would be pure duplication -- see this dispatch's report for confirmation.
