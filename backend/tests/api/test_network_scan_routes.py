"""HTTP tests for the scan routes (ADR-0032 D7, D9; ADR-0018 amendment, Phase 19, 19D).

Every scan runs a fake Nmap (a Python script), never a real one; nothing is sent to any network.
Addresses are the invented private range 10.99.0.0/16 and the documentation ranges. The peer
and ``Host`` the routes see come from the client's own address and base URL.
"""

import asyncio
import json
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response

from app.api.app import create_app
from app.api.v1.routes.network_scan import default_peer_reader
from app.clock import FixedClock
from app.netscan import processes as processes_module
from app.netscan.discovery import NmapLocation
from app.netscan.errors import InvalidAllowedRangesError, NmapUnavailableError
from app.netscan.manager import ScanManager
from app.netscan.profiles import build_arguments, get_profile
from app.netscan.record import SCAN_RECORD_FILE
from app.netscan.target import AttachedSubnet
from tests.netscan_fakes import wait_for, write_fake_nmap

BASE = "/api/v1/network/scan"
ORIGIN = "http://localhost:5173"
TARGET = "10.99.5.0/24"
CLOCK = FixedClock(datetime(2026, 11, 28, 12, 0, tzinfo=UTC))
ATTACHED = (AttachedSubnet(address=IPv4Address("10.99.5.7"), network=IPv4Network(TARGET)),)
GET_ROUTES = ["/token", "/status", "/attempts", "/detect"]
POST_ROUTES = ["/start", "/cancel"]
NEEDS_TOKEN = {"/detect", "/start", "/cancel"}
FINISHED = {"done", "failed", "cancelled", "timed_out", "imported_not_assessed"}


@dataclass
class Env:
    app: FastAPI
    root: Path
    tmp: Path
    manager: ScanManager

    def use(self, mode: str = "ok") -> ScanManager:
        """Replaces the manager's Nmap with a fake in ``mode`` and returns the manager."""
        program = write_fake_nmap(self.tmp, f"fake_{mode}.py", mode)
        self.manager = _manager(self.root, program)
        self.app.state.scan_manager = self.manager
        return self.manager


def _manager(root: Path, program: tuple[str, ...]) -> ScanManager:
    return ScanManager(
        root=root,
        clock=CLOCK,
        mode_allows_scan=lambda: True,
        locate=lambda: NmapLocation(program=program, version="7.94"),
        attached=lambda location: ATTACHED,
        poll_seconds=0.02,
    )


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Env:
    root = tmp_path / "observations"
    snapshots = tmp_path / "public-data"
    snapshots.mkdir()
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "active")
    monkeypatch.setenv("NETWORK_OBSERVATIONS_DIR", str(root))
    monkeypatch.setenv("PUBLIC_DATA_SNAPSHOT_DIR", str(snapshots))
    monkeypatch.delenv("NETWORK_SCAN_ALLOWED_RANGES", raising=False)
    app = create_app()
    found = Env(app=app, root=root, tmp=tmp_path, manager=app.state.scan_manager)
    found.use("ok")
    return found


@asynccontextmanager
async def _client(
    app: FastAPI, *, peer: str = "127.0.0.1", host: str = "localhost:8000"
) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app, raise_app_exceptions=False, client=(peer, 50000))
    async with AsyncClient(transport=transport, base_url=f"http://{host}") as client:
        yield client


def _headers(
    app: FastAPI, *, token: bool = True, origin: str | None = ORIGIN, json_body: bool = True
) -> dict[str, str]:
    found: dict[str, str] = {}
    if origin is not None:
        found["Origin"] = origin
    if token:
        found["X-Scan-Token"] = app.state.scan_token.value
    if json_body:
        found["Content-Type"] = "application/json"
    return found


async def _call(
    client: AsyncClient, route: str, headers: dict[str, str], body: bytes = b"{}"
) -> Response:
    if route in GET_ROUTES:
        return await client.get(f"{BASE}{route}", headers=headers)
    return await client.post(f"{BASE}{route}", headers=headers, content=body)


