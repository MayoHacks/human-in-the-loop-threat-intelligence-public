"""HTTP-level tests for repository isolation between independently
constructed apps/clients, default-empty runtime state, and the remaining
ingestion-route coverage (``GET /events/{event_id}``, ``POST /evidence``,
``POST /entities``) not already exercised by
``tests/api/test_http_health_and_openapi.py``."""

from collections.abc import Callable
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.clock import FixedClock
from tests.api.http_factories import (
    evidence_item_payload,
    non_synthetic_provenance_payload,
    observed_event_payload,
    synthetic_entity_payload,
)


async def test_fresh_app_starts_with_empty_assessments_and_no_seed_data(
    api_client: AsyncClient,
) -> None:
    assessments = await api_client.get("/api/v1/assessments")
    assert assessments.status_code == 200
    assert assessments.json() == []

    unknown_event = await api_client.get(f"/api/v1/events/{uuid4()}")
    assert unknown_event.status_code == 404
    assert unknown_event.json()["code"] == "record_not_found"


async def test_two_independently_constructed_apps_do_not_share_repository_state(
    api_app_factory: Callable[[], tuple[FastAPI, FixedClock]],
) -> None:
    first_app, _ = api_app_factory()
    second_app, _ = api_app_factory()
    assert first_app is not second_app

    first_transport = ASGITransport(app=first_app, raise_app_exceptions=False)
    second_transport = ASGITransport(app=second_app, raise_app_exceptions=False)

    async with (
        AsyncClient(transport=first_transport, base_url="http://testserver") as first_client,
        AsyncClient(transport=second_transport, base_url="http://testserver") as second_client,
    ):
        event_id = str(uuid4())
        created = await first_client.post(
            "/api/v1/events", json=observed_event_payload(event_id=event_id)
        )
        assert created.status_code == 201

        # The first client's write is visible on the first app...
        first_lookup = await first_client.get(f"/api/v1/events/{event_id}")
        assert first_lookup.status_code == 200

        # ...but invisible on the second, independently constructed app.
        second_lookup = await second_client.get(f"/api/v1/events/{event_id}")
        assert second_lookup.status_code == 404
        assert second_lookup.json()["code"] == "record_not_found"

        second_assessments = await second_client.get("/api/v1/assessments")
        assert second_assessments.status_code == 200
        assert second_assessments.json() == []

        created_assessment = await first_client.post(
            "/api/v1/assessments", json={"source_event_id": event_id}
        )
        assert created_assessment.status_code == 201
        assessment_id = created_assessment.json()["assessment_id"]

        first_assessments = await first_client.get("/api/v1/assessments")
        assert first_assessments.status_code == 200
        assert [a["assessment_id"] for a in first_assessments.json()] == [assessment_id]

        second_assessment_lookup = await second_client.get(f"/api/v1/assessments/{assessment_id}")
        assert second_assessment_lookup.status_code == 404
        assert second_assessment_lookup.json()["code"] == "record_not_found"


async def test_get_observed_event_round_trips_over_http(api_client: AsyncClient) -> None:
    created = await api_client.post(
        "/api/v1/events", json=observed_event_payload(event_id=str(uuid4()))
    )
    assert created.status_code == 201

    fetched = await api_client.get(f"/api/v1/events/{created.json()['event_id']}")

    assert fetched.status_code == 200
    assert fetched.json() == created.json()


async def test_ingest_evidence_item_over_http_returns_201_with_expected_shape(
    api_client: AsyncClient,
) -> None:
    response = await api_client.post("/api/v1/evidence", json=evidence_item_payload())

    assert response.status_code == 201
    body = response.json()
    assert body["is_synthetic"] is True
    assert body["evidence_type"] == "direct_observation"


async def test_ingest_evidence_item_without_synthetic_provenance_returns_422(
    api_client: AsyncClient,
) -> None:
    payload = evidence_item_payload(provenance=non_synthetic_provenance_payload())

    response = await api_client.post("/api/v1/evidence", json=payload)

    assert response.status_code == 422
    assert response.json()["code"] == "synthetic_data_violation"


async def test_ingest_synthetic_entity_over_http_returns_201_with_expected_shape(
    api_client: AsyncClient,
) -> None:
    response = await api_client.post("/api/v1/entities", json=synthetic_entity_payload())

    assert response.status_code == 201
    body = response.json()
    assert body["is_synthetic"] is True
    assert body["entity_type"] == "organization"


async def test_ingest_synthetic_entity_without_synthetic_provenance_returns_422(
    api_client: AsyncClient,
) -> None:
    payload = synthetic_entity_payload(provenance=non_synthetic_provenance_payload())

    response = await api_client.post("/api/v1/entities", json=payload)

    assert response.status_code == 422
    assert response.json()["code"] == "synthetic_data_violation"
