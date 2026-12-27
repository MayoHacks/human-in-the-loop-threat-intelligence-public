"""Repository-contract tests for ``EvidenceChunkRepository.list_candidates``
(ADR-0013, Task 5A-3, plan section AA Blocker 5 remediation).

Written against the ``retrieval_bundle`` fixture (in-memory + Postgres),
mirroring ``test_retrieval_run_repositories.py``'s conventions.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.adapters.memory_retrieval import InMemoryEvidenceChunkRepository
from app.adapters.postgres.retrieval_mappers import recompute_content_checksum
from app.adapters.postgres.retrieval_repositories import PostgresEvidenceChunkRepository
from app.db.evidence_corpus_models import evidence_chunks
from app.repositories.errors import ChecksumIntegrityError
from app.repositories.retrieval_bundle import RetrievalRepositoryBundle
from app.schemas.enums import EvidenceDocumentType, FictionalSourceCategory
from app.schemas.evidence_corpus import EvidenceChunk
from app.schemas.retrieval import RetrievalFilterSpecification
from tests.unit.schemas.factories import (
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
)

_BASE_TIME = datetime(2026, 1, 1, tzinfo=UTC)


async def _seed_chunk(
    retrieval_bundle: RetrievalRepositoryBundle,
    *,
    dataset_snapshot_id: UUID,
    scenario_id: UUID,
    source_category: FictionalSourceCategory,
    document_timestamp: datetime,
    content: str,
) -> EvidenceChunk:
    manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=dataset_snapshot_id, scenario_ids=[scenario_id]
    )
    await retrieval_bundle.evidence_corpus_manifests.add(manifest)

    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        document_type=EvidenceDocumentType.OBSERVATION_REPORT,
        source_category=source_category,
        document_timestamp=document_timestamp,
        content=f"{content} document body.",
        content_checksum=recompute_content_checksum(f"{content} document body."),
    )
    await retrieval_bundle.evidence_documents.add_many([document])

    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=source_category,
        document_timestamp=document_timestamp,
        content=content,
        content_checksum=recompute_content_checksum(content),
    )
    await retrieval_bundle.evidence_chunks.add_many([chunk])
    return chunk


async def test_list_candidates_filters_by_dataset_snapshot_and_scenario(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    other_scenario_id = uuid4()
    chunk_in = await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        document_timestamp=_BASE_TIME,
        content="convoy sighted near bridge",
    )
    await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=other_scenario_id,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        document_timestamp=_BASE_TIME,
        content="unrelated content for another scenario",
    )

    results = await retrieval_bundle.evidence_chunks.list_candidates(
        dataset_snapshot_id, scenario_id, RetrievalFilterSpecification()
    )

    assert [chunk.evidence_chunk_id for chunk in results] == [chunk_in.evidence_chunk_id]


async def test_list_candidates_applies_source_category_filter(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    matching = await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        document_timestamp=_BASE_TIME,
        content="sensor network report content",
    )
    await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=FictionalSourceCategory.LIAISON_REPORTING,
        document_timestamp=_BASE_TIME,
        content="liaison reporting content",
    )

    filter_spec = RetrievalFilterSpecification(
        allowed_source_categories=[FictionalSourceCategory.FIELD_SENSOR_NETWORK]
    )
    results = await retrieval_bundle.evidence_chunks.list_candidates(
        dataset_snapshot_id, scenario_id, filter_spec
    )

    assert [chunk.evidence_chunk_id for chunk in results] == [matching.evidence_chunk_id]


async def test_list_candidates_applies_timestamp_range_filter(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    in_range = await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        document_timestamp=_BASE_TIME + timedelta(days=5),
        content="in range content",
    )
    await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        document_timestamp=_BASE_TIME + timedelta(days=100),
        content="out of range content",
    )

    filter_spec = RetrievalFilterSpecification(
        timestamp_range_start=_BASE_TIME,
        timestamp_range_end=_BASE_TIME + timedelta(days=10),
    )
    results = await retrieval_bundle.evidence_chunks.list_candidates(
        dataset_snapshot_id, scenario_id, filter_spec
    )

    assert [chunk.evidence_chunk_id for chunk in results] == [in_range.evidence_chunk_id]


async def test_list_candidates_combines_source_category_and_timestamp_filters(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    matching = await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        document_timestamp=_BASE_TIME + timedelta(days=5),
        content="matching combined content",
    )
    await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        document_timestamp=_BASE_TIME + timedelta(days=100),
        content="wrong timestamp content",
    )
    await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=FictionalSourceCategory.LIAISON_REPORTING,
        document_timestamp=_BASE_TIME + timedelta(days=5),
        content="wrong source category content",
    )

    filter_spec = RetrievalFilterSpecification(
        allowed_source_categories=[FictionalSourceCategory.FIELD_SENSOR_NETWORK],
        timestamp_range_start=_BASE_TIME,
        timestamp_range_end=_BASE_TIME + timedelta(days=10),
    )
    results = await retrieval_bundle.evidence_chunks.list_candidates(
        dataset_snapshot_id, scenario_id, filter_spec
    )

    assert [chunk.evidence_chunk_id for chunk in results] == [matching.evidence_chunk_id]


async def test_list_candidates_does_not_apply_document_type_filter(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """``document_type_filter`` has no corresponding column on
    ``EvidenceChunk`` -- ``list_candidates`` must ignore it entirely (plan
    section AA Blocker 5's ``document_type_filter`` scope decision)."""
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    chunk = await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        document_timestamp=_BASE_TIME,
        content="content unaffected by document type filter",
    )

    filter_spec = RetrievalFilterSpecification(
        document_type_filter=[EvidenceDocumentType.CONTEXTUAL_NOTE]
    )
    results = await retrieval_bundle.evidence_chunks.list_candidates(
        dataset_snapshot_id, scenario_id, filter_spec
    )

    assert [c.evidence_chunk_id for c in results] == [chunk.evidence_chunk_id]


