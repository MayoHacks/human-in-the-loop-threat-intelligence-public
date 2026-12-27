"""HTTP-level tests for assessment creation, retrieval, listing order, and
ruleset/provenance/timestamp preservation through the API boundary."""

from datetime import timedelta
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.clock import FixedClock
from app.scoring.ruleset import DEFAULT_RULESET
from tests.api.http_factories import create_assessment_payload, observed_event_payload


async def test_create_assessment_from_event_over_http_returns_201_with_expected_shape(
    api_client: AsyncClient,
) -> None:
    event_response = await api_client.post("/api/v1/events", json=observed_event_payload())
    assert event_response.status_code == 201
    event_id = event_response.json()["event_id"]

    response = await api_client.post(
        "/api/v1/assessments", json=create_assessment_payload(source_event_id=event_id)
    )

    assert response.status_code == 201
    body = response.json()
    assert body["review_status"] == "pending"
    assert body["human_approved"] is False
    assert body["is_synthetic"] is True


async def test_get_assessment_over_http_matches_created_assessment(
    api_client: AsyncClient,
) -> None:
    event_response = await api_client.post("/api/v1/events", json=observed_event_payload())
    event_id = event_response.json()["event_id"]
    created = await api_client.post(
        "/api/v1/assessments", json=create_assessment_payload(source_event_id=event_id)
    )
    assessment_id = created.json()["assessment_id"]

    fetched = await api_client.get(f"/api/v1/assessments/{assessment_id}")

    assert fetched.status_code == 200
    assert fetched.json() == created.json()


async def test_get_assessment_unknown_id_returns_404_record_not_found(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get(f"/api/v1/assessments/{uuid4()}")

    assert response.status_code == 404
    assert response.json()["code"] == "record_not_found"


async def test_create_assessment_missing_source_event_returns_404_record_not_found(
    api_client: AsyncClient,
) -> None:
    response = await api_client.post(
        "/api/v1/assessments", json=create_assessment_payload(source_event_id=uuid4())
    )

    assert response.status_code == 404
    assert response.json()["code"] == "record_not_found"


async def test_ingest_duplicate_event_over_http_returns_409_duplicate_identifier(
    api_client: AsyncClient,
) -> None:
    event_id = str(uuid4())
    payload = observed_event_payload(event_id=event_id)

    first = await api_client.post("/api/v1/events", json=payload)
    assert first.status_code == 201

    second = await api_client.post("/api/v1/events", json=payload)

    assert second.status_code == 409
    assert second.json()["code"] == "duplicate_identifier"


async def test_list_assessments_orders_by_generated_at_regardless_of_insertion_order(
    api_app: FastAPI, api_clock: FixedClock
) -> None:
    """Two assessments are created in one order, but the second is stamped
    with an EARLIER ``generated_at`` than the first (clock moved backward
    between calls) -- proving ``GET /assessments`` orders by
    ``(generated_at, assessment_id)``, not by insertion/call order."""
    transport = ASGITransport(app=api_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        first_event = await client.post(
            "/api/v1/events", json=observed_event_payload(event_id=str(uuid4()))
        )
        first_event_id = first_event.json()["event_id"]
        first_created = await client.post(
            "/api/v1/assessments", json=create_assessment_payload(source_event_id=first_event_id)
        )
        assert first_created.status_code == 201

        # Move the clock backward: the second assessment's generated_at
        # will be earlier than the first's.
        api_clock.advance(timedelta(minutes=-10))

        second_event = await client.post(
            "/api/v1/events", json=observed_event_payload(event_id=str(uuid4()))
        )
        second_event_id = second_event.json()["event_id"]
        second_created = await client.post(
            "/api/v1/assessments", json=create_assessment_payload(source_event_id=second_event_id)
        )
        assert second_created.status_code == 201

        listed = await client.get("/api/v1/assessments")

    assert listed.status_code == 200
    body = listed.json()
    assert [entry["assessment_id"] for entry in body] == [
        second_created.json()["assessment_id"],
        first_created.json()["assessment_id"],
    ]
    assert [entry["generated_at"] for entry in body] == sorted(
        entry["generated_at"] for entry in body
    )


async def test_ruleset_version_and_provenance_preserved_through_http(
    api_client: AsyncClient,
) -> None:
    event_response = await api_client.post("/api/v1/events", json=observed_event_payload())
    event_body = event_response.json()
    event_id = event_body["event_id"]

    created = await api_client.post(
        "/api/v1/assessments", json=create_assessment_payload(source_event_id=event_id)
    )
    body = created.json()

    # Compare against the event's own (already-serialized) response body,
    # not the raw request payload -- the request's "+00:00" offset and the
    # response's "Z" suffix denote the identical UTC instant.
    assert body["model_version"] == DEFAULT_RULESET.version
    assert body["provenance"]["source_system"] == event_body["provenance"]["source_system"]
    assert body["provenance"]["generation_metadata"] == event_body["provenance"][
        "generation_metadata"
    ]
    assert body["provenance"]["transformation_chain"][-1] == f"scored-by:{DEFAULT_RULESET.version}"


async def test_assessment_timestamps_serialize_as_utc_with_z_suffix(
    api_client: AsyncClient,
) -> None:
    event_response = await api_client.post("/api/v1/events", json=observed_event_payload())
    event_id = event_response.json()["event_id"]

    created = await api_client.post(
        "/api/v1/assessments", json=create_assessment_payload(source_event_id=event_id)
    )
    body = created.json()

    assert body["generated_at"].endswith("Z")
    assert "+00:00" not in body["generated_at"]
