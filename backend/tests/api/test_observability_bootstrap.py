"""FastAPI lifecycle integration tests for Phase 12 Task 12B structured
logging (ADR-0019): ``create_app()``'s real lifespan must emit
``application.started`` before serving and ``application.stopped`` on
shutdown -- unconditionally, even when ``owned_engine.dispose()`` raises --
without changing ``GET /health``'s existing byte-for-byte response
contract.

Uses ``fastapi.testclient.TestClient`` as a context manager (rather than
this package's own ``api_client``/``httpx.AsyncClient`` fixtures) because
only ``TestClient``'s ``with`` block actually drives the real ASGI
``lifespan`` startup/shutdown events this task's own logging is wired into.
"""

import json
import logging
from typing import cast

import pytest
from fastapi.testclient import TestClient

from app.api.app import _build_lifespan, create_app
from app.observability.logging import JsonFormatter

_ALLOWED_FIELDS = {"timestamp", "level", "logger", "event", "component"}


def _payload(record: logging.LogRecord) -> dict[str, object]:
    formatted = JsonFormatter().format(record)
    return cast(dict[str, object], json.loads(formatted))


def test_health_endpoint_is_byte_for_byte_unchanged_by_observability_wiring() -> None:
    app = create_app()
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_application_started_and_stopped_are_logged_across_the_real_lifespan(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.clear()
    app = create_app()

    with TestClient(app):
        started = [r for r in caplog.records if r.message == "application.started"]
        assert len(started) == 1
        payload = _payload(started[0])
        assert set(payload) == _ALLOWED_FIELDS
        assert payload["component"] == "api"

        stopped_during = [r for r in caplog.records if r.message == "application.stopped"]
        assert stopped_during == []

    stopped_after = [r for r in caplog.records if r.message == "application.stopped"]
    assert len(stopped_after) == 1
    stopped_payload = _payload(stopped_after[0])
    assert set(stopped_payload) == _ALLOWED_FIELDS
    assert stopped_payload["component"] == "api"


def test_lifespan_log_records_never_carry_a_correlation_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Phase 12 Task 12C (ADR-0019 D4): ``application.started``/
    ``application.stopped`` fire from the application lifespan, never from
    inside a per-request context, so ``correlation_id`` must be absent
    entirely from both records -- never present, and never ``null``. The
    exact-five-key assertions above already imply this; this test states it
    explicitly and independently."""
    caplog.clear()
    app = create_app()

    with TestClient(app):
        pass

    started = [r for r in caplog.records if r.message == "application.started"]
    stopped = [r for r in caplog.records if r.message == "application.stopped"]
    assert len(started) == 1
    assert len(stopped) == 1
    assert "correlation_id" not in _payload(started[0])
    assert "correlation_id" not in _payload(stopped[0])


class _FakeDisposeRaisingEngine:
    """A minimal duck-typed double for ``AsyncEngine`` exposing only the
    one method ``_build_lifespan`` actually calls -- deliberately not a
    real ``AsyncEngine``, so it is passed with a narrow ``type: ignore``
    below (this test's own point is that ``_build_lifespan`` only ever
    calls ``.dispose()`` on whatever it is given)."""

    def __init__(self) -> None:
        self.dispose_called = False

    async def dispose(self) -> None:
        self.dispose_called = True
        raise RuntimeError("dispose exploded")


async def test_lifespan_logs_application_stopped_even_when_dispose_raises(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.clear()
    fake_engine = _FakeDisposeRaisingEngine()
    lifespan = _build_lifespan(fake_engine)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="dispose exploded"):
        async with lifespan(None):  # type: ignore[arg-type]
            pass

    assert fake_engine.dispose_called is True

    stopped = [r for r in caplog.records if r.message == "application.stopped"]
    assert len(stopped) == 1
    payload = _payload(stopped[0])
    assert set(payload) == _ALLOWED_FIELDS
    dumped = json.dumps(payload)
    assert "RuntimeError" not in dumped
    assert "dispose exploded" not in dumped
