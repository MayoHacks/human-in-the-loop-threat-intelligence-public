"""Repository-contract tests for the three Task 5A-2A evidence-corpus
repositories (ADR-0013).

Written against the ``retrieval_bundle`` fixture (never a concrete adapter
class directly), mirroring ``test_evaluation_repositories.py``'s shape:
add/get round-trips, ``RecordNotFoundError``/``DuplicateIdentifierError``/
``ChecksumIntegrityError`` on the documented error paths, the documented
total order every ``list_for_corpus``/``list_for_document`` call must
produce, and returned-object isolation from the underlying store.

``evidence_documents.evidence_corpus_id`` and
``evidence_chunks.evidence_corpus_id``/``evidence_document_id`` are real
foreign keys (see ``app.db.evidence_corpus_models``'s module docstring), so
every document test below seeds a real parent ``EvidenceCorpusManifest``
first via the local ``_seed_manifest`` helper, and every chunk test seeds a
real parent manifest + document via ``_seed_document`` -- this matches how
these tables are always populated in practice (a ``RegisterEvidenceCorpus``
service call that already holds the real, in-hand parent objects) and keeps
the same test shape working uniformly against both the in-memory and
Postgres adapters.

Every document/chunk built below passes an explicit,
``recompute_content_checksum``-derived ``content_checksum`` via the local
``_document``/``_chunk`` helpers -- the factories' own default
(``"deadbeef"``) does not match their default ``content`` string's real
hash (see ``tests/unit/schemas/factories.py``'s Task 5A-1 note on this), so
a genuinely valid record must have this explicitly recomputed. A
deliberately wrong checksum is only ever constructed explicitly, via the
same helpers' ``content_checksum`` override, in the checksum-mismatch tests
below.

**Load-time corruption tests** reach into each adapter's private storage
directly, per this task's brief: for
``InMemoryEvidenceDocumentRepository``/``InMemoryEvidenceChunkRepository``
this mutates the private ``_documents``/``_chunks`` dict entry in place;
for the Postgres adapters this issues a raw SQL ``UPDATE`` against the
adapter's own shared ``_session`` -- both simulate storage corrupting a
row's ``content`` out from under its ``content_checksum`` after a
successful write, which ``get``/``list_for_corpus``/``list_for_document``
must all detect on load rather than silently returning invalid data.
"""

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import update

from app.adapters.memory_retrieval import (
    InMemoryEvidenceChunkRepository,
    InMemoryEvidenceDocumentRepository,
)
from app.adapters.postgres.retrieval_mappers import recompute_content_checksum
from app.adapters.postgres.retrieval_repositories import (
    PostgresEvidenceChunkRepository,
    PostgresEvidenceDocumentRepository,
)
from app.db.evidence_corpus_models import evidence_chunks, evidence_documents
from app.repositories.errors import (
    ChecksumIntegrityError,
    DuplicateIdentifierError,
    RecordNotFoundError,
)
from app.repositories.retrieval_bundle import RetrievalRepositoryBundle
from app.schemas.evidence_corpus import EvidenceChunk, EvidenceCorpusManifest, EvidenceDocument
from tests.unit.schemas.factories import (
    SAMPLE_TIME,
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
)

_DEFAULT_DOCUMENT_CONTENT = "Fixture evidence-document content describing a fictional scenario."
_DEFAULT_CHUNK_CONTENT = "Fixture chunk content."


def _document(*, content: str = _DEFAULT_DOCUMENT_CONTENT, **overrides: Any) -> EvidenceDocument:
    """Builds a document via ``make_evidence_document``, defaulting
    ``content_checksum`` to the real recomputed hash of ``content`` unless
    the caller explicitly overrides it (for the deliberate-mismatch tests)."""
    if "content_checksum" not in overrides:
        overrides["content_checksum"] = recompute_content_checksum(content)
    return make_evidence_document(content=content, **overrides)


def _chunk(*, content: str = _DEFAULT_CHUNK_CONTENT, **overrides: Any) -> EvidenceChunk:
    """Builds a chunk via ``make_evidence_chunk``, same checksum-defaulting
    convention as ``_document`` above."""
    if "content_checksum" not in overrides:
        overrides["content_checksum"] = recompute_content_checksum(content)
    return make_evidence_chunk(content=content, **overrides)


