"""HTTP-level tests for ``/health``, the generated OpenAPI schema, default
runtime state, and error-body hygiene (no internal detail ever leaks
through the ``ErrorResponse`` envelope)."""

from uuid import uuid4

from httpx import AsyncClient

from tests.api.http_factories import (
    create_assessment_payload,
    non_synthetic_provenance_payload,
    observed_event_payload,
)

_FORBIDDEN_ERROR_SUBSTRINGS = (
    "Traceback",
    "traceback",
    "Error'>",
    "<class '",
    "app.repositories",
    "app.services",
    "app.review",
    "app.errors",
    ".py\"",
    "line ",
)


async def test_health_check_returns_ok(api_client: AsyncClient) -> None:
    response = await api_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_default_runtime_starts_completely_empty(api_client: AsyncClient) -> None:
    response = await api_client.get("/api/v1/assessments")

    assert response.status_code == 200
    assert response.json() == []


async def test_openapi_schema_exposes_exactly_thirty_paths_with_no_mutating_verbs_beyond_post(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get("/openapi.json")
    assert response.status_code == 200
    spec = response.json()

    paths = spec["paths"]
    assert len(paths) == 45
    assert set(paths) == {
        "/health",
        # Phase 18 (ADR-0018 amendment 2026-11-22, 18E): three read-only GET routes
        # (a fourth is added below by 18F).
        "/api/v1/network/mode",
        "/api/v1/network/imports",
        "/api/v1/network/imports/{import_id}",
        # 18F (ADR-0018 amendment 2026-11-23): the saved assessment, read-only.
        "/api/v1/network/imports/{import_id}/assessment",
        # 18H (ADR-0018 amendment 2026-11-24): local reports, one POST and two GET.
        "/api/v1/network/imports/{import_id}/reports",
        "/api/v1/network/imports/{import_id}/reports/{report_id}",
        # 19I (ADR-0018 amendment 2026-12-19): device names, one GET and one POST.
        "/api/v1/network/imports/{import_id}/labels",
        "/api/v1/network/labels",
        # Phase 19 (ADR-0018 amendment 2026-11-28, 19D): the scan routes. They answer 404 unless the
        # mode is active, and every one passes the loopback, origin and (most) token protections.
        "/api/v1/network/scan/token",
        "/api/v1/network/scan/status",
        "/api/v1/network/scan/attempts",
        "/api/v1/network/scan/detect",
        "/api/v1/network/scan/start",
        "/api/v1/network/scan/cancel",
        # Phase 12 Task 12D (ADR-0019 D10-D13): application dependency
        # readiness, distinct from `/health`'s liveness-only signal.
        "/ready",
        "/api/v1/events",
        "/api/v1/events/{event_id}",
        "/api/v1/evidence",
        "/api/v1/entities",
        "/api/v1/assessments",
        "/api/v1/assessments/{assessment_id}",
        "/api/v1/assessments/{assessment_id}/submit",
        "/api/v1/assessments/{assessment_id}/reviews/start",
        "/api/v1/assessments/{assessment_id}/reviews",
        "/api/v1/assessments/{assessment_id}/audit-events",
        # Phase 4A (ADR-0011): bounded, read-only evaluation API -- GET only.
        "/api/v1/evaluation/dataset-manifests/{dataset_id}",
        "/api/v1/evaluation/benchmark-runs/{benchmark_run_id}",
        "/api/v1/evaluation/benchmark-runs",
        # Phase 4B (ADR-0012; Task #6/#7): bounded training/model governance
        # API. Every route is GET-only except one: the single approved,
        # bounded trusted-inference POST endpoint -- no training,
        # evaluation, candidate, approval, rejection, or retirement route
        # exists here; those stay CLI-only.
        "/api/v1/training-runs",
        "/api/v1/training-runs/{training_run_id}",
        "/api/v1/models",
        "/api/v1/models/{model_id}",
        "/api/v1/models/{model_id}/card",
        "/api/v1/models/{model_id}/lifecycle",
        "/api/v1/models/{model_id}/inference",
        # Phase 5A (ADR-0013, Task 5A-5): bounded, read-only retrieval/
        # explanation/review-packet/retrieval-evaluation API -- GET only,
        # decision W.5 (no bounded POST retrieval/benchmark-trigger
        # endpoint exists anywhere in this API; those stay CLI-only).
        "/api/v1/evidence/corpora/{evidence_corpus_id}/documents",
        "/api/v1/evidence-bundles/{bundle_id}",
        "/api/v1/explanations/{explanation_id}",
        "/api/v1/review-packets/{packet_id}",
        "/api/v1/retrieval-evaluation/runs/{run_id}/results",
        # Phase 6 (ADR-0014, Task 6E): bounded, read-only analyst-narrative
        # API -- GET only. Narrative generation is CLI-only; no route here
        # ever mutates AnalystRepositoryBundle state.
        "/api/v1/analyst/outputs/{output_id}",
        "/api/v1/analyst/verification-results/{verification_id}",
        "/api/v1/analyst/packets/{packet_id}/generation-attempts",
        # Phase 10 Task 10D.1 (ADR-0018 D17's stop-and-propose contingency):
        # the assessment -> review-packet discovery bridge -- GET only,
        # reuses the existing HumanReviewPacketResponse (no new DTO).
        "/api/v1/assessments/{assessment_id}/review-packet",
    }

    for path, methods in paths.items():
        assert "put" not in methods, f"{path} exposes PUT"
        assert "patch" not in methods, f"{path} exposes PATCH"
        assert "delete" not in methods, f"{path} exposes DELETE"
        assert set(methods).issubset({"get", "post"}), f"{path} exposes an unexpected verb"


async def test_response_model_filters_assessment_detail_to_exactly_documented_fields(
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

    assert set(body) == {
        "assessment_id",
        "risk_score",
        "risk_tier",
        "review_status",
        "human_approved",
        "is_synthetic",
        "generated_at",
        "model_version",
        "risk_factors",
        "confidence",
        "uncertainty",
        "narrative",
        "information_gaps",
        "evidence_ids",
        "subject_entity_ids",
        "provenance",
    }
    # No internal-only fields (repository keys, generator seeds outside
    # provenance, etc.) ever leak into the HTTP response body.
    assert "actor" not in body
    assert "actor_type" not in body


async def test_get_assessment_missing_returns_404_record_not_found_with_no_internal_detail(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get(f"/api/v1/assessments/{uuid4()}")

    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "record_not_found"
    assert isinstance(body["message"], str) and body["message"]
    raw = response.text
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in raw, f"leaked {forbidden!r} in 404 body: {raw}"


async def test_duplicate_identifier_returns_409_with_no_internal_detail(
    api_client: AsyncClient,
) -> None:
    payload = observed_event_payload(event_id=str(uuid4()))
    first = await api_client.post("/api/v1/events", json=payload)
    assert first.status_code == 201

    second = await api_client.post("/api/v1/events", json=payload)

    assert second.status_code == 409
    body = second.json()
    assert body["code"] == "duplicate_identifier"
    raw = second.text
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in raw, f"leaked {forbidden!r} in 409 body: {raw}"


async def test_invalid_payload_returns_422_validation_error_with_no_internal_detail(
    api_client: AsyncClient,
) -> None:
    # Missing every required field.
    response = await api_client.post("/api/v1/events", json={})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    raw = response.text
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in raw, f"leaked {forbidden!r} in 422 body: {raw}"


async def test_synthetic_data_violation_returns_422_with_no_internal_detail(
    api_client: AsyncClient,
) -> None:
    payload = observed_event_payload(provenance=non_synthetic_provenance_payload())

    response = await api_client.post("/api/v1/events", json=payload)

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "synthetic_data_violation"
    raw = response.text
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in raw, f"leaked {forbidden!r} in 422 body: {raw}"
