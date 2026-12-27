"""Every route answers only requests addressed to this computer (DNS rebinding)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api import local_host
from app.api.app import create_app
from app.netscan import guards
from app.netscan.errors import ScanRequestRefusedError


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    # As the application really runs: no placeholder test host is allowed.
    monkeypatch.setattr(local_host, "also_allowed", frozenset())
    return create_app()


@asynccontextmanager
async def _client(app: FastAPI, host: str) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url=f"http://{host}") as client:
        yield client


_ROUTES = [
    ("GET", "/health"),
    ("GET", "/api/v1/network/mode"),
    ("GET", "/api/v1/network/imports"),
    ("POST", "/api/v1/demo/does-not-exist"),
    ("GET", "/openapi.json"),
]


@pytest.mark.parametrize(("method", "path"), _ROUTES)
@pytest.mark.parametrize(
    "host",
    ["evil.example", "localhost.evil.example", "127.0.0.1.evil.example", "testserver", "10.0.0.5"],
)
async def test_a_request_addressed_elsewhere_is_refused(
    app: FastAPI, method: str, path: str, host: str
) -> None:
    async with _client(app, host) as client:
        response = await client.request(method, path)
    assert response.status_code == 403
    assert response.json()["code"] == "host_not_local"


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000", "localhost"])
async def test_a_request_addressed_to_this_computer_passes(app: FastAPI, host: str) -> None:
    async with _client(app, host) as client:
        response = await client.get("/health")
    assert response.status_code == 200


async def test_two_host_headers_are_refused(app: FastAPI) -> None:
    async with _client(app, "localhost:8000") as client:
        response = await client.get(
            "/health", headers=[("host", "localhost:8000"), ("host", "evil.example")]
        )
    assert response.status_code == 403


@pytest.mark.parametrize(
    "host",
    [
        None,
        "",
        "localhost",
        "LOCALHOST:5173",
        "127.0.0.1:8000",
        "[::1]",
        "::1",
        "127.0.0.2",
        "0.0.0.0",
        "localhost:",
        "localhost:123456",
        "localhost ",
        "localhost\n",
        "localhost,evil.example",
        "localhost@evil.example",
        "localhost.evil.example",
        "testserver",
    ],
)
def test_the_rule_matches_the_scan_routes_own_host_check(host: str | None) -> None:
    try:
        guards.check_host(host)
        scan_accepts = True
    except ScanRequestRefusedError:
        scan_accepts = False
    assert local_host.is_local_host(host) is scan_accepts


class _RecordingManager:
    def __init__(self) -> None:
        self.reasons: list[str] = []

    def record_refusal(self, reason: str) -> None:
        self.reasons.append(reason)


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/network/scan/token",
        "/api/v1/network/scan/status/",
        "/api/v1/network/scan/no-such-route",
    ],
)
async def test_scan_paths_are_refused_too_and_the_refusal_is_recorded(
    app: FastAPI, path: str
) -> None:
    manager = _RecordingManager()
    app.state.scan_manager = manager
    async with _client(app, "evil.example") as client:
        response = await client.get(path)

    assert response.status_code == 403
    assert response.json()["code"] == "host_not_local"
    assert response.headers["cache-control"] == "no-store"
    assert "location" not in response.headers
    assert manager.reasons == ["host_not_local"]
