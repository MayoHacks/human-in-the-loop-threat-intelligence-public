"""REQUIRED Postgres regression for the MCP ``get_review_packet`` tool's
three-composition-context lifetime behavior (Phase 13 Task 13C; ADR-0020
the Task 13C implementation brief).

Pulled forward from Task 13D because memory adapters cannot expose a
premature-session-closure defect: this test exercises the ACTUAL MCP
``get_review_packet`` path (``app.mcp.server._dispatch_tool_call`` ->
``app.mcp.server._open_get_review_packet_service`` ->
``app.mcp.tools.get_review_packet``) against a real, migrated Postgres
database, proving that the three required composition contexts
(``PostgresUnitOfWork``, ``RetrievalPostgresUnitOfWork``,
``AnalystPostgresUnitOfWork``, all sharing the SAME session factory) stay
valid and usable for BOTH sequential service calls
(``execute_for_assessment`` then ``get_current_review``) inside one
``get_review_packet`` invocation -- not merely that each individual
repository call succeeds in isolation.

Does NOT complete Task 13D's full DB/E2E obligations (ADR-0020 D19) --
this is a single, targeted regression over the one defect class memory
adapters cannot surface (repository/session usability across the two
sequential calls), reusing this repository's existing seeding
conventions:

- ``tests.db.test_claims_atomicity``'s ``_seed_valid_chain``/
  ``_packet_aggregate`` (parent-chain seeding and a valid, checksummed
  ``HumanReviewPacket`` aggregate).
- ``tests.unit.services.test_review_packet_service``'s
  ``make_human_review`` seeding pattern for the current disposition.
"""

from uuid import uuid4

from app.adapters.postgres.retrieval_unit_of_work import RetrievalPostgresUnitOfWork
from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.mcp.server import McpRuntime, _dispatch_tool_call
from tests.db.conftest import MigratedDatabase
from tests.db.test_claims_atomicity import _packet_aggregate, _seed_valid_chain
from tests.unit.schemas.factories import SAMPLE_TIME, make_human_review


def _postgres_runtime(migrated_database: MigratedDatabase) -> McpRuntime:
    return McpRuntime(
        backend="postgres",
        memory_bundle=None,
        engine=migrated_database.engine,
        session_factory=migrated_database.session_factory,
    )


async def test_get_review_packet_succeeds_against_real_postgres_three_bundle_composition(
    migrated_database: MigratedDatabase,
) -> None:
    chain = await _seed_valid_chain(migrated_database)
    packet, claims, citations, links = _packet_aggregate(chain)

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.human_review_packets.add(packet, claims, citations, links)

    review = make_human_review(assessment_id=chain.assessment_id, reviewed_at=SAMPLE_TIME)
    async with PostgresUnitOfWork(migrated_database.session_factory) as base_bundle:
        await base_bundle.reviews.add(review)

    runtime = _postgres_runtime(migrated_database)

    result = await _dispatch_tool_call(
        runtime, "get_review_packet", {"assessment_id": str(chain.assessment_id)}
    )

    assert result.is_error is False
    assert isinstance(result.structured_content, dict)
    body = result.structured_content

    # execute_for_assessment's packet/claim data resolved correctly.
    assert body["packet_id"] == str(packet.packet_id)
    assert body["assessment_id"] == str(chain.assessment_id)
    assert len(body["claims"]) == 1
    assert body["claims"][0]["claim_id"] == str(claims[0].claim_id)
    assert len(body["citations"]) == 1
    assert body["citations"][0]["citation_id"] == str(citations[0].citation_id)
    assert len(body["links"]) == 1

    # get_current_review's data, resolved via the SAME base-bundle session
    # factory the packet/claims read above already used, sequentially,
    # inside the same _open_get_review_packet_service composition.
    assert body["current_human_review"] is not None
    assert body["current_human_review"]["review_id"] == str(review.review_id)
    assert body["current_human_review"]["decision"] == review.decision.value

    # No analyst narrative was ever generated for this packet.
    assert body["analyst_output"] is None
    assert body["verification_result"] is None
    assert body["analyst_composition_availability"] == "not_generated"


async def test_get_review_packet_returns_record_not_found_for_an_unbuilt_packet(
    migrated_database: MigratedDatabase,
) -> None:
    """A genuinely missing packet still maps to the bounded
    ``record_not_found`` code through the real three-bundle composition
    path -- never a raw exception, never an unbounded hang."""
    runtime = _postgres_runtime(migrated_database)

    result = await _dispatch_tool_call(
        runtime, "get_review_packet", {"assessment_id": str(uuid4())}
    )

    assert result.is_error is True
    assert "record_not_found" in result.content[0].text  # type: ignore[union-attr]
