"""Schema-shape verification for the Task 5A-4B claim/citation/human-
review-packet tables (ADR-0013).

``tests/db/test_migrations.py`` already exercises the
``b3f7c9d1e2a4_claims_tables`` migration transitively (Alembic head
includes it; downgrade to base drops it) -- this module does not duplicate
that generic upgrade/downgrade regression test. Instead it verifies, against
a real migrated database, the *specific* column/foreign-key/index/check-
constraint shape ``app.db.claims_models`` documents, and that a foreign-key
violation is genuinely rejected by Postgres at INSERT time (not just present
in the schema's metadata) for every one of the nine new foreign keys.

Each FK-violation test uses a nested SAVEPOINT (``session.begin_nested()``)
so an expected, caught ``IntegrityError`` rolls back only that one failing
statement -- the shared valid parent chain seeded once per test (via the
real repository ``add``/``add_many``/``add_complete_aggregate`` calls,
mirroring ``tests/contract/conftest.py``'s established seeding convention)
stays intact for the rest of that same test.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.adapters.postgres.repositories import PostgresAssessmentRepository
from app.adapters.postgres.retrieval_mappers import (
    recompute_bundle_checksum,
    recompute_content_checksum,
    recompute_explanation_checksum,
)
from app.adapters.postgres.retrieval_repositories import (
    PostgresEvidenceChunkRepository,
    PostgresEvidenceCorpusManifestRepository,
    PostgresEvidenceDocumentRepository,
    PostgresExplanationRepository,
    PostgresRetrievalConfigurationRepository,
    PostgresRetrievalRunRepository,
)
from app.db.claims_models import (
    citations,
    claim_evidence_links,
    claims,
    human_review_packets,
)
from app.schemas.enums import EvidentiaryStance, ExplanationKind, RuleComponentKind
from app.schemas.explanation import ExplanationPacket, RuleExplanationComponent
from app.schemas.provenance import Provenance
from tests.db.conftest import MigratedDatabase
from tests.unit.schemas.factories import (
    make_assessment,
    make_evidence_bundle,
    make_evidence_chunk,
    make_evidence_corpus_manifest,
    make_evidence_document,
    make_ranked_evidence_item,
    make_retrieval_configuration,
    make_retrieval_run,
)

_EXPECTED_TABLES = {"claims", "citations", "claim_evidence_links", "human_review_packets"}

_FOREIGN_KEY_QUERY = text(
    """
    SELECT ccu.table_name AS foreign_table_name, ccu.column_name AS foreign_column_name
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
      ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
    JOIN information_schema.constraint_column_usage ccu
      ON ccu.constraint_name = tc.constraint_name AND ccu.table_schema = tc.table_schema
    WHERE tc.constraint_type = 'FOREIGN KEY'
      AND tc.table_schema = 'public'
      AND tc.table_name = :table_name
      AND kcu.column_name = :column_name
    """
)

_TIME = datetime(2026, 1, 1, tzinfo=UTC)


async def _foreign_keys(
    connection: AsyncConnection, table_name: str, column_name: str
) -> list[tuple[str, str]]:
    rows = (
        await connection.execute(
            _FOREIGN_KEY_QUERY, {"table_name": table_name, "column_name": column_name}
        )
    ).all()
    return [(row.foreign_table_name, row.foreign_column_name) for row in rows]


def _provenance() -> Provenance:
    return Provenance(source_system="test", source_id="test-1", retrieved_or_ingested_at=_TIME)


class _SeededChain:
    """Real, valid parent rows for every claims-table foreign key, seeded
    once per test via the real repository classes (never a hand-rolled raw
    row), all within one open, uncommitted transaction."""

    def __init__(
        self,
        *,
        assessment_id: object,
        chunk_id: object,
        document_id: object,
        evidence_bundle_id: object,
        explanation_id: object,
    ) -> None:
        self.assessment_id = assessment_id
        self.chunk_id = chunk_id
        self.document_id = document_id
        self.evidence_bundle_id = evidence_bundle_id
        self.explanation_id = explanation_id


async def _seed_chain(session: AsyncSession) -> _SeededChain:
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()

    manifest = make_evidence_corpus_manifest(
        dataset_snapshot_id=dataset_snapshot_id, scenario_ids=[scenario_id]
    )
    await PostgresEvidenceCorpusManifestRepository(session).add(manifest)

    document = make_evidence_document(
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Fixture claims-migration document content.",
    )
    document = document.model_copy(
        update={"content_checksum": recompute_content_checksum(document.content)}
    )
    await PostgresEvidenceDocumentRepository(session).add_many([document])

    chunk = make_evidence_chunk(
        evidence_document_id=document.evidence_document_id,
        evidence_corpus_id=manifest.manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        content="Fixture claims-migration chunk content.",
    )
    chunk = chunk.model_copy(update={"content_checksum": recompute_content_checksum(chunk.content)})
    await PostgresEvidenceChunkRepository(session).add_many([chunk])

    config = make_retrieval_configuration()
    await PostgresRetrievalConfigurationRepository(session).add(config)

    run = make_retrieval_run(
        retrieval_configuration_id=config.retrieval_configuration_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
    )
    item = make_ranked_evidence_item(
        evidence_chunk_id=chunk.evidence_chunk_id,
        evidence_document_id=document.evidence_document_id,
        rank=0,
        classification=EvidentiaryStance.SUPPORTING,
    )
    bundle = make_evidence_bundle(
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        retrieval_configuration_id=config.retrieval_configuration_id,
        retrieval_run_id=run.retrieval_run_id,
        items=[item],
    )
    bundle = bundle.model_copy(
        update={"checksum": recompute_bundle_checksum(run, [item], bundle)}
    )
    await PostgresRetrievalRunRepository(session).add_complete_aggregate(run, [item], bundle)

    assessment = make_assessment()
    await PostgresAssessmentRepository(session).add(assessment)

    explanation_id = uuid4()
    rule_components = [
        RuleExplanationComponent(
            rule_component_id=uuid4(),
            explanation_id=explanation_id,
            rule_id=kind,
            rule_version="v1",
            stable_order=index,
            triggered=index == 0,
            contribution=0.1 if index == 0 else 0.0,
            supporting_evidence_ids=(),
            description="Fixture rule description." if index == 0 else "Not triggered.",
        )
        for index, kind in enumerate(RuleComponentKind)
    ]
    packet = ExplanationPacket(
        explanation_id=explanation_id,
        schema_version="explanation-packet-v1",
        explanation_kind=ExplanationKind.DETERMINISTIC_RULES,
        explanation_generator_id="test-generator",
        explanation_generator_version="1.0.0",
        assessment_id=assessment.assessment_id,
        retrieval_run_id=run.retrieval_run_id,
        evidence_bundle_id=bundle.bundle_id,
        ruleset_id="deterministic-rules-baseline",
        ruleset_version="v1",
        should_abstain=False,
        provenance=_provenance(),
        created_at=_TIME,
        disclosure="Fixture disclosure.",
        checksum="0" * 64,
    )
    packet = packet.model_copy(
        update={"checksum": recompute_explanation_checksum(packet, [], rule_components)}
    )
    await PostgresExplanationRepository(session).add(packet, [], rule_components)

    return _SeededChain(
        assessment_id=assessment.assessment_id,
        chunk_id=chunk.evidence_chunk_id,
        document_id=document.evidence_document_id,
        evidence_bundle_id=bundle.bundle_id,
        explanation_id=packet.explanation_id,
    )


def _packet_row(chain: _SeededChain, **overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "packet_id": uuid4(),
        "schema_version": "human-review-packet-v1",
        "dataset_snapshot_id": None,
        "scenario_id": None,
        "assessment_id": chain.assessment_id,
        "explanation_id": chain.explanation_id,
        "evidence_bundle_id": chain.evidence_bundle_id,
        "explanation_kind": "deterministic_rules",
        "raw_probability": None,
        "calibrated_probability": None,
        "risk_score": 0.4,
        "risk_tier": "moderate",
        "threshold": None,
        "should_abstain": False,
        "abstention_reason_codes": [],
        "uncertainty_lower": None,
        "uncertainty_upper": None,
        "supporting_evidence_count": 1,
        "contradicting_evidence_count": 0,
        "missing_evidence_indicators": False,
        "baseline_vs_trained_comparison": None,
        "model_version": None,
        "ruleset_version": "v1",
        "provenance": _provenance().model_dump(mode="json"),
        "decision": None,
        "reviewer_id": None,
        "rationale": None,
        "decided_at": None,
        "created_at": _TIME,
        "disclosure": "Fixture disclosure.",
        "checksum": "0" * 64,
    }
    row.update(overrides)
    return row


async def test_all_four_claims_tables_exist(migrated_database: MigratedDatabase) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = ANY(:names)"
                ),
                {"names": list(_EXPECTED_TABLES)},
            )
        ).scalars().all()
    assert set(rows) == _EXPECTED_TABLES


async def test_named_indexes_exist(migrated_database: MigratedDatabase) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' "
                    "AND tablename = ANY(:tables)"
                ),
                {"tables": ["claims", "citations", "claim_evidence_links"]},
            )
        ).scalars().all()
    assert "ix_claims_packet_order" in rows
    assert "ix_citations_packet_order" in rows
    assert "ix_claim_evidence_links_packet_order" in rows


async def test_human_review_packets_checksum_check_constraint_rejects_short_checksum(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        chain = await _seed_chain(session)
        row = _packet_row(chain, checksum="short")
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(human_review_packets).values(**row))
    finally:
        await session.close()


@pytest.mark.parametrize(
    ("table", "column", "expected_target"),
    [
        (human_review_packets, "assessment_id", ("assessments", "assessment_id")),
        (human_review_packets, "explanation_id", ("explanation_runs", "explanation_id")),
        (human_review_packets, "evidence_bundle_id", ("evidence_bundles", "bundle_id")),
        (claims, "packet_id", ("human_review_packets", "packet_id")),
        (citations, "packet_id", ("human_review_packets", "packet_id")),
        (citations, "chunk_id", ("evidence_chunks", "evidence_chunk_id")),
        (claim_evidence_links, "packet_id", ("human_review_packets", "packet_id")),
        (claim_evidence_links, "claim_id", ("claims", "claim_id")),
        (claim_evidence_links, "citation_id", ("citations", "citation_id")),
    ],
)
async def test_expected_foreign_key_target(
    migrated_database: MigratedDatabase,
    table: object,
    column: str,
    expected_target: tuple[str, str],
) -> None:
    async with migrated_database.engine.connect() as connection:
        rows = (
            await connection.execute(
                _FOREIGN_KEY_QUERY,
                {"table_name": table.name, "column_name": column},  # type: ignore[attr-defined]
            )
        ).all()
    assert [(row.foreign_table_name, row.foreign_column_name) for row in rows] == [expected_target]


async def test_human_review_packets_dataset_snapshot_id_has_no_foreign_key(
    migrated_database: MigratedDatabase,
) -> None:
    async with migrated_database.engine.connect() as connection:
        fks = await _foreign_keys(connection, "human_review_packets", "dataset_snapshot_id")
    assert fks == []


async def test_live_fk_violation_human_review_packets_assessment_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        chain = await _seed_chain(session)
        row = _packet_row(chain, assessment_id=uuid4())
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(human_review_packets).values(**row))
    finally:
        await session.close()


async def test_live_fk_violation_human_review_packets_explanation_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        chain = await _seed_chain(session)
        row = _packet_row(chain, explanation_id=uuid4())
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(human_review_packets).values(**row))
    finally:
        await session.close()


async def test_live_fk_violation_human_review_packets_evidence_bundle_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        chain = await _seed_chain(session)
        row = _packet_row(chain, evidence_bundle_id=uuid4())
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(human_review_packets).values(**row))
    finally:
        await session.close()


def _claim_row(packet_id: object, **overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "claim_id": uuid4(),
        "packet_id": packet_id,
        "claim_type": "evidence_support",
        "claim_text": "Fixture claim text.",
        "support_level": "high",
        "supporting_citation_ids": [],
        "contradicting_citation_ids": [],
        "has_sufficient_support": False,
        "insufficient_support_reason": "Fixture reason.",
        "generator_id": "test-generator",
        "generator_version": "v1",
        "provenance": _provenance().model_dump(mode="json"),
        "dataset_snapshot_id": uuid4(),
        "scenario_id": uuid4(),
        "assessment_id": None,
        "stable_order": 0,
    }
    row.update(overrides)
    return row


async def test_live_fk_violation_claims_packet_id(migrated_database: MigratedDatabase) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        await _seed_chain(session)
        row = _claim_row(uuid4())
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(claims).values(**row))
    finally:
        await session.close()


def _citation_row(
    packet_id: object, chunk_id: object, document_id: object, **overrides: object
) -> dict[str, object]:
    row: dict[str, object] = {
        "citation_id": uuid4(),
        "packet_id": packet_id,
        "chunk_id": chunk_id,
        "document_id": document_id,
        "quoted_excerpt": "Fixture excerpt.",
        "source_chunk_checksum": "deadbeef",
        "retrieval_score": 0.5,
        "classification": "supporting",
        "provenance": _provenance().model_dump(mode="json"),
        "created_at": _TIME,
        "stable_order": 0,
    }
    row.update(overrides)
    return row


async def test_live_fk_violation_citations_packet_id(migrated_database: MigratedDatabase) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        chain = await _seed_chain(session)
        row = _citation_row(uuid4(), chain.chunk_id, chain.document_id)
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(citations).values(**row))
    finally:
        await session.close()


async def test_live_fk_violation_citations_chunk_id(migrated_database: MigratedDatabase) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        chain = await _seed_chain(session)
        packet_row = _packet_row(chain)
        await session.execute(insert(human_review_packets).values(**packet_row))
        row = _citation_row(packet_row["packet_id"], uuid4(), chain.document_id)
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(citations).values(**row))
    finally:
        await session.close()


async def test_live_fk_violation_claim_evidence_links_packet_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        chain = await _seed_chain(session)
        packet_row = _packet_row(chain)
        await session.execute(insert(human_review_packets).values(**packet_row))
        claim_row = _claim_row(packet_row["packet_id"])
        await session.execute(insert(claims).values(**claim_row))
        citation_row = _citation_row(packet_row["packet_id"], chain.chunk_id, chain.document_id)
        await session.execute(insert(citations).values(**citation_row))

        link_row = {
            "link_id": uuid4(),
            "packet_id": uuid4(),
            "claim_id": claim_row["claim_id"],
            "citation_id": citation_row["citation_id"],
            "relationship": "supports",
            "link_version": "v1",
            "provenance": _provenance().model_dump(mode="json"),
            "created_at": _TIME,
            "stable_order": 0,
        }
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(claim_evidence_links).values(**link_row))
    finally:
        await session.close()


async def test_live_fk_violation_claim_evidence_links_claim_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        chain = await _seed_chain(session)
        packet_row = _packet_row(chain)
        await session.execute(insert(human_review_packets).values(**packet_row))
        citation_row = _citation_row(packet_row["packet_id"], chain.chunk_id, chain.document_id)
        await session.execute(insert(citations).values(**citation_row))

        link_row = {
            "link_id": uuid4(),
            "packet_id": packet_row["packet_id"],
            "claim_id": uuid4(),
            "citation_id": citation_row["citation_id"],
            "relationship": "supports",
            "link_version": "v1",
            "provenance": _provenance().model_dump(mode="json"),
            "created_at": _TIME,
            "stable_order": 0,
        }
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(claim_evidence_links).values(**link_row))
    finally:
        await session.close()


async def test_live_fk_violation_claim_evidence_links_citation_id(
    migrated_database: MigratedDatabase,
) -> None:
    session = migrated_database.session_factory()
    try:
        await session.begin()
        chain = await _seed_chain(session)
        packet_row = _packet_row(chain)
        await session.execute(insert(human_review_packets).values(**packet_row))
        claim_row = _claim_row(packet_row["packet_id"])
        await session.execute(insert(claims).values(**claim_row))

        link_row = {
            "link_id": uuid4(),
            "packet_id": packet_row["packet_id"],
            "claim_id": claim_row["claim_id"],
            "citation_id": uuid4(),
            "relationship": "supports",
            "link_version": "v1",
            "provenance": _provenance().model_dump(mode="json"),
            "created_at": _TIME,
            "stable_order": 0,
        }
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(insert(claim_evidence_links).values(**link_row))
    finally:
        await session.close()