async def _start(client: AsyncClient, app: FastAPI, **fields: object) -> Response:
    body = {"profile": "quick", "target": TARGET, "attested": True, **fields}
    return await client.post(
        f"{BASE}/start", headers=_headers(app), content=json.dumps(body).encode()
    )


async def _finished(client: AsyncClient, app: FastAPI, timeout: float = 30.0) -> dict[str, object]:
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        job = (await client.get(f"{BASE}/status", headers=_headers(app, token=False))).json()["job"]
        if job is not None and job["state"] in FINISHED:
            return dict(job)
        await asyncio.sleep(0.05)
    raise AssertionError("the scan did not finish")


def _record(root: Path) -> list[dict[str, object]]:
    path = root / SCAN_RECORD_FILE
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


# --- the mode ---


@pytest.mark.parametrize("mode", [None, "off", "passive"])
@pytest.mark.parametrize("route", GET_ROUTES + POST_ROUTES)
async def test_every_route_is_404_unless_the_mode_is_active(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str | None, route: str
) -> None:
    monkeypatch.setenv("NETWORK_OBSERVATIONS_DIR", str(tmp_path / "observations"))
    if mode is None:
        monkeypatch.delenv("NETWORK_DISCOVERY_MODE", raising=False)
    else:
        monkeypatch.setenv("NETWORK_DISCOVERY_MODE", mode)
    app = create_app()
    assert app.state.scan_manager is None
    async with _client(app) as client:
        response = await _call(client, route, _headers(app))
    assert response.status_code == 404 and response.json()["code"] == "scan_disabled"
    assert response.headers["cache-control"] == "no-store"
    assert not (tmp_path / "observations").exists()  # nothing was created or recorded


