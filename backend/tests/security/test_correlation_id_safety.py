"""Security regression tests for Phase 12 Task 12C's request-correlation-id
middleware (ADR-0019 D6): log/header-injection resistance, anti-spoofing of
the ``correlation_id`` structured-log field, and exception-safety of the
``ContextVar`` reset path.

Alongside the existing ``test_observability_logging_safety.py`` (Task 12B)
in this package -- this file is the Task 12C-specific extension of the
same discipline to the new correlation-id surface.
"""

import json
import logging
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from app.adapters.memory import build_in_memory_repository_bundle
from app.api.app import _CorrelationIdMiddleware, create_app
from app.observability import configure_logging, get_correlation_id, get_logger, log_event
from app.observability.context import _reset_correlation_id, _set_correlation_id

_HEADER = "X-Request-ID"
_CRLF_INJECTION_SENTINEL = "abc\r\nINJECTED_LOG_RECORD=true"


def _build_security_probe_app() -> FastAPI:
    """A fresh app, isolated from every other test's fixtures, with two
    test-only routes exercising the real ``get_logger()``/``log_event()``
    path mid-request. Registered only on this locally built instance,
    never on any shared fixture or production module."""
    app = create_app(repositories=build_in_memory_repository_bundle())

    async def log_probe(request: Request) -> dict[str, str | None]:
        logger = get_logger("correlation-security-probe")
        log_event(logger, "correlation.security.probe", component="test")
        return {"correlation_id": get_correlation_id()}

    async def spoof_probe(request: Request) -> dict[str, str | None]:
        logger = get_logger("correlation-security-probe")
        # A caller-controlled log call site attempting to forge the
        # correlation_id field via `extra=`. JsonFormatter must never read
        # this -- it must call context.get_correlation_id() itself.
        logger.log(
            logging.INFO,
            "correlation.spoof.attempt",
            extra={"correlation_id": "SPOOFED", "component": "test"},
        )
        return {"correlation_id": get_correlation_id()}

    app.add_api_route("/test-only/log-probe", log_probe, methods=["GET"])
    app.add_api_route("/test-only/spoof-probe", spoof_probe, methods=["GET"])
    return app


@pytest.fixture
async def security_probe_client() -> AsyncIterator[AsyncClient]:
    app = _build_security_probe_app()
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


# --- Log/header-injection resistance ------------------------------------------


