"""The scan routes (ADR-0032 D7, D9; ADR-0018 amendment, Phase 19 work item 19D).

Six routes under ``/api/v1/network/scan``. **Every one** passes the same protections, in this
order, before it reads a body or does anything else, and a failure is recorded in the scan record
by its fixed reason code only:

1. the mode must be ``active`` (otherwise ``404``, like the other network routes);
2. layer 1: the connection is from the loopback interface and the ``Host`` header names a local
   host (this also blocks DNS rebinding);
3. layer 2: ``Origin`` is exactly one of the dashboard's origins, and a request with a body
   declares ``application/json``;
4. layer 3 (all but the token and status routes): the per-session token in ``X-Scan-Token``;
5. layer 4: ``start`` also needs the attestation and is refused while a scan is running (the
   scan manager, ADR-0032 D5, D7).

========  ======================  =======================================================
Method    Path (under /scan)      What it does
========  ======================  =======================================================
GET       /token                  the per-session token (layers 1 and 2 only)
GET       /status                 the current or last job, and nothing else (1 and 2)
GET       /attempts               the scan record's attempts, newest first (1 and 2)
GET       /detect                 is Nmap usable, which networks may be scanned (1 to 3)
POST      /start                  start one scan: ``{profile, target, attested}`` (1 to 4)
POST      /cancel                 stop the running scan; body ``{}`` (1 to 3)
========  ======================  =======================================================

Nothing here parses a body before the protections run, a body over 1 KiB is refused unread past the
limit, and the routes never return an address or name from a scan: only a state, counts, a fixed
task label, the validated target network the person chose, and an import identifier. The routes are
synchronous (the scan manager blocks briefly while it looks for Nmap).

The peer address and ``Host`` are read through ``app.state.scan_peer_reader`` so tests can supply
them; the default reads the real connection and never a forwarding header.
"""

import json
from collections.abc import Callable, Coroutine
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.routing import APIRoute
from starlette.types import Message

from app.api.cors_policy import DASHBOARD_ORIGINS, SCAN_TOKEN_HEADER
from app.api.v1.schemas.network_scan import (
    ScanAttemptDto,
    ScanAttemptsResponse,
    ScanCancelRequest,
    ScanDetectResponse,
    ScanJob,
    ScanProfileInfo,
    ScanStartRequest,
    ScanStatusResponse,
    ScanTokenResponse,
)
from app.netobs import reader
from app.netscan import guards
from app.netscan.errors import RefusalReason, ScanRequestRefusedError
from app.netscan.manager import JobStatus, ScanManager
from app.netscan.profiles import PROFILES

MAX_BODY_BYTES = 1024
"""A start or cancel body is a few dozen bytes; anything over this is refused."""
_ATTEMPT_LIMIT = 50

PeerReader = Callable[[Request], tuple[str | None, str | None]]


def default_peer_reader(request: Request) -> tuple[str | None, str | None]:
    """The real connection's peer address and the ``Host`` header (``None`` if it is repeated).

    This application never reads a forwarding header. Uvicorn's own proxy-headers feature can
    rewrite the client address from ``X-Forwarded-For`` when the connecting peer is one it trusts
    (by default only ``127.0.0.1``, which can only make a request look *less* local); run the
    server with ``--no-proxy-headers`` when scanning is enabled and never set
    ``FORWARDED_ALLOW_IPS`` (``docs/local-network-data.md``)."""
    peer = request.client.host if request.client is not None else None
    hosts = request.headers.getlist("host")  # exactly one Host header, or none is accepted
    return peer, hosts[0] if len(hosts) == 1 else None


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _manager(request: Request) -> ScanManager:
    """The scan manager, or ``404`` unless the mode is active now and the application started in
    ``active`` mode (the mode is fixed at startup; the routes answer per request)."""
    reader.require_active_mode()
    manager: ScanManager | None = getattr(request.app.state, "scan_manager", None)
    if manager is None:
        raise reader.ScanDisabledError
    return manager


def _enforce(request: Request, *, token: bool, body: bool) -> ScanManager:
    """Layers 1 to 3 for one request. A failure is recorded by reason code only, then raised."""
    manager = _manager(request)
    try:
        peer, host = request.app.state.scan_peer_reader(request)
        guards.check_peer(peer)
        guards.check_host(host)
        guards.check_origin(request.headers.getlist("origin"), DASHBOARD_ORIGINS)
        if body:
            guards.check_json_content_type(request.headers.get("content-type"))
        if token:
            request.app.state.scan_token.check(request.headers.get(SCAN_TOKEN_HEADER))
    except ScanRequestRefusedError as exc:
        if exc.reason is not None:
            manager.record_refusal(exc.reason)
        raise
    return manager


def _replayed(request: Request, body: bytes) -> Request:
    """A request with the same scope whose body is already read: ``body`` is delivered once."""
    delivered = False

    async def receive() -> Message:
        nonlocal delivered
        if delivered:
            return {"type": "http.disconnect"}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(request.scope, receive)


def _refuse(manager: ScanManager, reason: RefusalReason) -> ScanRequestRefusedError:
    manager.record_refusal(reason)
    return ScanRequestRefusedError(reason)


