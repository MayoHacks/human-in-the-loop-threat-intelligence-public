"""HTTP-level tests for Phase 12 Task 12C's request-correlation-id
middleware (ADR-0019 D4, D6-D8): ``_CorrelationIdMiddleware`` in
``backend/app/api/app.py``.

Uses the existing ``api_client``/``api_app`` fixtures
(``backend/tests/api/conftest.py``) for the majority of these tests, since
the behavior under test (header echo/generation/validation, body
stability, sequencing, error-path interaction) is entirely observable
through the existing ``GET /health``/``GET /api/v1/assessments``/
``GET /api/v1/assessments/{id}`` routes -- no new production route is
needed for most of this file.

A minority of tests need to observe *structured-log* enrichment
(``correlation_id`` inside a formatted ``JsonFormatter`` record) during a
real request. Since no existing production route calls ``log_event()``
mid-request, this file registers a small test-only route directly on a
locally built ``FastAPI`` app instance (via ``create_app()`` +
``app.add_api_route(...)``), entirely inside this test file -- never inside
any ``backend/app/`` production module, and never part of the real
application's OpenAPI schema (a fresh app is built per test that needs it,
not the shared ``api_app``/``api_client`` fixtures).

**One empirically-verified deviation from a literal assumption about wire
transmissibility, recorded here rather than silently worked around**
(mirroring this repo's own established discipline, e.g.
``test_cors_policy.py``'s module docstring): this project's installed
httpx version, sending a request over an in-process ``ASGITransport`` with
a plain ``dict`` of headers, does **not** reject most "invalid" header
values at construction time -- empty string, whitespace, control
characters, CR/LF, and values well over 64 characters are all successfully
sent as real header bytes and observed by the server exactly as sent. Only
a **non-ASCII** header value raises ``UnicodeEncodeError`` inside httpx
itself, since httpx encodes a plain-``dict``-supplied header value as
ASCII before it is ever handed to a transport. This means every invalid
case in this file except the non-ASCII one is tested as a genuine,
wire-transmitted inbound header (not merely a claim about what a byte
stream "could" contain); the non-ASCII case alone is tested by calling
``is_valid_correlation_id()`` directly, with its own docstring explaining
why. None of this demonstrates what a non-HTTP-library client (a raw
socket, a non-conforming proxy) might transmit -- only what this project's
own real test client actually sends and this middleware actually does with
it.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient

from app.adapters.memory import build_in_memory_repository_bundle
from app.api.app import create_app
from app.observability import get_correlation_id, get_logger, log_event
from app.observability.context import is_valid_correlation_id

_HEADER = "X-Request-ID"


def _assert_is_uuid4(value: str) -> None:
    parsed = uuid.UUID(value, version=4)
    assert str(parsed) == value


def _build_app_with_log_probe_route() -> FastAPI:
    """A fresh app, isolated from every other test's fixtures, with one
    additional test-only route that calls the real ``get_logger()``/
    ``log_event()`` path mid-request -- so a captured ``caplog`` record can
    be checked for real ``JsonFormatter`` enrichment. Registered only on
    this locally built instance, never on any shared fixture or production
    module."""
    app = create_app(repositories=build_in_memory_repository_bundle())

    async def log_probe(request: Request) -> dict[str, str | None]:
        logger = get_logger("correlation-probe")
        log_event(logger, "correlation.probe.check", component="test")
        return {"correlation_id": get_correlation_id()}

    app.add_api_route("/test-only/log-probe", log_probe, methods=["GET"])
    return app


@pytest.fixture
async def probe_client() -> AsyncIterator[AsyncClient]:
    app = _build_app_with_log_probe_route()
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


# --- Basic echo / generation ------------------------------------------------


async def test_valid_caller_supplied_id_is_echoed_exactly(api_client: AsyncClient) -> None:
    response = await api_client.get("/health", headers={_HEADER: "caller-supplied-id-123"})

    assert response.status_code == 200
    assert response.headers[_HEADER] == "caller-supplied-id-123"


async def test_missing_header_generates_a_fresh_uuid4_and_request_succeeds(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    _assert_is_uuid4(response.headers[_HEADER])


async def test_valid_caller_supplied_id_enriches_a_real_structured_log_record(
    probe_client: AsyncClient, capsys: pytest.CaptureFixture[str]
) -> None:
    """Uses ``capsys`` (not ``caplog``) to observe the *real* emitted JSON
    line, for a subtle, empirically-discovered reason:
    ``JsonFormatter.format()`` calls ``context.get_correlation_id()`` fresh
    on every call (by design -- it is never memoized on the record), and
    the correlation-id ``ContextVar`` is already reset back to its
    pre-request value by the time this test function resumes after
    ``await``ing the response. Re-formatting a ``caplog``-captured record
    *after* the request has finished would therefore observe ``None``
    (correlation_id absent) even though the real, request-time emission
    correctly included it -- ``capsys`` captures that real, request-time
    ``DynamicStreamHandler`` output directly, exactly as
    ``test_configure_logging_is_idempotent_and_does_not_duplicate_handlers_or_output``
    (``tests/unit/observability/test_logging.py``) already does."""
    capsys.readouterr()  # drain any output from earlier in this test's setup

    response = await probe_client.get(
        "/test-only/log-probe", headers={_HEADER: "structured-log-id-456"}
    )

    assert response.status_code == 200
    assert response.headers[_HEADER] == "structured-log-id-456"
    assert response.json()["correlation_id"] == "structured-log-id-456"

    captured = capsys.readouterr()
    matching_lines = [
        line for line in captured.err.splitlines() if "correlation.probe.check" in line
    ]
    assert len(matching_lines) == 1
    payload = json.loads(matching_lines[0])
    assert payload["correlation_id"] == "structured-log-id-456"


# --- Invalid-value handling --------------------------------------------------

_INVALID_HEADER_CASES: dict[str, str] = {
    "empty_string": "",
    "whitespace_only": "   ",
    "leading_trailing_whitespace": "  abc123  ",
    "control_characters": "abc\x07def",
    "over_64_chars": "a" * 100,
    "forbidden_punctuation": "abc def!",
    "cr_lf_log_injection_attempt": "abc\r\nINJECTED_LOG_RECORD=true",
}


@pytest.mark.parametrize(
    "value", _INVALID_HEADER_CASES.values(), ids=_INVALID_HEADER_CASES.keys()
)
async def test_invalid_caller_supplied_id_is_replaced_with_a_generated_uuid4(
    api_client: AsyncClient, value: str
) -> None:
    response = await api_client.get("/health", headers={_HEADER: value})

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    generated = response.headers[_HEADER]
    _assert_is_uuid4(generated)
    assert generated != value
    if value:
        # Skipped for the empty-string case, where "value not in generated"
        # would be vacuously true of any string and prove nothing.
        assert value not in generated


def test_non_ascii_value_is_rejected_by_validation_directly() -> None:
    """A non-ASCII header value cannot be sent as a real wire header by
    this project's installed httpx client when supplied as a plain
    ``dict`` (it raises ``UnicodeEncodeError`` at header-construction time
    -- empirically confirmed, see this module's own docstring), so this
    case is tested directly against ``is_valid_correlation_id()`` instead
    of over HTTP."""
    assert is_valid_correlation_id("abcédef") is False
    assert is_valid_correlation_id("漢字") is False


async def test_duplicate_header_is_treated_as_invalid_and_a_fresh_id_is_generated(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get(
        "/health",
        headers=[(_HEADER, "duplicate-value-one"), (_HEADER, "duplicate-value-two")],
    )

    assert response.status_code == 200
    generated = response.headers[_HEADER]
    _assert_is_uuid4(generated)
    assert generated not in {"duplicate-value-one", "duplicate-value-two"}


# --- Reuse / sequencing semantics -------------------------------------------


async def test_same_valid_id_is_accepted_across_two_sequential_requests(
    api_client: AsyncClient,
) -> None:
    """No uniqueness/nonce semantics: reusing a valid caller-supplied id
    across separate requests is legitimate and always accepted."""
    reused_id = "reused-sequential-id-001"

    first = await api_client.get("/health", headers={_HEADER: reused_id})
    second = await api_client.get("/health", headers={_HEADER: reused_id})

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.headers[_HEADER] == reused_id
    assert second.headers[_HEADER] == reused_id


async def test_request_without_id_after_an_explicit_id_request_gets_its_own_fresh_id(
    api_client: AsyncClient,
) -> None:
    first = await api_client.get("/health", headers={_HEADER: "explicit-id-999"})
    assert first.headers[_HEADER] == "explicit-id-999"

    second = await api_client.get("/health")
    generated = second.headers[_HEADER]
    _assert_is_uuid4(generated)
    assert generated != "explicit-id-999"


# --- Error-path interaction ---------------------------------------------------


async def test_404_error_envelope_carries_header_but_no_correlation_id_in_body(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get(
        f"/api/v1/assessments/{uuid4()}", headers={_HEADER: "error-probe-id"}
    )

    assert response.status_code == 404
    assert response.headers[_HEADER] == "error-probe-id"
    body = response.json()
    assert body["code"] == "record_not_found"
    assert isinstance(body["message"], str) and body["message"]
    assert "correlation_id" not in body


# --- Body-stability regression ------------------------------------------------


async def test_health_body_is_unchanged_aside_from_the_new_header(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert _HEADER in response.headers


async def test_assessments_list_body_is_unchanged_aside_from_the_new_header(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get("/api/v1/assessments")

    assert response.status_code == 200
    assert response.json() == []
    assert _HEADER in response.headers


# --- Concurrency isolation -----------------------------------------------------


async def test_concurrent_requests_do_not_cross_contaminate_correlation_ids() -> None:
    """Two concurrent requests, each supplying a distinct valid id, are
    forced to genuinely overlap in-flight via an ``asyncio.Barrier`` (not a
    sleep) inside a test-only route: neither request's handler can proceed
    past the barrier until *both* have already reached it, proving both
    were simultaneously in-flight before either's correlation id is read
    back and returned."""
    barrier = asyncio.Barrier(2)
    app = create_app(repositories=build_in_memory_repository_bundle())

    async def barrier_probe(request: Request) -> dict[str, str | None]:
        before = get_correlation_id()
        await barrier.wait()
        after = get_correlation_id()
        return {"before": before, "after": after}

    app.add_api_route("/test-only/barrier-probe", barrier_probe, methods=["GET"])
    transport = ASGITransport(app=app, raise_app_exceptions=False)

    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response_a, response_b = await asyncio.gather(
            client.get("/test-only/barrier-probe", headers={_HEADER: "concurrent-id-a"}),
            client.get("/test-only/barrier-probe", headers={_HEADER: "concurrent-id-b"}),
        )

    assert response_a.headers[_HEADER] == "concurrent-id-a"
    assert response_b.headers[_HEADER] == "concurrent-id-b"

    body_a = response_a.json()
    body_b = response_b.json()
    assert body_a == {"before": "concurrent-id-a", "after": "concurrent-id-a"}
    assert body_b == {"before": "concurrent-id-b", "after": "concurrent-id-b"}