async def test_crlf_sentinel_never_echoed_in_response_header_or_logged_at_any_level(
    security_probe_client: AsyncClient,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A sentinel materially like a CR/LF log-record-injection attempt must
    never be echoed in the response header (it fails validation, so a
    fresh UUID4 is generated instead) and must never appear in any real
    emitted log line -- proven at ``DEBUG``, the lowest standard level, so
    no lower-level record could smuggle it through either.

    Checks the *real* ``DynamicStreamHandler`` output via ``capsys``, not
    a ``caplog``-record re-formatted after the request completes: see
    ``test_correlation_id.py::test_valid_caller_supplied_id_enriches_a_real_structured_log_record``'s
    docstring for why re-formatting after the fact would not observe the
    same correlation-id state that was active at real emission time.
    """
    configure_logging(level="DEBUG")
    caplog.clear()
    capsys.readouterr()

    response = await security_probe_client.get(
        "/test-only/log-probe", headers={_HEADER: _CRLF_INJECTION_SENTINEL}
    )

    assert response.status_code == 200
    assert response.headers[_HEADER] != _CRLF_INJECTION_SENTINEL
    assert "INJECTED_LOG_RECORD" not in response.headers[_HEADER]
    assert "\r" not in response.headers[_HEADER]
    assert "\n" not in response.headers[_HEADER]

    captured = capsys.readouterr()
    assert captured.err  # something was actually emitted
    assert _CRLF_INJECTION_SENTINEL not in captured.err
    assert "INJECTED_LOG_RECORD" not in captured.err

    # Belt-and-suspenders: also check every caplog-captured record's own
    # message field (independent of correlation-id timing) never carries
    # the sentinel either.
    assert len(caplog.records) > 0
    for record in caplog.records:
        assert _CRLF_INJECTION_SENTINEL not in record.getMessage()

    # Restore INFO so later tests in this process see the usual default.
    configure_logging(level="INFO")


# --- Anti-spoofing of the correlation_id log field -----------------------------


async def test_caller_supplied_extra_correlation_id_never_overrides_the_real_context_value(
    security_probe_client: AsyncClient, capsys: pytest.CaptureFixture[str]
) -> None:
    """Checks the *real* emitted log line via ``capsys`` -- see
    ``test_correlation_id.py``'s
    ``test_valid_caller_supplied_id_enriches_a_real_structured_log_record``
    docstring for why re-formatting a ``caplog`` record after the request
    completes would not observe the same correlation-id state."""
    capsys.readouterr()

    response = await security_probe_client.get(
        "/test-only/spoof-probe", headers={_HEADER: "real-context-id-777"}
    )

    assert response.status_code == 200
    assert response.json()["correlation_id"] == "real-context-id-777"

    captured = capsys.readouterr()
    matching_lines = [
        line for line in captured.err.splitlines() if "correlation.spoof.attempt" in line
    ]
    assert len(matching_lines) == 1
    payload = json.loads(matching_lines[0])
    assert payload["correlation_id"] == "real-context-id-777"
    assert payload["correlation_id"] != "SPOOFED"
    assert "SPOOFED" not in matching_lines[0]


# --- Isolated unit-level exception-safety of the middleware's reset path ------
#
# Mirrors backend/tests/api/test_observability_bootstrap.py's
# test_lifespan_logs_application_stopped_even_when_dispose_raises isolation
# style: construct the real production object directly (never through the
# full app/TestClient), supply a fake downstream that raises, and assert
# both that the exception propagates unchanged and that cleanup still ran.
# This is required because the app's existing catch-all Exception handler
# (backend/app/api/v1/errors.py) converts every exception to a normal
# Response *before* it can ever reach this middleware's own call_next --
# so a full-stack request could never actually exercise this branch.


class _NeverCalledApp:
    """A minimal ASGI app double. ``_CorrelationIdMiddleware.dispatch()`` is
    invoked directly in the tests below and never calls ``self.app`` --
    this double exists only to satisfy ``BaseHTTPMiddleware.__init__``'s
    required ``app`` parameter, and asserts if it is ever actually invoked.
    """

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        raise AssertionError("the wrapped ASGI app must never be invoked by dispatch() directly")


def _build_fake_request(header_value: bytes) -> Request:
    scope: Scope = {
        "type": "http",
        "method": "GET",
        "path": "/test-only/exception-path",
        "headers": [(b"x-request-id", header_value)],
        "query_string": b"",
    }
    return Request(scope)


async def _raising_call_next(request: Request) -> Response:
    raise RuntimeError("downstream failure")


async def test_middleware_reset_runs_on_exception_path_restoring_prior_none() -> None:
    """Fresh-``None`` case: proves the ``try/finally`` reset genuinely runs
    even when the downstream call raises, restoring the pre-call state
    (``None``), and that the exception itself propagates unchanged."""
    middleware = _CorrelationIdMiddleware(app=_NeverCalledApp())
    request = _build_fake_request(b"exception-path-id-one")
    assert get_correlation_id() is None

    with pytest.raises(RuntimeError, match="downstream failure"):
        await middleware.dispatch(request, _raising_call_next)

    assert get_correlation_id() is None


async def test_middleware_reset_runs_on_exception_path_restoring_prior_sentinel() -> None:
    """Pre-set-sentinel case: proves ``.reset(token)`` restores the exact
    prior value (not merely ``None``) even on the exception path."""
    middleware = _CorrelationIdMiddleware(app=_NeverCalledApp())
    request = _build_fake_request(b"exception-path-id-two")

    token = _set_correlation_id("PRE_EXISTING_SENTINEL")
    try:
        with pytest.raises(RuntimeError, match="downstream failure"):
            await middleware.dispatch(request, _raising_call_next)

        assert get_correlation_id() == "PRE_EXISTING_SENTINEL"
    finally:
        _reset_correlation_id(token)

    assert get_correlation_id() is None