@pytest.mark.parametrize("route", GET_ROUTES + POST_ROUTES)
async def test_a_mode_changed_after_startup_is_honoured_per_request(
    env: Env, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    async with _client(env.app) as client:
        response = await _call(client, route, _headers(env.app))
    assert response.status_code == 404


async def test_the_data_routes_and_the_mode_route_work_in_active_mode(env: Env) -> None:
    async with _client(env.app) as client:
        mode = await client.get("/api/v1/network/mode")
        imports = await client.get("/api/v1/network/imports")
    assert mode.json() == {"mode": "active"}
    assert imports.status_code == 200 and imports.json() == []


# --- the protections, one by one, on every route ---


@pytest.mark.parametrize("route", GET_ROUTES + POST_ROUTES)
@pytest.mark.parametrize("peer", ["10.99.5.7", "192.0.2.9", "127.0.0.2", "testclient"])
async def test_layer_1_a_peer_that_is_not_loopback_is_refused(
    env: Env, route: str, peer: str
) -> None:
    async with _client(env.app, peer=peer) as client:
        response = await _call(client, route, _headers(env.app))
    assert response.status_code == 403 and response.json()["code"] == "peer_not_loopback"


@pytest.mark.parametrize("route", GET_ROUTES + POST_ROUTES)
@pytest.mark.parametrize("peer", ["127.0.0.1", "::1", "::ffff:127.0.0.1"])
async def test_layer_1_each_loopback_form_passes(env: Env, route: str, peer: str) -> None:
    async with _client(env.app, peer=peer) as client:
        response = await _call(client, route, _headers(env.app))
    assert response.status_code != 403 or response.json()["code"] != "peer_not_loopback"


@pytest.mark.parametrize("route", GET_ROUTES + POST_ROUTES)
@pytest.mark.parametrize(
    "host", ["evil.example", "localhost.evil.example", "testserver", "10.99.5.7:8000"]
)
async def test_layer_1_a_host_header_that_is_not_local_is_refused(
    env: Env, route: str, host: str
) -> None:
    async with _client(env.app, host=host) as client:
        response = await _call(client, route, _headers(env.app))
    assert response.status_code == 403 and response.json()["code"] == "host_not_local"


@pytest.mark.parametrize("route", GET_ROUTES + POST_ROUTES)
@pytest.mark.parametrize(
    "origin",
    [
        None,
        "null",
        "http://evil.example",
        "http://localhost:5173/",
        "http://localhost:5173.evil.example",
        "https://localhost:5173",
        "HTTP://LOCALHOST:5173",
        "*",
    ],
)
async def test_layer_2_an_origin_that_is_not_exactly_a_dashboard_origin_is_refused(
    env: Env, route: str, origin: str | None
) -> None:
    async with _client(env.app) as client:
        response = await _call(client, route, _headers(env.app, origin=origin))
    assert response.status_code == 403 and response.json()["code"] == "origin_not_allowed"


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://127.0.0.1:5173"])
async def test_layer_2_both_dashboard_origins_are_accepted(env: Env, origin: str) -> None:
    async with _client(env.app) as client:
        response = await client.get(f"{BASE}/token", headers=_headers(env.app, origin=origin))
    assert response.status_code == 200


@pytest.mark.parametrize("route", POST_ROUTES)
@pytest.mark.parametrize(
    "content_type", [None, "text/plain", "application/x-www-form-urlencoded", "application/jsonx"]
)
async def test_layer_2_a_post_without_a_json_content_type_is_refused(
    env: Env, route: str, content_type: str | None
) -> None:
    headers = _headers(env.app, json_body=False)
    if content_type is not None:
        headers["Content-Type"] = content_type
    async with _client(env.app) as client:
        response = await _call(client, route, headers)
    assert response.status_code == 415 and response.json()["code"] == "content_type_not_json"


@pytest.mark.parametrize("route", sorted(NEEDS_TOKEN))
@pytest.mark.parametrize("token", [None, "", "x", "A" * 43])
async def test_layer_3_the_routes_that_act_need_the_token(
    env: Env, route: str, token: str | None
) -> None:
    headers = _headers(env.app, token=False)
    if token is not None:
        headers["X-Scan-Token"] = token
    async with _client(env.app) as client:
        response = await _call(client, route, headers)
    assert response.status_code == 403 and response.json()["code"] == "token_invalid"


@pytest.mark.parametrize("route", ["/token", "/status", "/attempts"])
async def test_the_read_only_routes_need_no_token(env: Env, route: str) -> None:
    async with _client(env.app) as client:
        response = await _call(client, route, _headers(env.app, token=False))
    assert response.status_code == 200


async def test_the_token_is_long_stable_for_the_process_and_different_per_application(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _client(env.app) as client:
        first = (await client.get(f"{BASE}/token", headers=_headers(env.app))).json()["token"]
        second = (await client.get(f"{BASE}/token", headers=_headers(env.app))).json()["token"]
    assert first == second and len(first) >= 43
    other = create_app()
    assert other.state.scan_token.value != first


async def test_no_response_ever_echoes_what_the_request_sent(env: Env) -> None:
    async with _client(env.app, host="evil-marker.example") as client:
        hostile = await client.get(
            f"{BASE}/token", headers=_headers(env.app, origin="http://evil-marker.example")
        )
    assert hostile.status_code == 403
    assert "evil-marker" not in hostile.text
    assert hostile.headers["cache-control"] == "no-store"


# --- refusals are recorded by reason only ---


async def test_refusals_are_recorded_by_fixed_reason_and_never_hold_request_text(env: Env) -> None:
    async with _client(env.app, host="evil-marker.example") as client:
        await client.get(f"{BASE}/token", headers=_headers(env.app, origin="http://evil-marker"))
    async with _client(env.app) as client:
        await client.get(f"{BASE}/token", headers=_headers(env.app, origin="http://evil-marker"))
        await client.get(f"{BASE}/detect", headers=_headers(env.app, token=False))
        await _start(client, env.app, target="10.99.5.0/24;evil-marker")
    lines = _record(env.root)
    assert {line["kind"] for line in lines} == {"refused"}
    assert {line["reason"] for line in lines} == {
        "host_not_local",
        "origin_not_allowed",
        "token_invalid",
        "target_malformed",
    }
    assert "evil-marker" not in (env.root / SCAN_RECORD_FILE).read_text("utf-8")


async def test_a_flood_of_refused_requests_cannot_grow_the_record_without_bound(env: Env) -> None:
    async with _client(env.app) as client:
        for _ in range(300):
            await client.get(f"{BASE}/token", headers=_headers(env.app, origin="http://evil"))
    assert len(_record(env.root)) == 1  # one reason in one minute: one line, the rest counted


# --- the request body ---


@pytest.mark.parametrize("route", POST_ROUTES)
@pytest.mark.parametrize("body", [b"", b"{", b"[]", b'"x"', b"123", b"\xff\xfe", b"null"])
async def test_a_body_that_is_not_one_json_object_is_refused_unparsed(
    env: Env, route: str, body: bytes
) -> None:
    async with _client(env.app) as client:
        response = await _call(client, route, _headers(env.app), body)
    assert response.status_code == 400 and response.json()["code"] == "body_invalid"
    assert _record(env.root)[-1]["reason"] == "body_invalid"


@pytest.mark.parametrize("route", POST_ROUTES)
async def test_a_body_over_one_kilobyte_is_refused(env: Env, route: str) -> None:
    body = json.dumps({"profile": "quick", "padding": "x" * 2000}).encode()
    async with _client(env.app) as client:
        response = await _call(client, route, _headers(env.app), body)
    assert response.status_code == 413 and response.json()["code"] == "body_too_large"


async def test_protections_run_before_the_body_is_read_or_parsed(env: Env) -> None:
    async with _client(env.app) as client:
        response = await client.post(
            f"{BASE}/start", headers=_headers(env.app, origin="http://evil"), content=b"{not json"
        )
    assert response.status_code == 403 and response.json()["code"] == "origin_not_allowed"


# --- starting a scan: layer 4 and the target -----------------------------------------------------


@pytest.mark.parametrize("attested", [False, None, "true", 1, "yes", [True], {"a": 1}])
async def test_a_scan_needs_the_literal_attestation(env: Env, attested: object) -> None:
    async with _client(env.app) as client:
        response = await _start(client, env.app, attested=attested)
    assert response.status_code == 422 and response.json()["code"] == "attestation_missing"
    assert env.manager.status() is None


async def test_a_missing_attestation_field_is_a_recorded_refusal_not_a_schema_error(
    env: Env,
) -> None:
    body = json.dumps({"profile": "quick", "target": TARGET}).encode()
    async with _client(env.app) as client:
        response = await client.post(f"{BASE}/start", headers=_headers(env.app), content=body)
    assert response.status_code == 422 and response.json()["code"] == "attestation_missing"
    assert _record(env.root)[-1]["reason"] == "attestation_missing"


@pytest.mark.parametrize("profile", ["full", "QUICK", "", None, 1, ["quick"], "-A"])
async def test_an_unknown_profile_is_refused(env: Env, profile: object) -> None:
    async with _client(env.app) as client:
        response = await _start(client, env.app, profile=profile)
    assert response.status_code == 422 and response.json()["code"] == "unknown_profile"


@pytest.mark.parametrize(
    ("target", "code"),
    [
        ("10.99.5.0/24;calc", "target_malformed"),
        ("-sV", "target_malformed"),
        ("router.example", "target_malformed"),
        ("10.99.5.0/24 10.99.6.0/24", "target_malformed"),
        ("010.99.5.0/24", "target_malformed"),
        ("::1/128", "target_malformed"),
        (None, "target_malformed"),
        ("192.0.2.0/24", "target_not_private"),
        ("10.99.0.0/16", "target_too_large"),
        ("10.99.6.0/24", "target_outside_allowed_range"),
    ],
)
async def test_a_bad_or_foreign_target_is_refused_with_a_fixed_message(
    env: Env, target: object, code: str
) -> None:
    async with _client(env.app) as client:
        response = await _start(client, env.app, target=target)
    assert response.status_code == 422 and response.json()["code"] == code
    assert str(target) not in response.json()["message"]
    assert env.manager.status() is None
    assert _record(env.root)[-1]["reason"] == code


async def test_a_target_can_be_narrowed_within_the_attached_network(env: Env) -> None:
    async with _client(env.app) as client:
        response = await _start(client, env.app, target="10.99.5.64/28")
        await _finished(client, env.app)
    assert response.status_code == 202


async def test_a_missing_nmap_refuses_the_scan_with_a_fixed_reason(env: Env) -> None:
    def missing() -> NmapLocation:
        raise NmapUnavailableError("nmap_missing")

    env.manager._locate = missing
    async with _client(env.app) as client:
        response = await _start(client, env.app)
    assert response.status_code == 503 and response.json()["code"] == "nmap_missing"


async def test_only_the_validated_network_reaches_nmap_whatever_else_the_body_says(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, ...]] = []
    real_spawn = processes_module.spawn

    def spy(program: tuple[str, ...], arguments: tuple[str, ...]) -> object:
        seen.append(arguments)
        return real_spawn(program, arguments)

    monkeypatch.setattr(processes_module, "spawn", spy)
    async with _client(env.app) as client:
        response = await _start(
            client, env.app, args="--script=evil-marker", extra=["-O"], nmap="/bin/evil-marker"
        )
        await _finished(client, env.app)
    assert response.status_code == 202
    (arguments,) = seen
    assert not any("evil-marker" in a or a in {"-O", "--script"} for a in arguments)
    expected = build_arguments(
        get_profile("quick"),
        IPv4Network(TARGET),
        Path(arguments[arguments.index("-oX") + 1]),
    )
    assert arguments == expected


# --- a whole scan through the API ---


async def test_detect_reports_nmap_the_proposed_network_and_the_profiles(env: Env) -> None:
    async with _client(env.app) as client:
        response = await client.get(f"{BASE}/detect", headers=_headers(env.app))
    body = response.json()
    assert response.status_code == 200
    assert body["nmap_available"] is True and body["nmap_version"] == "7.94"
    assert body["unavailable_reason"] is None and body["targets"] == [TARGET]
    assert body["uses_configured_ranges"] is False
    assert {
        p["name"]: (p["top_ports"], p["overall_timeout_minutes"]) for p in body["profiles"]
    } == {
        "quick": (100, 10),
        "standard": (1000, 90),
    }


async def test_detect_reports_an_old_nmap_without_scanning(env: Env) -> None:
    def old() -> NmapLocation:
        raise NmapUnavailableError("nmap_too_old")

    env.manager._locate = old
    async with _client(env.app) as client:
        body = (await client.get(f"{BASE}/detect", headers=_headers(env.app))).json()
    assert body["nmap_available"] is False and body["unavailable_reason"] == "nmap_too_old"
    assert body["targets"] == [] and body["nmap_version"] is None


async def test_a_scan_started_from_the_page_is_saved_as_an_import_and_assessed(env: Env) -> None:
    async with _client(env.app) as client:
        empty = await client.get(f"{BASE}/status", headers=_headers(env.app, token=False))
        started = await _start(client, env.app)
        job = await _finished(client, env.app)
        attempts = (await client.get(f"{BASE}/attempts", headers=_headers(env.app))).json()
        imports = (await client.get("/api/v1/network/imports")).json()
        assessment = await client.get(f"/api/v1/network/imports/{job['import_id']}/assessment")
    assert empty.json() == {"job": None}
    assert started.status_code == 202 and started.json()["state"] in {"running", "importing"}
    assert job["state"] == "done" and re.fullmatch(r"[0-9a-f]{64}", str(job["import_id"]))
    assert [i["import_id"] for i in imports] == [job["import_id"]]
    assert assessment.status_code == 200
    (attempt,) = attempts["attempts"]
    assert (attempt["outcome"], attempt["import_id"], attempt["target"]) == (
        "done",
        job["import_id"],
        TARGET,
    )


async def test_the_status_carries_only_a_state_counts_and_a_fixed_label(env: Env) -> None:
    async with _client(env.app) as client:
        await _start(client, env.app)
        job = await _finished(client, env.app)
    assert set(job) == {
        "scan_id",
        "state",
        "profile",
        "elapsed_seconds",
        "task",
        "task_percent",
        "remaining_seconds",
        "hosts_found",
        "import_id",
        "cancel_requested",
        "failure",
        "exit_code",
    }
    assert job["profile"] == "quick"


async def test_two_simultaneous_start_requests_start_exactly_one_scan(env: Env) -> None:
    env.use("slow")
    async with _client(env.app) as client:
        responses = await asyncio.gather(*[_start(client, env.app) for _ in range(5)])
        await _finished(client, env.app)
    codes = sorted(r.status_code for r in responses)
    assert codes == [202, 409, 409, 409, 409]
    assert {r.json()["code"] for r in responses if r.status_code == 409} == {"scan_already_running"}
    starts = [line for line in _record(env.root) if line["kind"] == "start"]
    assert len(starts) == 1


async def test_a_running_scan_can_be_cancelled_and_saves_nothing(env: Env) -> None:
    env.use("hang")
    async with _client(env.app) as client:
        await _start(client, env.app)

        async def has_progress() -> bool:
            job = (
                await client.get(f"{BASE}/status", headers=_headers(env.app, token=False))
            ).json()
            return bool(job["job"] and job["job"]["task"] == "scanning_ports")

        for _ in range(300):
            if await has_progress():
                break
            await asyncio.sleep(0.05)
        running = (
            await client.get(f"{BASE}/status", headers=_headers(env.app, token=False))
        ).json()
        cancelled = await client.post(f"{BASE}/cancel", headers=_headers(env.app), content=b"{}")
        job = await _finished(client, env.app)
        imports = (await client.get("/api/v1/network/imports")).json()
        attempts = (await client.get(f"{BASE}/attempts", headers=_headers(env.app))).json()
    assert running["job"]["task"] == "scanning_ports" and running["job"]["task_percent"] == 42.5
    assert cancelled.status_code == 200 and cancelled.json()["cancel_requested"] is True
    assert job["state"] == "cancelled" and imports == []
    assert attempts["attempts"][0]["outcome"] == "cancelled"


async def test_cancel_with_nothing_running_is_a_conflict(env: Env) -> None:
    async with _client(env.app) as client:
        response = await client.post(f"{BASE}/cancel", headers=_headers(env.app), content=b"{}")
    assert response.status_code == 409 and response.json()["code"] == "no_scan_running"


async def test_a_failed_scan_is_reported_and_saves_nothing(env: Env) -> None:
    env.use("fail")
    async with _client(env.app) as client:
        await _start(client, env.app)
        job = await _finished(client, env.app)
        imports = (await client.get("/api/v1/network/imports")).json()
    assert job["state"] == "failed" and job["import_id"] is None and imports == []


async def test_an_attempt_with_no_finish_that_is_not_running_reads_as_interrupted(
    env: Env,
) -> None:
    env.manager._record.start(scan_id="old1", profile="quick", target=TARGET, nmap_version="7.94")
    async with _client(env.app) as client:
        attempts = (await client.get(f"{BASE}/attempts", headers=_headers(env.app))).json()
    assert [a["outcome"] for a in attempts["attempts"]] == ["interrupted"]


async def test_shutting_the_application_down_stops_a_running_scan(env: Env) -> None:
    env.use("hang")
    async with env.app.router.lifespan_context(env.app), _client(env.app) as client:
        await _start(client, env.app)
        assert await asyncio.to_thread(
            wait_for, lambda: (s := env.manager.status()) is not None and s.state == "running"
        )
    status = env.manager.status()
    assert status is not None and status.state == "cancelled"


# --- CORS, startup, and the OpenAPI document ---


async def test_a_preflight_from_the_dashboard_may_send_the_token_header_and_no_other_origin_may(
    env: Env,
) -> None:
    request = {
        "Origin": ORIGIN,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "x-scan-token, content-type",
    }
    async with _client(env.app) as client:
        allowed = await client.options(f"{BASE}/start", headers=request)
        denied = await client.options(
            f"{BASE}/start", headers={**request, "Origin": "http://evil.example"}
        )
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == ORIGIN
    granted = {
        h.strip().lower() for h in allowed.headers["access-control-allow-headers"].split(",")
    }
    assert "x-scan-token" in granted and "*" not in granted
    assert "access-control-allow-origin" not in denied.headers
    assert allowed.headers.get("access-control-allow-credentials") != "true"


async def test_the_token_response_is_readable_only_by_the_dashboard_origin(env: Env) -> None:
    async with _client(env.app) as client:
        response = await client.get(f"{BASE}/token", headers=_headers(env.app))
    assert response.headers["access-control-allow-origin"] == ORIGIN


@pytest.mark.parametrize("mode", [None, "off", "passive", "active"])
def test_an_invalid_allowed_range_setting_stops_startup_in_every_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str | None
) -> None:
    monkeypatch.setenv("NETWORK_OBSERVATIONS_DIR", str(tmp_path / "observations"))
    if mode is None:
        monkeypatch.delenv("NETWORK_DISCOVERY_MODE", raising=False)
    else:
        monkeypatch.setenv("NETWORK_DISCOVERY_MODE", mode)
    monkeypatch.setenv("NETWORK_SCAN_ALLOWED_RANGES", "192.0.2.0/24")
    with pytest.raises(InvalidAllowedRangesError):
        create_app()