async def _read_json_object(request: Request, manager: ScanManager) -> bytes:
    """The body, read only up to ``MAX_BODY_BYTES`` and required to be one JSON object."""
    declared = request.headers.get("content-length", "")
    if declared.isascii() and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise _refuse(manager, "body_too_large")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_BODY_BYTES:
            raise _refuse(manager, "body_too_large")
    try:
        value = json.loads(bytes(body))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise _refuse(manager, "body_invalid") from None
    if not isinstance(value, dict):
        raise _refuse(manager, "body_invalid")
    return bytes(body)


def _guarded(*, token: bool, body: bool) -> type[APIRoute]:
    """A route class whose handler enforces the protections **before** FastAPI reads or parses any
    body, then (for a body) reads it with the size cap and checks it is a JSON object."""

    class _GuardedRoute(APIRoute):
        def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
            original = super().get_route_handler()

            async def handler(request: Request) -> Response:
                manager = _enforce(request, token=token, body=body)
                if body:
                    data = await _read_json_object(request, manager)
                    return await original(_replayed(request, data))
                return await original(request)

            return handler

    return _GuardedRoute


router = APIRouter(prefix="/network/scan", tags=["network-scan"])
_read = APIRouter(route_class=_guarded(token=False, body=False))
_read_with_token = APIRouter(route_class=_guarded(token=True, body=False))
_write = APIRouter(route_class=_guarded(token=True, body=True))


def _job(status: JobStatus) -> ScanJob:
    return ScanJob(
        scan_id=status.scan_id,
        state=status.state,
        profile=status.profile,
        elapsed_seconds=round(status.elapsed_seconds, 1),
        task=status.task,
        task_percent=status.task_percent,
        remaining_seconds=status.remaining_seconds,
        hosts_found=status.hosts_found,
        import_id=status.import_sha256,
        cancel_requested=status.cancel_requested,
        failure=status.failure,
        exit_code=status.exit_code,
    )


def _manager_of(request: Request) -> ScanManager:
    manager: ScanManager = request.app.state.scan_manager
    return manager


@_read.get("/token", response_model=ScanTokenResponse)
def get_scan_token(request: Request, response: Response) -> ScanTokenResponse:
    """The per-session token. A page on another origin cannot read this response (CORS names only
    the dashboard's origins), and a request without the dashboard's ``Origin`` never gets here."""
    _no_store(response)
    return ScanTokenResponse(token=request.app.state.scan_token.value)


@_read.get("/status", response_model=ScanStatusResponse)
def get_scan_status(request: Request, response: Response) -> ScanStatusResponse:
    _no_store(response)
    status = _manager_of(request).status()
    return ScanStatusResponse(job=_job(status) if status is not None else None)


@_read.get("/attempts", response_model=ScanAttemptsResponse)
def get_scan_attempts(request: Request, response: Response) -> ScanAttemptsResponse:
    """The scan record's attempts, newest first. The attempt that is running now is ``running``;
    a start with no finish that is not running is ``interrupted``."""
    _no_store(response)
    manager = _manager_of(request)
    current = manager.status()
    running = current.scan_id if current is not None and current.state in _ACTIVE_STATES else None
    attempts: list[ScanAttemptDto] = []
    for item in reversed(manager.attempts()):
        try:
            started = datetime.fromisoformat(item.started_at)
            finished = datetime.fromisoformat(item.finished_at) if item.finished_at else None
        except ValueError:
            continue
        attempts.append(
            ScanAttemptDto(
                scan_id=item.scan_id,
                started_at=started,
                finished_at=finished,
                profile=item.profile,
                target=item.target,
                nmap_version=item.nmap_version,
                outcome="running" if item.scan_id == running else item.outcome,
                import_id=item.import_sha256,
            )
        )
        if len(attempts) >= _ATTEMPT_LIMIT:
            break
    return ScanAttemptsResponse(attempts=tuple(attempts))


_ACTIVE_STATES = frozenset({"running", "importing", "assessing"})


@_read_with_token.get("/detect", response_model=ScanDetectResponse)
def detect_scan(request: Request, response: Response) -> ScanDetectResponse:
    """Whether Nmap is usable and which networks may be scanned. Runs ``nmap --version`` and
    ``nmap --iflist`` (local, nothing is sent) and starts no scan."""
    _no_store(response)
    found = _manager_of(request).detect()
    return ScanDetectResponse(
        nmap_available=found.unavailable_reason is None,
        nmap_version=found.nmap_version,
        unavailable_reason=found.unavailable_reason,
        targets=found.targets,
        uses_configured_ranges=found.uses_configured_ranges,
        profiles=tuple(
            ScanProfileInfo(
                name=p.name,
                top_ports=p.top_ports,
                overall_timeout_minutes=p.overall_timeout_seconds // 60,
            )
            for p in PROFILES.values()
        ),
    )


@_write.post("/start", response_model=ScanJob, status_code=202)
def start_scan(body: ScanStartRequest, request: Request, response: Response) -> ScanJob:
    """Starts one scan, or refuses with a fixed reason. Everything about the request (the profile,
    the target, the attestation) is validated by the scan manager, so a refusal is recorded."""
    _no_store(response)
    started = _manager_of(request).start(body.profile, body.target, attested=body.attested)
    return _job(started)


@_write.post("/cancel", response_model=ScanJob)
def cancel_scan(body: ScanCancelRequest, request: Request, response: Response) -> ScanJob:
    """Stops the running scan. Once it has finished and is being saved it is too late."""
    del body
    _no_store(response)
    return _job(_manager_of(request).cancel())


router.include_router(_read)
router.include_router(_read_with_token)
router.include_router(_write)
