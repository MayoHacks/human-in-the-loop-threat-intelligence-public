"""Showcase-bootstrap behaviour (Phase 15, 15A).

The assertions that matter most are the negative ones: the seed builds only the
machine side of the review pipeline and never creates, starts, or completes a
human decision, and it leaves the default and the demo apps unchanged.
"""

import asyncio
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.app import create_app
from app.bootstrap.demo import create_demo_app
from app.bootstrap.showcase import (
    DEFAULT_SHOWCASE_SCENARIO_COUNT,
    ShowcaseSummary,
    seed_showcase_data,
    showcase_app_factory,
)
from app.schemas.enums import AuditAction


def _client(app: FastAPI) -> AsyncClient:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://testserver")


async def _assessment_ids(client: AsyncClient) -> list[str]:
    listed = await client.get("/api/v1/assessments")
    assert listed.status_code == 200
    return [row["assessment_id"] for row in listed.json()]


async def test_summary_counts_each_pipeline_stage_and_no_human_review() -> None:
    _app, summary = await seed_showcase_data(seed=42, scenario_count=6)

    assert isinstance(summary, ShowcaseSummary)
    assert summary.scenario_count == 6
    assert summary.assessments_awaiting_review == 6
    assert summary.review_packets == 5  # one scenario is left without a packet
    assert summary.analyst_narratives == 4  # and one packet is left without a narrative
    assert summary.human_reviews == 0


async def test_every_seeded_assessment_is_pending_and_has_no_human_decision() -> None:
    app, _summary = await seed_showcase_data(seed=42, scenario_count=6)

    async with _client(app) as client:
        listed = (await client.get("/api/v1/assessments")).json()
        assert len(listed) == 6
        for row in listed:
            assert row["review_status"] == "pending"
            assert row["human_approved"] is False
            reviews = await client.get(f"/api/v1/assessments/{row['assessment_id']}/reviews")
            assert reviews.status_code == 200
            assert reviews.json() == []

    repositories = app.state.repositories
    for row in listed:
        assert await repositories.reviews.list_for_assessment(row["assessment_id"]) == []


async def test_the_audit_history_has_machine_steps_and_no_review_action() -> None:
    app, _summary = await seed_showcase_data(seed=42, scenario_count=6)

    async with _client(app) as client:
        for assessment_id in await _assessment_ids(client):
            events = (await client.get(f"/api/v1/assessments/{assessment_id}/audit-events")).json()
            actions = {event["action"] for event in events}
            assert AuditAction.CREATED in actions
            assert AuditAction.SUBMITTED_FOR_REVIEW in actions
            for forbidden in (AuditAction.REVIEW_STARTED, AuditAction.REVIEWED):
                assert forbidden not in actions
            assert all(event["actor_type"] != "human" for event in events)


async def test_the_scenarios_are_left_at_different_stages() -> None:
    app, _summary = await seed_showcase_data(seed=42, scenario_count=6)

    complete = 0
    packet_only = 0
    no_packet = 0
    async with _client(app) as client:
        for assessment_id in await _assessment_ids(client):
            packet = await client.get(f"/api/v1/assessments/{assessment_id}/review-packet")
            if packet.status_code == 404:
                no_packet += 1
                continue
            assert packet.status_code == 200
            body: dict[str, Any] = packet.json()
            availability = body["analyst_composition_availability"]
            assert availability in {"available", "not_generated"}
            if availability == "available":
                assert body["analyst_output"] is not None
                assert body["verification_result"] is not None
                complete += 1
            else:
                assert body["analyst_output"] is None
                packet_only += 1

    assert (complete, packet_only, no_packet) == (4, 1, 1)


async def test_a_run_is_deterministic_for_a_given_seed() -> None:
    first_app, first = await seed_showcase_data(seed=7, scenario_count=4)
    second_app, second = await seed_showcase_data(seed=7, scenario_count=4)

    assert first == second
    async with _client(first_app) as a, _client(second_app) as b:
        first_rows = (await a.get("/api/v1/assessments")).json()
        second_rows = (await b.get("/api/v1/assessments")).json()

    def key(rows: list[dict[str, Any]]) -> list[tuple[str, float]]:
        return sorted((r["risk_tier"], r["risk_score"]) for r in rows)

    assert key(first_rows) == key(second_rows)


async def test_too_few_scenarios_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least 3"):
        await seed_showcase_data(seed=42, scenario_count=2)


async def test_the_default_app_and_the_demo_app_stay_without_assessments() -> None:
    await seed_showcase_data(seed=42, scenario_count=DEFAULT_SHOWCASE_SCENARIO_COUNT)

    async with _client(create_app()) as client:
        assert (await client.get("/api/v1/assessments")).json() == []
    demo_app, _ = await create_demo_app(seed=42, scenario_count=2)
    async with _client(demo_app) as client:
        assert (await client.get("/api/v1/assessments")).json() == []


async def test_the_seed_needs_no_model_and_ignores_the_analyst_provider_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Selecting the real provider (which needs a key) must not change the seed:
    # it always uses the deterministic template provider.
    monkeypatch.setenv("ANALYST_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    app, summary = await seed_showcase_data(seed=42, scenario_count=3)

    assert summary.analyst_narratives == 1
    async with _client(app) as client:
        models = await client.get("/api/v1/models")
        assert models.status_code == 200
        assert models.json() == []


def test_the_factory_works_with_and_without_a_running_loop() -> None:
    assert isinstance(showcase_app_factory(seed=42, scenario_count=3), FastAPI)

    async def inside_a_loop() -> FastAPI:
        return showcase_app_factory(seed=42, scenario_count=3)

    assert isinstance(asyncio.run(inside_a_loop()), FastAPI)
    assert uvicorn.Config(app=showcase_app_factory, factory=True) is not None
