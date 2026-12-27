"""Real-subprocess stdio E2E for a POPULATED ``get_review_packet`` against a
real, migrated Postgres (Phase 13 Task 13D.2; ADR-0020 D1, D3, D12, D19).

Launches the REAL ``python -m scripts.run_mcp_server`` subprocess with
``REPOSITORY_BACKEND=postgres`` and ``DATABASE_URL`` pointed at this test's
own Testcontainers database (``migrated_database``), and drives it over
real stdio JSON-RPC via the installed SDK client (``run_stdio_session``,
``tests/mcp/conftest.py`` -- same Windows-safe teardown as every other
Phase 13 stdio test).

Seeding reuses the existing synthetic patterns exactly as
``tests/db/test_mcp_get_review_packet.py`` does
(``tests.db.test_claims_atomicity``'s ``_seed_valid_chain``/
``_packet_aggregate`` plus a ``make_human_review`` disposition) -- no
production seeding hook exists or is added. The one difference is the
review's rationale: a synthetic, ``SafeText``-valid string carrying quotes,
backslashes, newlines/tabs, non-ASCII Unicode, and emoji, which must
round-trip byte-for-byte through the real process boundary without
corrupting the line-delimited JSON-RPC framing.

The nested packet received over stdio must equal what the in-process
production dispatch returns for the same database state.

**Disclosed residual limitation:** ``analyst_output``/
``verification_result`` are ``None`` (``not_generated``) here -- the
existing seed helpers do not build an analyst narrative for this chain,
and no production hook is added solely to populate it. Analyst-output
nesting parity is covered in-process by
``tests/unit/mcp/test_get_review_packet.py``.

Follows the existing repository convention for Docker: when Docker is
unreachable the session-scoped Testcontainers fixture skips.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit

from mcp.client.session import ClientSession

from app.adapters.postgres.retrieval_unit_of_work import RetrievalPostgresUnitOfWork
from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.mcp.server import McpRuntime, _dispatch_tool_call
from tests.db.conftest import MigratedDatabase
from tests.db.test_claims_atomicity import _packet_aggregate, _seed_valid_chain
from tests.mcp.conftest import assert_operational_stderr, result_text, run_stdio_session
from tests.unit.schemas.factories import SAMPLE_TIME, make_human_review

_ROUND_TRIP_RATIONALE = (
    "Synthetic rationale with \"double quotes\", 'single quotes', a backslash \\ and "
    "a Windows-style C:\\synthetic\\path, an escaped-looking \\n literal,\n"
    'a real newline,\ta tab, JSON-looking {"k": [1, 2]} text, '
    "Unicode caf\u00e9 na\u00efve \u03a9\u03bc\u03ad\u03b3\u03b1 \u65e5\u672c\u8a9e, "
    "and emoji \U0001f9ea\u2705\U0001f6f0\ufe0f."
)


def _postgres_runtime(migrated_database: MigratedDatabase) -> McpRuntime:
    return McpRuntime(
        backend="postgres",
        memory_bundle=None,
        engine=migrated_database.engine,
        session_factory=migrated_database.session_factory,
    )


async def test_populated_review_packet_round_trips_over_real_stdio_against_postgres(
    migrated_database: MigratedDatabase,
) -> None:
    chain = await _seed_valid_chain(migrated_database)
    packet, claims, citations, links = _packet_aggregate(chain)
    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        await bundle.human_review_packets.add(packet, claims, citations, links)
    review = make_human_review(
        assessment_id=chain.assessment_id,
        reviewed_at=SAMPLE_TIME,
        rationale=_ROUND_TRIP_RATIONALE,
        reviewed_packet_id=packet.packet_id,
    )
    async with PostgresUnitOfWork(migrated_database.session_factory) as base_bundle:
        await base_bundle.reviews.add(review)

    assessment_id = str(chain.assessment_id)
    expected = await _dispatch_tool_call(
        _postgres_runtime(migrated_database), "get_review_packet", {"assessment_id": assessment_id}
    )
    assert expected.is_error is False

    async def _body(session: ClientSession) -> dict[str, Any]:
        return {
            "readiness": await session.call_tool("get_system_readiness", {}),
            "packet": await session.call_tool(
                "get_review_packet", {"assessment_id": assessment_id}
            ),
            "disposition": await session.call_tool(
                "get_human_review_disposition", {"assessment_id": assessment_id}
            ),
            # Still synchronized after the rich, multi-line-content responses.
            "readiness_after": await session.call_tool("get_system_readiness", {}),
        }

    database_url = migrated_database.database.url
    outcome = await run_stdio_session(
        {"REPOSITORY_BACKEND": "postgres", "DATABASE_URL": database_url}, _body
    )
    results = outcome.value

    assert results["readiness"].structured_content == {"status": "ready"}
    packet_result = results["packet"]
    assert packet_result.is_error is False
    body = packet_result.structured_content
    assert isinstance(body, dict)

    # Populated nested packet reached the client intact.
    assert body["packet_id"] == str(packet.packet_id)
    assert body["assessment_id"] == assessment_id
    assert [claim["claim_id"] for claim in body["claims"]] == [str(claims[0].claim_id)]
    assert [item["citation_id"] for item in body["citations"]] == [str(citations[0].citation_id)]
    assert [link["link_id"] for link in body["links"]] == [str(links[0].link_id)]
    assert body["claims"][0]["provenance"]
    current = body["current_human_review"]
    assert current["review_id"] == str(review.review_id)
    assert current["reviewed_packet_id"] == str(packet.packet_id)
    # Disclosed residual limitation: no analyst narrative in this fixture.
    assert body["analyst_output"] is None
    assert body["verification_result"] is None
    assert body["analyst_composition_availability"] == "not_generated"

    # Exact text round trip, and identical to in-process dispatch.
    assert current["rationale"] == _ROUND_TRIP_RATIONALE
    assert body == expected.structured_content
    assert json.loads(result_text(packet_result)) == body
    disposition = results["disposition"].structured_content
    assert isinstance(disposition, dict)
    assert [item["rationale"] for item in disposition["items"]] == [_ROUND_TRIP_RATIONALE]
    assert results["readiness_after"].structured_content == {"status": "ready"}

    assert outcome.process_count == 1
    assert outcome.returncode == 0
    password = urlsplit(database_url).password
    assert password
    assert_operational_stderr(
        outcome.stderr_text,
        expected_tool_calls=4,
        forbidden=(
            password,
            database_url,
            f":{password}@",
            assessment_id,
            "Synthetic rationale",
            "reviewer_id",
        ),
    )
