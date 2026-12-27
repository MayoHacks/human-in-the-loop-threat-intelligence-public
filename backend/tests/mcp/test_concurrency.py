"""In-process concurrency-isolation tests for the Phase 13 MCP adapter
(Task 13D.2; ADR-0020 D12, D13, D14, D19).

Every race here forces GENUINE overlap with the shared ``Rendezvous``
barrier (``tests/mcp/conftest.py``): each call's first repository read
suspends until every party has arrived, and ``assert_full_overlap()``
proves all parties were simultaneously suspended at the moment of release.
A bare ``asyncio.gather`` over the in-memory repositories would prove
nothing -- their reads never await, so each call would simply run to
completion in turn.

Each concurrent result is then compared against the SAME call re-run in
isolation afterwards (the one-shot barrier passes straight through once
released), so "no contamination" means: byte-for-byte the result the call
would have produced alone.

Postgres-mode isolation uses the REAL production unit-of-work classes and
the REAL ``Postgres*Repository`` classes over a fake session factory
(``FakeSessionFactory``) -- no database.

**Disclosed limitation (not proven here, by design):** Phase 13 does NOT
exercise real PostgreSQL behavior under concurrency -- connection-pool
exhaustion, lock contention, deadlock, or heavy transaction concurrency are
out of scope. There is deliberately no concurrent Testcontainers stress/load
test. What IS proven is that the MCP adapter never shares a session, a unit
of work, or a ``tool_call_id`` across overlapping calls; real-Postgres
coverage of ``get_review_packet`` remains the sequential
``backend/tests/db/test_mcp_get_review_packet.py`` and the real-subprocess
``backend/tests/db/test_mcp_stdio_postgres_e2e.py``.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from typing import Any
from uuid import UUID, uuid4

import mcp_types as types
import pytest
from httpx import ASGITransport, AsyncClient
from mcp.client.session import ClientSession

from app.adapters.memory import build_in_memory_repository_bundle
from app.api.app import create_app
from app.mcp.server import McpRuntime
from app.observability import configure_logging, get_correlation_id, get_logger, log_event
from tests.mcp.conftest import (
    INTERNAL_ERROR_BODY,
    TOOL_COMPLETED_LOG_KEYS,
    VALIDATION_ERROR_BODY,
    FakeDatabase,
    FakeSessionFactory,
    GatedAssessmentRepository,
    GatedMemoryRuntime,
    JsonLogCapture,
    Rendezvous,
    UnitOfWorkTracker,
    assert_uuid4,
    build_fake_postgres_runtime,
    build_gated_memory_runtime,
    call_tool,
    error_body,
    result_text,
    run_with_sdk_client,
)
from tests.unit.mcp.test_get_review_packet import _populated_packet_aggregate
from tests.unit.schemas.factories import make_assessment, make_audit_event, make_human_review

_SECRET_SENTINEL = "SECRET_SENTINEL_CONCURRENCY_7f3a"
_REVIEWER_SENTINEL = "REVIEWER_SENTINEL_CONCURRENCY"
_INERT_SENTINEL = "INERT_SENTINEL_CONCURRENCY_<script>'; --"
_HTTP_CID_SENTINEL = "HTTP_CID_SENTINEL"


# --- seeding helpers -----------------------------------------------------------


async def _seed_assessments(gated: GatedMemoryRuntime, count: int) -> list[UUID]:
    ids: list[UUID] = []
    for index in range(count):
        assessment = make_assessment(narrative=f"Synthetic concurrency narrative {index}.")
        await gated.assessments.add(assessment)
        ids.append(assessment.assessment_id)
    return ids


async def _seed_packet_and_review(gated: GatedMemoryRuntime, index: int) -> UUID:
    assessment_id = uuid4()
    await gated.packets.add(*_populated_packet_aggregate(assessment_id))
    await gated.reviews.add(
        make_human_review(
            assessment_id=assessment_id, rationale=f"Synthetic concurrency rationale {index}."
        )
    )
    return assessment_id


async def _seed_reviews(gated: GatedMemoryRuntime, count: int) -> UUID:
    assessment_id = uuid4()
    for index in range(count):
        await gated.reviews.add(
            make_human_review(
                assessment_id=assessment_id, rationale=f"Synthetic disposition rationale {index}."
            )
        )
    return assessment_id


async def _seed_audit_events(gated: GatedMemoryRuntime, count: int) -> UUID:
    assessment_id = uuid4()
    for index in range(count):
        await gated.audit.append(
            make_audit_event(subject_id=assessment_id, reason=f"Synthetic audit reason {index}.")
        )
    return assessment_id


Call = tuple[str, dict[str, Any]]


async def _run_concurrently(runtime: McpRuntime, calls: list[Call]) -> list[types.CallToolResult]:
    return list(await asyncio.gather(*(call_tool(runtime, name, args) for name, args in calls)))


async def _assert_matches_isolated_rerun(
    runtime: McpRuntime, calls: list[Call], concurrent: list[types.CallToolResult]
) -> None:
    """Re-runs every call alone (the barrier is already open) and requires
    the concurrent result to be identical to the isolated one."""
    for (name, args), concurrent_result in zip(calls, concurrent, strict=True):
        isolated = await call_tool(runtime, name, args)
        assert concurrent_result.is_error == isolated.is_error
        assert concurrent_result.structured_content == isolated.structured_content
        assert result_text(concurrent_result) == result_text(isolated)


# --- 1. get_assessment x8 ----------------------------------------------------------


async def test_eight_overlapping_get_assessment_calls_each_return_only_their_own_record() -> None:
    gated = build_gated_memory_runtime(Rendezvous(8))
    ids = await _seed_assessments(gated, 8)
    calls: list[Call] = [("get_assessment", {"assessment_id": str(item)}) for item in ids]

    results = await _run_concurrently(gated.runtime, calls)

    gated.gate.assert_full_overlap()
    for assessment_id, result in zip(ids, results, strict=True):
        assert result.is_error is False
        assert isinstance(result.structured_content, dict)
        assert result.structured_content["assessment_id"] == str(assessment_id)
        index = ids.index(assessment_id)
        assert result.structured_content["narrative"] == f"Synthetic concurrency narrative {index}."
    await _assert_matches_isolated_rerun(gated.runtime, calls, results)


# --- 2. get_assessment + list_assessments --------------------------------------------


async def test_get_assessment_and_list_assessments_overlap_without_crossover() -> None:
    gated = build_gated_memory_runtime(Rendezvous(2))
    ids = await _seed_assessments(gated, 3)
    calls: list[Call] = [
        ("get_assessment", {"assessment_id": str(ids[1])}),
        ("list_assessments", {"limit": 2}),
    ]

    single, listing = await _run_concurrently(gated.runtime, calls)

    gated.gate.assert_full_overlap()
    assert isinstance(single.structured_content, dict)
    assert single.structured_content["assessment_id"] == str(ids[1])
    assert "items" not in single.structured_content
    assert isinstance(listing.structured_content, dict)
    assert set(listing.structured_content) == {"items"}
    assert len(listing.structured_content["items"]) == 2
    assert "narrative" not in listing.structured_content["items"][0]
    await _assert_matches_isolated_rerun(gated.runtime, calls, [single, listing])


# --- 3./4. get_review_packet + disposition / audit -----------------------------------


async def test_get_review_packet_and_get_human_review_disposition_overlap_without_crossover() -> (
    None
):
    gated = build_gated_memory_runtime(Rendezvous(2))
    packet_assessment = await _seed_packet_and_review(gated, 0)
    disposition_assessment = await _seed_reviews(gated, 2)
    calls: list[Call] = [
        ("get_review_packet", {"assessment_id": str(packet_assessment)}),
        ("get_human_review_disposition", {"assessment_id": str(disposition_assessment)}),
    ]

    packet, disposition = await _run_concurrently(gated.runtime, calls)

    gated.gate.assert_full_overlap()
    assert isinstance(packet.structured_content, dict)
    assert packet.structured_content["assessment_id"] == str(packet_assessment)
    current = packet.structured_content["current_human_review"]
    assert current["assessment_id"] == str(packet_assessment)
    assert current["rationale"] == "Synthetic concurrency rationale 0."
    assert isinstance(disposition.structured_content, dict)
    items = disposition.structured_content["items"]
    assert len(items) == 2
    assert {item["assessment_id"] for item in items} == {str(disposition_assessment)}
    await _assert_matches_isolated_rerun(gated.runtime, calls, [packet, disposition])


async def test_get_review_packet_and_get_audit_history_overlap_without_crossover() -> None:
    gated = build_gated_memory_runtime(Rendezvous(2))
    packet_assessment = await _seed_packet_and_review(gated, 0)
    audit_assessment = await _seed_audit_events(gated, 3)
    calls: list[Call] = [
        ("get_review_packet", {"assessment_id": str(packet_assessment)}),
        ("get_audit_history", {"assessment_id": str(audit_assessment)}),
    ]

    packet, audit = await _run_concurrently(gated.runtime, calls)

    gated.gate.assert_full_overlap()
    assert isinstance(packet.structured_content, dict)
    assert packet.structured_content["assessment_id"] == str(packet_assessment)
    assert isinstance(audit.structured_content, dict)
    events = audit.structured_content["items"]
    assert len(events) == 3
    assert {event["subject_id"] for event in events} == {str(audit_assessment)}
    await _assert_matches_isolated_rerun(gated.runtime, calls, [packet, audit])


# --- 5. get_review_packet x8 ------------------------------------------------------------


async def test_eight_overlapping_get_review_packet_calls_never_cross_assessments() -> None:
    gated = build_gated_memory_runtime(Rendezvous(8))
    ids = [await _seed_packet_and_review(gated, index) for index in range(8)]
    calls: list[Call] = [("get_review_packet", {"assessment_id": str(item)}) for item in ids]

    results = await _run_concurrently(gated.runtime, calls)

    gated.gate.assert_full_overlap()
    packet_ids: set[str] = set()
    for index, (assessment_id, result) in enumerate(zip(ids, results, strict=True)):
        assert result.is_error is False
        body = result.structured_content
        assert isinstance(body, dict)
        assert body["assessment_id"] == str(assessment_id)
        assert {claim["assessment_id"] for claim in body["claims"]} == {str(assessment_id)}
        current = body["current_human_review"]
        assert current["assessment_id"] == str(assessment_id)
        assert current["rationale"] == f"Synthetic concurrency rationale {index}."
        packet_ids.add(body["packet_id"])
    assert len(packet_ids) == 8
    await _assert_matches_isolated_rerun(gated.runtime, calls, results)


# --- 6. mixed outcomes in one concurrent batch ------------------------------------------


async def test_mixed_outcomes_in_one_overlapping_batch_stay_with_their_own_call(
    app_json_log_capture: JsonLogCapture,
) -> None:
    # Three calls reach the gated repository read; the validation-error call
    # is rejected before any read and runs alongside them in the same batch.
    gated = build_gated_memory_runtime(Rendezvous(3))
    (success_id,) = await _seed_assessments(gated, 1)
    missing_id = uuid4()
    failing_id = uuid4()
    gated.assessments.failures[failing_id] = RuntimeError(
        f"password={_SECRET_SENTINEL} injected synthetic failure"
    )
    calls: list[Call] = [
        ("get_assessment", {"assessment_id": str(success_id)}),
        ("get_assessment", {"assessment_id": str(missing_id)}),
        ("get_assessment", {"assessment_id": _INERT_SENTINEL}),
        ("get_assessment", {"assessment_id": str(failing_id)}),
    ]

    success, missing, invalid, failing = await _run_concurrently(gated.runtime, calls)

    gated.gate.assert_full_overlap()
    assert success.is_error is False
    assert isinstance(success.structured_content, dict)
    assert success.structured_content["assessment_id"] == str(success_id)
    assert error_body(missing) == {
        "code": "record_not_found",
        "message": f"Assessment {missing_id} not found.",
    }
    assert error_body(invalid) == VALIDATION_ERROR_BODY
    assert error_body(failing) == INTERNAL_ERROR_BODY
    for result in (success, missing, invalid, failing):
        text = result_text(result)
        assert _SECRET_SENTINEL not in text
        assert _INERT_SENTINEL not in text
    # No error contaminated a neighbour: only the missing id's own call names it.
    assert str(missing_id) not in result_text(success) + result_text(failing)
    assert str(failing_id) not in "".join(result_text(item) for item in (success, missing))

    completed = app_json_log_capture.events("mcp.tool.completed")
    assert len(completed) == 4
    assert len({record["tool_call_id"] for record in completed}) == 4
    assert _SECRET_SENTINEL not in "\n".join(app_json_log_capture.lines)


# --- G. concurrent SDK dispatch over in-memory transport ------------------------------


async def test_concurrent_call_tool_requests_through_the_real_sdk_server_stay_isolated() -> None:
    """Concurrent ``session.call_tool`` requests through the real SDK server
    boundary (request routing, per-request handler tasks, result framing).
    This complements -- and does NOT replace -- the real-subprocess stdio
    E2E suite (``test_stdio_e2e.py``)."""
    gated = build_gated_memory_runtime(Rendezvous(8))
    assessment_ids = await _seed_assessments(gated, 4)
    packet_ids = [await _seed_packet_and_review(gated, index) for index in range(2)]
    disposition_id = await _seed_reviews(gated, 1)
    audit_id = await _seed_audit_events(gated, 2)
    calls: list[Call] = [
        *[("get_assessment", {"assessment_id": str(item)}) for item in assessment_ids],
        *[("get_review_packet", {"assessment_id": str(item)}) for item in packet_ids],
        ("get_human_review_disposition", {"assessment_id": str(disposition_id)}),
        ("get_audit_history", {"assessment_id": str(audit_id)}),
    ]

    async def _body(session: ClientSession) -> list[types.CallToolResult]:
        await session.list_tools()
        return list(await asyncio.gather(*(session.call_tool(name, args) for name, args in calls)))

    results = await run_with_sdk_client(gated.runtime, _body)

    gated.gate.assert_full_overlap()
    for result in results:
        assert result.is_error is False
    bodies = [result.structured_content for result in results]
    for assessment_id, body in zip(assessment_ids, bodies[:4], strict=True):
        assert isinstance(body, dict)
        assert body["assessment_id"] == str(assessment_id)
    for index, (assessment_id, body) in enumerate(zip(packet_ids, bodies[4:6], strict=True)):
        assert isinstance(body, dict)
        assert body["assessment_id"] == str(assessment_id)
        assert body["current_human_review"]["rationale"] == (
            f"Synthetic concurrency rationale {index}."
        )
    disposition_body, audit_body = bodies[6], bodies[7]
    assert isinstance(disposition_body, dict)
    assert [item["assessment_id"] for item in disposition_body["items"]] == [str(disposition_id)]
    assert isinstance(audit_body, dict)
    assert {item["subject_id"] for item in audit_body["items"]} == {str(audit_id)}
    for result in results:
        assert "tool_call_id" not in result_text(result)


# --- H. Postgres-mode get_review_packet x8: session/UoW isolation ---------------------


async def test_eight_concurrent_postgres_mode_get_review_packet_calls_own_disjoint_sessions(
    uow_tracker: UnitOfWorkTracker,
) -> None:
    database = FakeDatabase()
    factory = FakeSessionFactory(database)
    open_at_release: list[int] = []
    database.gate = Rendezvous(
        8,
        on_release=lambda: open_at_release.append(
            sum(1 for session in factory.sessions if session.is_open)
        ),
    )
    runtime = build_fake_postgres_runtime(factory)
    ids = [uuid4() for _ in range(8)]

    results = await _run_concurrently(
        runtime, [("get_review_packet", {"assessment_id": str(item)}) for item in ids]
    )

    database.gate.assert_full_overlap()
    # Every call's packet read hit the gate with all 24 sessions open at once.
    assert open_at_release == [24]
    for assessment_id, result in zip(ids, results, strict=True):
        assert error_body(result) == {
            "code": "record_not_found",
            "message": f"HumanReviewPacket for assessment {assessment_id} not found.",
        }

    sessions = factory.sessions
    assert len(sessions) == 24
    assert len({id(session) for session in sessions}) == 24
    for session in sessions:
        assert session.is_open is False
        assert session.begin_count == 1
        assert session.close_count == 1
        # record_not_found propagates through all three sibling contexts.
        assert session.rollback_count == 1
        assert session.commit_count == 0

    entries = uow_tracker.entries
    assert len(entries) == 24
    assert len({id(entry.uow) for entry in entries}) == 24
    assert {id(entry.session) for entry in entries} == {id(session) for session in sessions}

    groups: dict[int, list[Any]] = {}
    for entry in entries:
        assert entry.session.creator_task is entry.task
        groups.setdefault(id(entry.task), []).append(entry)
    assert len(groups) == 8
    seen_sessions: set[int] = set()
    for group in groups.values():
        assert sorted(entry.kind for entry in group) == ["analyst", "base", "retrieval"]
        group_sessions = {id(entry.session) for entry in group}
        assert len(group_sessions) == 3
        assert seen_sessions.isdisjoint(group_sessions)
        seen_sessions |= group_sessions
        # Only this call's retrieval session was read from.
        executed = [entry for entry in group if entry.session.execute_count > 0]
        assert [entry.kind for entry in executed] == ["retrieval"]


async def test_eight_concurrent_postgres_mode_get_assessment_calls_commit_their_own_session(
    uow_tracker: UnitOfWorkTracker,
) -> None:
    database = FakeDatabase()
    assessments = [make_assessment(narrative=f"Postgres-mode narrative {i}.") for i in range(8)]
    for assessment in assessments:
        database.add_assessment(assessment)
    database.gate = Rendezvous(8)
    factory = FakeSessionFactory(database)
    runtime = build_fake_postgres_runtime(factory)

    results = await _run_concurrently(
        runtime,
        [("get_assessment", {"assessment_id": str(item.assessment_id)}) for item in assessments],
    )

    database.gate.assert_full_overlap()
    for assessment, result in zip(assessments, results, strict=True):
        assert isinstance(result.structured_content, dict)
        assert result.structured_content["assessment_id"] == str(assessment.assessment_id)
        assert result.structured_content["narrative"] == assessment.narrative
    assert len(factory.sessions) == 8
    assert len({id(entry.uow) for entry in uow_tracker.entries}) == 8
    for session in factory.sessions:
        assert (session.begin_count, session.commit_count, session.rollback_count) == (1, 1, 0)
        assert session.close_count == 1
        assert session.is_open is False
    assert len({id(session.creator_task) for session in factory.sessions}) == 8


# --- J. tool_call_id under genuine overlap --------------------------------------------


async def test_eight_overlapping_calls_log_eight_distinct_uuid4_tool_call_ids(
    app_json_log_capture: JsonLogCapture,
) -> None:
    """Catches a shared/module-scoped/hoisted ``tool_call_id`` regression
    (e.g. one id generated per server or per batch instead of per call).
    It does not -- and cannot -- claim UUID collisions are impossible."""
    gated = build_gated_memory_runtime(Rendezvous(8))
    ids = await _seed_assessments(gated, 6)
    calls: list[Call] = [
        *[("get_assessment", {"assessment_id": str(item)}) for item in ids],
        ("list_assessments", {}),
        ("get_audit_history", {"assessment_id": str(ids[0])}),
    ]

    results = await _run_concurrently(gated.runtime, calls)

    gated.gate.assert_full_overlap()
    completed = app_json_log_capture.events("mcp.tool.completed")
    assert len(completed) == 8
    tool_call_ids = [record["tool_call_id"] for record in completed]
    for value in tool_call_ids:
        assert_uuid4(value)
    assert len(set(tool_call_ids)) == 8
    returned = "".join(
        result_text(result) + json.dumps(result.structured_content) for result in results
    )
    assert "tool_call_id" not in returned
    for value in tool_call_ids:
        assert value not in returned


# --- K. real structured stderr under concurrency ----------------------------------------


@pytest.mark.usefixtures("restore_app_logger_level")
async def test_concurrent_calls_emit_only_bounded_one_line_json_records_to_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    configure_logging()  # the real handler/formatter, writing to (captured) stderr
    capsys.readouterr()

    gated = build_gated_memory_runtime(Rendezvous(6))
    ids = await _seed_assessments(gated, 2)
    packet_id = await _seed_packet_and_review(gated, 0)
    disposition_id = await _seed_reviews(gated, 1)
    failing_id = uuid4()
    gated.assessments.failures[failing_id] = RuntimeError(f"token={_SECRET_SENTINEL}")
    calls: list[Call] = [
        ("get_assessment", {"assessment_id": str(ids[0])}),
        ("get_assessment", {"assessment_id": str(failing_id)}),
        ("list_assessments", {"limit": 5}),
        ("get_review_packet", {"assessment_id": str(packet_id)}),
        ("get_human_review_disposition", {"assessment_id": str(disposition_id)}),
        ("get_audit_history", {"assessment_id": str(ids[1])}),
        ("get_assessment", {"assessment_id": _INERT_SENTINEL}),
        ("get_human_review_disposition", {"assessment_id": str(ids[0]), "reviewer_id": "x"}),
        ("UNKNOWN_TOOL_SENTINEL", {"reviewer_id": _REVIEWER_SENTINEL}),
    ]

    results = await _run_concurrently(gated.runtime, calls)

    gated.gate.assert_full_overlap()
    stderr_text = capsys.readouterr().err
    lines = [line for line in stderr_text.splitlines() if line.strip()]
    assert len(lines) == len(calls)
    for line in lines:
        record = json.loads(line)  # exactly one JSON object per line
        assert isinstance(record, dict)
        assert set(record) == TOOL_COMPLETED_LOG_KEYS
        assert record["event"] == "mcp.tool.completed"
        assert record["component"] == "mcp"
        assert record["logger"] == "app.mcp"
        assert_uuid4(record["tool_call_id"])
    assert len({json.loads(line)["tool_call_id"] for line in lines}) == len(calls)

    forbidden = [
        _SECRET_SENTINEL,
        _REVIEWER_SENTINEL,
        _INERT_SENTINEL,
        "UNKNOWN_TOOL_SENTINEL",
        "reviewer_id",
        "assessment_id",
        "analyst-1",  # a returned HumanReview's reviewer_id value
        "Synthetic concurrency",  # returned narrative/rationale content
        *[name for name, _ in calls if not name.startswith("UNKNOWN")],
        *[str(item) for item in (*ids, packet_id, disposition_id, failing_id)],
    ]
    for value in forbidden:
        assert value not in stderr_text, value
    for result in results:
        assert _SECRET_SENTINEL not in result_text(result)


# --- L. HTTP correlation_id vs MCP tool_call_id ----------------------------------------


@pytest.mark.usefixtures("restore_app_logger_level")
async def test_http_correlation_id_and_mcp_tool_call_id_never_cross_under_overlap(
    monkeypatch: pytest.MonkeyPatch, app_json_log_capture: JsonLogCapture
) -> None:
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    gate = Rendezvous(4)  # one HTTP request + three MCP calls

    http_observed: list[str | None] = []
    http_assessments = GatedAssessmentRepository(gate)
    http_assessment = make_assessment(narrative="Synthetic HTTP-side narrative.")
    await http_assessments.add(http_assessment)

    def _http_probe() -> None:
        http_observed.append(get_correlation_id())
        log_event(get_logger("mcp_concurrency_http_probe"), "test.http.probe", component="test")

    http_assessments.probe = _http_probe
    app = create_app(
        repositories=dataclasses.replace(
            build_in_memory_repository_bundle(), assessments=http_assessments
        )
    )

    gated = build_gated_memory_runtime(gate)
    mcp_ids = await _seed_assessments(gated, 3)
    mcp_observed: list[str | None] = []
    gated.assessments.probe = lambda: mcp_observed.append(get_correlation_id())

    async def _http_call() -> Any:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.get(
                f"/api/v1/assessments/{http_assessment.assessment_id}",
                headers={"X-Request-ID": _HTTP_CID_SENTINEL},
            )

    assert get_correlation_id() is None
    response, *mcp_results = await asyncio.gather(
        _http_call(),
        *(call_tool(gated.runtime, "get_assessment", {"assessment_id": str(i)}) for i in mcp_ids),
    )

    gate.assert_full_overlap()
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == _HTTP_CID_SENTINEL
    assert response.json()["assessment_id"] == str(http_assessment.assessment_id)
    for assessment_id, result in zip(mcp_ids, mcp_results, strict=True):
        assert result.structured_content["assessment_id"] == str(assessment_id)
        assert _HTTP_CID_SENTINEL not in result_text(result)

    # Observed live, inside each side's own task, before AND after the overlap.
    assert http_observed == [_HTTP_CID_SENTINEL, _HTTP_CID_SENTINEL]
    assert mcp_observed == [None] * 6

    records = app_json_log_capture.records()
    probes = [record for record in records if record["event"] == "test.http.probe"]
    assert len(probes) == 2
    for record in probes:
        assert record["correlation_id"] == _HTTP_CID_SENTINEL
        assert "tool_call_id" not in record
    completed = [record for record in records if record["event"] == "mcp.tool.completed"]
    assert len(completed) == 3
    for record in completed:
        assert "correlation_id" not in record
        assert_uuid4(record["tool_call_id"])
    for record in records:
        assert not ("correlation_id" in record and "tool_call_id" in record), record

    # Ambient context is untouched after the batch.
    assert get_correlation_id() is None