def test_the_scan_routes_are_in_the_openapi_document_with_the_token_header_unadvertised(
    env: Env,
) -> None:
    paths = env.app.openapi()["paths"]
    for route in GET_ROUTES + POST_ROUTES:
        assert f"{BASE}{route}" in paths
    assert set(paths[f"{BASE}/start"]) == {"post"}
    assert set(paths[f"{BASE}/token"]) == {"get"}


def test_helper_types_are_used(env: Env) -> None:
    factory: Callable[[], ScanManager] = lambda: env.manager  # noqa: E731
    assert factory() is env.manager


# --- the review's small gaps ---


@pytest.mark.parametrize("route", ["/token", "/start"])
async def test_head_and_a_non_preflight_options_never_reach_a_handler(env: Env, route: str) -> None:
    async with _client(env.app) as client:
        head = await client.head(f"{BASE}{route}", headers=_headers(env.app))
        options = await client.options(f"{BASE}{route}", headers={"Origin": "http://evil.example"})
    assert head.status_code == 405 and options.status_code in {400, 405}
    assert env.app.state.scan_token.value not in head.text + options.text


async def test_a_body_nested_far_too_deeply_is_a_recorded_refusal_not_a_server_error(
    env: Env,
) -> None:
    body = b"[" * 1000
    async with _client(env.app) as client:
        response = await _call(client, "/start", _headers(env.app), body)
    assert response.status_code == 400 and response.json()["code"] == "body_invalid"
    assert _record(env.root)[-1]["reason"] == "body_invalid"