async def test_list_candidates_empty_filtered_corpus_returns_empty_list_never_raises(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    results = await retrieval_bundle.evidence_chunks.list_candidates(
        uuid4(), uuid4(), RetrievalFilterSpecification()
    )
    assert results == []


async def test_list_candidates_returns_the_full_filtered_set_with_no_implicit_row_cap(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    chunk_count = 25
    for index in range(chunk_count):
        await _seed_chunk(
            retrieval_bundle,
            dataset_snapshot_id=dataset_snapshot_id,
            scenario_id=scenario_id,
            source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
            document_timestamp=_BASE_TIME + timedelta(days=index),
            content=f"content number {index}",
        )

    results = await retrieval_bundle.evidence_chunks.list_candidates(
        dataset_snapshot_id, scenario_id, RetrievalFilterSpecification()
    )

    assert len(results) == chunk_count


async def test_list_candidates_orders_by_document_timestamp_then_chunk_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    later = await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        document_timestamp=_BASE_TIME + timedelta(days=5),
        content="later content",
    )
    earlier = await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        document_timestamp=_BASE_TIME,
        content="earlier content",
    )

    results = await retrieval_bundle.evidence_chunks.list_candidates(
        dataset_snapshot_id, scenario_id, RetrievalFilterSpecification()
    )

    assert [chunk.evidence_chunk_id for chunk in results] == [
        earlier.evidence_chunk_id,
        later.evidence_chunk_id,
    ]


def _corruption_target(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> InMemoryEvidenceChunkRepository | PostgresEvidenceChunkRepository:
    repo = retrieval_bundle.evidence_chunks
    if isinstance(repo, InMemoryEvidenceChunkRepository | PostgresEvidenceChunkRepository):
        return repo
    pytest.fail(f"Unrecognized adapter: {type(repo)!r}")  # pragma: no cover


async def test_list_candidates_detects_load_time_content_corruption(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    chunk = await _seed_chunk(
        retrieval_bundle,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        source_category=FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        document_timestamp=_BASE_TIME,
        content="content that will be corrupted",
    )

    repo = _corruption_target(retrieval_bundle)
    if isinstance(repo, InMemoryEvidenceChunkRepository):
        stored = repo._chunks[chunk.evidence_chunk_id]
        repo._chunks[chunk.evidence_chunk_id] = stored.model_copy(
            update={"content": "tampered content"}
        )
    else:
        from sqlalchemy import update

        await repo._session.execute(
            update(evidence_chunks)
            .where(evidence_chunks.c.evidence_chunk_id == chunk.evidence_chunk_id)
            .values(content="tampered content")
        )

    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.evidence_chunks.list_candidates(
            dataset_snapshot_id, scenario_id, RetrievalFilterSpecification()
        )