async def _seed_manifest(
    bundle: RetrievalRepositoryBundle, **overrides: Any
) -> EvidenceCorpusManifest:
    manifest = make_evidence_corpus_manifest(**overrides)
    await bundle.evidence_corpus_manifests.add(manifest)
    return manifest


async def _seed_document(
    bundle: RetrievalRepositoryBundle,
    *,
    evidence_corpus_id: UUID | None = None,
    **overrides: Any,
) -> EvidenceDocument:
    """Seeds one real parent manifest (unless ``evidence_corpus_id`` is
    supplied, meaning the caller already seeded one) and one valid document
    belonging to it."""
    if evidence_corpus_id is None:
        manifest = await _seed_manifest(bundle)
        evidence_corpus_id = manifest.manifest_id
    document = _document(evidence_corpus_id=evidence_corpus_id, **overrides)
    await bundle.evidence_documents.add_many([document])
    return document


# --- evidence_corpus_manifests ---------------------------------------------


async def test_evidence_corpus_manifests_add_then_get_round_trips(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = make_evidence_corpus_manifest()

    await retrieval_bundle.evidence_corpus_manifests.add(manifest)
    fetched = await retrieval_bundle.evidence_corpus_manifests.get(manifest.manifest_id)

    assert fetched == manifest
    assert fetched.provenance == manifest.provenance


async def test_evidence_corpus_manifests_get_missing_raises_record_not_found(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_corpus_manifests.get(uuid4())


async def test_evidence_corpus_manifests_add_duplicate_raises_duplicate_identifier(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)

    duplicate = make_evidence_corpus_manifest(manifest_id=manifest.manifest_id)
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.evidence_corpus_manifests.add(duplicate)


async def test_evidence_corpus_manifests_get_returns_a_copy_isolated_from_the_store(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)

    fetched = await retrieval_bundle.evidence_corpus_manifests.get(manifest.manifest_id)
    fetched.scenario_ids.append(uuid4())
    fetched.provenance.transformation_chain.append("tampered")

    refetched = await retrieval_bundle.evidence_corpus_manifests.get(manifest.manifest_id)
    assert refetched.scenario_ids == manifest.scenario_ids
    assert refetched.provenance.transformation_chain == manifest.provenance.transformation_chain


# --- evidence_documents ------------------------------------------------------


async def test_evidence_documents_add_many_then_get_round_trips(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    document = _document(evidence_corpus_id=manifest.manifest_id)

    await retrieval_bundle.evidence_documents.add_many([document])
    fetched = await retrieval_bundle.evidence_documents.get(document.evidence_document_id)

    assert fetched == document


async def test_evidence_documents_get_missing_raises_record_not_found(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_documents.get(uuid4())


async def test_evidence_documents_add_many_checksum_mismatch_rejects_whole_batch(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    good_one = _document(evidence_corpus_id=manifest.manifest_id)
    bad = _document(evidence_corpus_id=manifest.manifest_id, content_checksum="deadbeef")
    good_two = _document(evidence_corpus_id=manifest.manifest_id)

    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.evidence_documents.add_many([good_one, bad, good_two])

    # Proves all-or-nothing: neither otherwise-valid document in the same
    # batch was persisted either.
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_documents.get(good_one.evidence_document_id)
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_documents.get(good_two.evidence_document_id)


async def test_evidence_documents_add_many_duplicate_id_within_batch_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    shared_id = uuid4()
    first = _document(evidence_document_id=shared_id, evidence_corpus_id=manifest.manifest_id)
    second = _document(evidence_document_id=shared_id, evidence_corpus_id=manifest.manifest_id)

    # NOTE: this only asserts the raise, not a post-failure requery -- the
    # pooled Postgres contract session is deliberately never committed or
    # rolled back mid-test (see this package's conftest.py docstring), so a
    # genuine server-side IntegrityError leaves that session's transaction
    # aborted and unusable for further reads without an explicit rollback
    # the bundle Protocol has no business exposing. Mirrors
    # ``test_evaluation_repositories.py``'s
    # ``test_metric_results_add_many_duplicate_id_raises_and_inserts_nothing``.
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.evidence_documents.add_many([first, second])


async def test_evidence_documents_add_many_duplicate_against_existing_store_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    existing = await _seed_document(retrieval_bundle, evidence_corpus_id=manifest.manifest_id)

    colliding_batch = [
        _document(
            evidence_document_id=existing.evidence_document_id,
            evidence_corpus_id=manifest.manifest_id,
        ),
        _document(evidence_corpus_id=manifest.manifest_id),
    ]

    # See the matching NOTE on the within-batch duplicate test above for why
    # this stops at the raise rather than requerying the same (pooled,
    # never-committed-mid-test) Postgres session afterward.
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.evidence_documents.add_many(colliding_batch)


async def test_evidence_documents_list_for_corpus_orders_by_timestamp_then_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    early = _document(
        evidence_corpus_id=manifest.manifest_id, document_timestamp=SAMPLE_TIME
    )
    middle = _document(
        evidence_corpus_id=manifest.manifest_id,
        document_timestamp=SAMPLE_TIME + timedelta(days=1),
    )
    late = _document(
        evidence_corpus_id=manifest.manifest_id,
        document_timestamp=SAMPLE_TIME + timedelta(days=2),
    )

    # Insert deliberately out of order.
    await retrieval_bundle.evidence_documents.add_many([late, early, middle])

    fetched = await retrieval_bundle.evidence_documents.list_for_corpus(manifest.manifest_id)

    assert [item.evidence_document_id for item in fetched] == [
        early.evidence_document_id,
        middle.evidence_document_id,
        late.evidence_document_id,
    ]


async def test_evidence_documents_list_for_corpus_unknown_corpus_returns_empty_list(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    assert await retrieval_bundle.evidence_documents.list_for_corpus(uuid4()) == []


async def test_evidence_documents_get_returns_a_copy_isolated_from_the_store(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    document = await _seed_document(
        retrieval_bundle,
        evidence_corpus_id=manifest.manifest_id,
        related_entity_ids=[uuid4()],
    )

    fetched = await retrieval_bundle.evidence_documents.get(document.evidence_document_id)
    fetched.related_entity_ids.append(uuid4())
    fetched.provenance.transformation_chain.append("tampered")

    refetched = await retrieval_bundle.evidence_documents.get(document.evidence_document_id)
    assert refetched.related_entity_ids == document.related_entity_ids
    assert refetched.provenance.transformation_chain == document.provenance.transformation_chain


async def test_evidence_documents_get_detects_load_time_corruption(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    document = await _seed_document(retrieval_bundle, evidence_corpus_id=manifest.manifest_id)

    repo = retrieval_bundle.evidence_documents
    if isinstance(repo, InMemoryEvidenceDocumentRepository):
        stored = repo._documents[document.evidence_document_id]
        repo._documents[document.evidence_document_id] = stored.model_copy(
            update={"content": "corrupted content that no longer matches the stored checksum"}
        )
    elif isinstance(repo, PostgresEvidenceDocumentRepository):
        await repo._session.execute(
            update(evidence_documents)
            .where(evidence_documents.c.evidence_document_id == document.evidence_document_id)
            .values(content="corrupted content that no longer matches the stored checksum")
        )
    else:  # pragma: no cover - defensive; every parametrized adapter is one of the above.
        pytest.fail(f"Unrecognized EvidenceDocumentRepository adapter: {type(repo)!r}")

    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.evidence_documents.get(document.evidence_document_id)


# --- evidence_chunks ---------------------------------------------------------


async def test_evidence_chunks_add_many_then_get_round_trips(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    document = await _seed_document(retrieval_bundle, evidence_corpus_id=manifest.manifest_id)
    chunk = _chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
    )

    await retrieval_bundle.evidence_chunks.add_many([chunk])
    fetched = await retrieval_bundle.evidence_chunks.get(chunk.evidence_chunk_id)

    assert fetched == chunk


async def test_evidence_chunks_get_missing_raises_record_not_found(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_chunks.get(uuid4())


async def test_evidence_chunks_add_many_checksum_mismatch_rejects_whole_batch(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    document = await _seed_document(retrieval_bundle, evidence_corpus_id=manifest.manifest_id)
    good_one = _chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        chunk_index=0,
    )
    bad = _chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        chunk_index=1,
        content_checksum="deadbeef",
    )
    good_two = _chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        chunk_index=2,
    )

    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.evidence_chunks.add_many([good_one, bad, good_two])

    # Proves all-or-nothing: neither otherwise-valid chunk in the same batch
    # was persisted either.
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_chunks.get(good_one.evidence_chunk_id)
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.evidence_chunks.get(good_two.evidence_chunk_id)


async def test_evidence_chunks_add_many_duplicate_id_within_batch_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    document = await _seed_document(retrieval_bundle, evidence_corpus_id=manifest.manifest_id)
    shared_id = uuid4()
    first = _chunk(
        evidence_chunk_id=shared_id,
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        chunk_index=0,
    )
    second = _chunk(
        evidence_chunk_id=shared_id,
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        chunk_index=1,
    )

    # See the equivalent NOTE on the evidence_documents duplicate-batch test
    # above for why this stops at the raise rather than requerying the same
    # (pooled, never-committed-mid-test) Postgres session afterward.
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.evidence_chunks.add_many([first, second])


async def test_evidence_chunks_add_many_duplicate_against_existing_store_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    document = await _seed_document(retrieval_bundle, evidence_corpus_id=manifest.manifest_id)
    existing = _chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        chunk_index=0,
    )
    await retrieval_bundle.evidence_chunks.add_many([existing])

    colliding_batch = [
        _chunk(
            evidence_chunk_id=existing.evidence_chunk_id,
            evidence_document_id=document.evidence_document_id,
            evidence_corpus_id=manifest.manifest_id,
            chunk_index=1,
        ),
        _chunk(
            evidence_document_id=document.evidence_document_id,
            evidence_corpus_id=manifest.manifest_id,
            chunk_index=2,
        ),
    ]

    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.evidence_chunks.add_many(colliding_batch)


async def test_evidence_chunks_list_for_document_orders_by_chunk_index(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    document = await _seed_document(retrieval_bundle, evidence_corpus_id=manifest.manifest_id)
    first = _chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        chunk_index=0,
    )
    second = _chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        chunk_index=1,
    )
    third = _chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        chunk_index=2,
    )

    # Insert deliberately out of order.
    await retrieval_bundle.evidence_chunks.add_many([third, first, second])

    fetched = await retrieval_bundle.evidence_chunks.list_for_document(
        document.evidence_document_id
    )

    assert [item.evidence_chunk_id for item in fetched] == [
        first.evidence_chunk_id,
        second.evidence_chunk_id,
        third.evidence_chunk_id,
    ]


async def test_evidence_chunks_list_for_document_unknown_document_returns_empty_list(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    assert await retrieval_bundle.evidence_chunks.list_for_document(uuid4()) == []


async def test_evidence_chunks_get_returns_a_copy_isolated_from_the_store(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    document = await _seed_document(retrieval_bundle, evidence_corpus_id=manifest.manifest_id)
    chunk = _chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        chunk_index=0,
    )
    await retrieval_bundle.evidence_chunks.add_many([chunk])

    fetched = await retrieval_bundle.evidence_chunks.get(chunk.evidence_chunk_id)
    fetched.provenance.transformation_chain.append("tampered")

    refetched = await retrieval_bundle.evidence_chunks.get(chunk.evidence_chunk_id)
    assert refetched.provenance.transformation_chain == chunk.provenance.transformation_chain


async def test_evidence_chunks_get_detects_load_time_corruption(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    manifest = await _seed_manifest(retrieval_bundle)
    document = await _seed_document(retrieval_bundle, evidence_corpus_id=manifest.manifest_id)
    chunk = _chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        chunk_index=0,
    )
    await retrieval_bundle.evidence_chunks.add_many([chunk])

    repo = retrieval_bundle.evidence_chunks
    if isinstance(repo, InMemoryEvidenceChunkRepository):
        stored = repo._chunks[chunk.evidence_chunk_id]
        repo._chunks[chunk.evidence_chunk_id] = stored.model_copy(
            update={"content": "corrupted content that no longer matches the stored checksum"}
        )
    elif isinstance(repo, PostgresEvidenceChunkRepository):
        await repo._session.execute(
            update(evidence_chunks)
            .where(evidence_chunks.c.evidence_chunk_id == chunk.evidence_chunk_id)
            .values(content="corrupted content that no longer matches the stored checksum")
        )
    else:  # pragma: no cover - defensive; every parametrized adapter is one of the above.
        pytest.fail(f"Unrecognized EvidenceChunkRepository adapter: {type(repo)!r}")

    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.evidence_chunks.get(chunk.evidence_chunk_id)