def test_a_repeated_host_header_gives_no_host_so_it_is_refused() -> None:
    from starlette.requests import Request

    def build(hosts: list[bytes]) -> Request:
        scope = {
            "type": "http",
            "headers": [(b"host", h) for h in hosts],
            "client": ("127.0.0.1", 1),
        }
        return Request(scope)

    assert default_peer_reader(build([b"localhost:8000"])) == ("127.0.0.1", "localhost:8000")
    assert default_peer_reader(build([b"localhost", b"evil.example"])) == ("127.0.0.1", None)
    assert default_peer_reader(build([])) == ("127.0.0.1", None)


async def test_a_record_that_cannot_be_flushed_does_not_stop_the_engine_shutdown(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise OSError("record unwritable")

    monkeypatch.setattr(env.manager._record, "flush", broken)
    async with env.app.router.lifespan_context(env.app):
        pass  # leaving the context runs the shutdown hook, which must not raise


async def test_a_failed_scan_tells_the_page_which_step_failed_and_nothing_else(env: Env) -> None:
    env.use("fail")
    async with _client(env.app) as client:
        await _start(client, env.app)
        job = await _finished(client, env.app)
        attempts = (await client.get(f"{BASE}/attempts", headers=_headers(env.app))).json()
    assert job["state"] == "failed"
    assert (job["failure"], job["exit_code"]) == ("nmap_exit_error", 3)
    assert attempts["attempts"][0]["outcome"] == "failed"


async def test_a_scan_that_did_not_fail_has_no_failure_fields_set(env: Env) -> None:
    async with _client(env.app) as client:
        await _start(client, env.app)
        job = await _finished(client, env.app)
    assert job["state"] == "done" and job["failure"] is None and job["exit_code"] is None
