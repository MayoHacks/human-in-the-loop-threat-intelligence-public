"""HTTP-level tests for ``GET /ready`` (Phase 12 Task 12D; ADR-0019
D10-D13) in memory-mode, using the existing ``api_client``/``api_app``
fixtures (``backend/tests/api/conftest.py``), which build an in-memory
``create_app()`` -- i.e. ``app.state.db_session_factory`` is absent and
``app.state.repositories`` is set, so this route's memory-mode branch
(unconditional ``200``/``{"status": "ready"}``, zero database interaction)
is what these tests exercise.

The mandatory Postgres-mode success/failure proofs (a fake, duck-typed
``session_factory`` driven through a real ``create_app(session_factory=...)``
+ real HTTP request) live in ``backend/tests/db/test_readiness.py`` per
ADR-0019's explicit task-ownership assignment for Task 12D.
"""

import uuid

from httpx import AsyncClient


def _assert_is_uuid4(value: str) -> None:
    parsed = uuid.UUID(value, version=4)
    assert str(parsed) == value


async def test_ready_in_memory_mode_returns_200_ready(api_client: AsyncClient) -> None:
    response = await api_client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


async def test_ready_response_carries_a_correlation_id_header(api_client: AsyncClient) -> None:
    response = await api_client.get("/ready")

    assert response.status_code == 200
    correlation_id = response.headers["X-Request-ID"]
    assert isinstance(correlation_id, str) and correlation_id
    # The middleware generates a fresh UUID4 when no caller value is
    # supplied (mirrors backend/tests/api/test_correlation_id.py).
    _assert_is_uuid4(correlation_id)


async def test_health_is_unaffected_by_the_new_ready_route(api_client: AsyncClient) -> None:
    response = await api_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_an_existing_v1_route_is_unaffected_by_the_new_ready_route(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get("/api/v1/assessments")

    assert response.status_code == 200
    assert response.json() == []
