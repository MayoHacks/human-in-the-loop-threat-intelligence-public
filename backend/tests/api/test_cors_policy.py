"""CORS policy tests (Phase 10 Task 10B; ADR-0018 D9; methods widened by
Task 10E.2 -- ADR-0018 D9 amendment note, docs/adr/0018-...md).

Task 10E.2 widens ``_DASHBOARD_ALLOWED_METHODS`` from ``["GET"]`` to
``["GET", "POST"]`` -- exactly one new verb, for the one already-existing
``POST /api/v1/assessments/{assessment_id}/reviews`` HumanReview-completion
route Task 10E's browser mutation UI will call. Origins, headers, and
``allow_credentials=False`` are unchanged. This file tests the CORS
*method-list* policy itself (via the always-``GET``-only ``/health`` route,
routing-agnostic by design -- see the rest of this docstring below); it does
not test the reviews route's own request/response contract (see
``tests/api/test_http_review_workflow.py``) or prove that POST is
*restricted* to exactly that one route (CORS enforces origin/method/header
shape only, never a specific path -- the frontend's own approved-mutation
API-client design is what bounds POST to one route, not this backend
configuration).

Behavior-level HTTP assertions only -- these prove what a real browser
would observe on the wire, not ``starlette.middleware.cors.CORSMiddleware``
internals. Uses the existing ``api_client``/``api_app`` fixtures
(``backend/tests/api/conftest.py``); ``httpx.AsyncClient`` already supports
arbitrary request headers, including ``Origin`` and the
``Access-Control-Request-*`` preflight headers, over its in-process
``ASGITransport`` -- no bound port, no real browser required.

**One empirically-verified deviation from a literal, naive reading of the
approved policy, recorded here rather than silently worked around:**
Starlette's ``CORSMiddleware`` (installed version 1.3.1) always unions the
configured ``allow_headers`` with its own internal
``SAFELISTED_HEADERS`` constant (``Accept``, ``Accept-Language``,
``Content-Language``, ``Content-Type`` -- the Fetch spec's CORS-safelisted
request headers, which a browser already sends without triggering a
preflight in the first place) before computing the
``Access-Control-Allow-Headers`` preflight response value. This is
Starlette's own unconditional behavior, not something
``backend/app/api/app.py``'s ``_DASHBOARD_ALLOWED_HEADERS = ["Accept",
"Content-Type"]`` constant can suppress or opt out of -- so the actual
``access-control-allow-headers`` preflight response value is `"Accept,
Accept-Language, Content-Language, Content-Type"`, not merely the two
explicitly configured headers. This was confirmed by direct inspection of
``starlette/middleware/cors.py`` and by an in-process reproduction before
this test file was written, per this task's explicit instruction to verify
actual installed-version behavior rather than assume it. It does not
widen the backend's own configured policy (the two extra headers are
CORS-safelisted browser defaults, not an attacker-controlled allowance),
and it does not affect the never-echo-an-attacker-supplied-header
guarantee this test file still verifies directly (case 9 below).
"""

from httpx import AsyncClient

_APPROVED_ORIGIN_LOOPBACK_IP = "http://127.0.0.1:5173"
_APPROVED_ORIGIN_LOOPBACK_HOST = "http://localhost:5173"
_DISALLOWED_ORIGIN = "http://evil.example"

# The exact, empirically-verified preflight Access-Control-Allow-Headers
# value -- Starlette's own SAFELISTED_HEADERS unioned with this project's
# configured ``_DASHBOARD_ALLOWED_HEADERS`` (see module docstring above).
_EXPECTED_PREFLIGHT_ALLOW_HEADERS = {
    "Accept",
    "Accept-Language",
    "Content-Language",
    "Content-Type",
    # ADR-0018 amendment (Phase 19, 19D): the one header the scan routes need, the session token.
    "X-Scan-Token",
}


async def test_get_health_with_approved_loopback_ip_origin_echoes_that_origin(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get("/health", headers={"Origin": _APPROVED_ORIGIN_LOOPBACK_IP})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == _APPROVED_ORIGIN_LOOPBACK_IP


async def test_get_health_with_approved_localhost_origin_echoes_that_origin(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get("/health", headers={"Origin": _APPROVED_ORIGIN_LOOPBACK_HOST})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == _APPROVED_ORIGIN_LOOPBACK_HOST


async def test_get_health_with_unapproved_origin_carries_no_cors_header(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get("/health", headers={"Origin": _DISALLOWED_ORIGIN})

    # The request still succeeds at the HTTP level (CORS governs whether a
    # browser script may *read* the response, not whether the server
    # answers it at all) -- but no Access-Control-Allow-Origin header is
    # ever attached for an origin outside the allow-list, so a browser
    # enforcing CORS blocks script access to the response body.
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


async def test_no_response_ever_carries_a_wildcard_allow_origin(
    api_client: AsyncClient,
) -> None:
    responses = [
        await api_client.get("/health"),
        await api_client.get("/health", headers={"Origin": _APPROVED_ORIGIN_LOOPBACK_IP}),
        await api_client.get("/health", headers={"Origin": _APPROVED_ORIGIN_LOOPBACK_HOST}),
        await api_client.get("/health", headers={"Origin": _DISALLOWED_ORIGIN}),
        await api_client.request(
            "OPTIONS",
            "/health",
            headers={
                "Origin": _APPROVED_ORIGIN_LOOPBACK_IP,
                "Access-Control-Request-Method": "GET",
            },
        ),
    ]

    for response in responses:
        assert response.headers.get("access-control-allow-origin") != "*"


async def test_no_response_ever_carries_allow_credentials_true(
    api_client: AsyncClient,
) -> None:
    responses = [
        await api_client.get("/health"),
        await api_client.get("/health", headers={"Origin": _APPROVED_ORIGIN_LOOPBACK_IP}),
        await api_client.get("/health", headers={"Origin": _DISALLOWED_ORIGIN}),
        await api_client.request(
            "OPTIONS",
            "/health",
            headers={
                "Origin": _APPROVED_ORIGIN_LOOPBACK_IP,
                "Access-Control-Request-Method": "GET",
            },
        ),
    ]

    for response in responses:
        assert "access-control-allow-credentials" not in response.headers


def _allowed_methods_from(response: object) -> set[str]:
    header = response.headers["access-control-allow-methods"]  # type: ignore[attr-defined]
    return {method.strip() for method in header.split(",")}


# The exact, empirically-verified (Starlette 1.3.1
# ``CORSMiddleware.preflight_response``) set of methods this backend now
# grants for the two approved dashboard origins, since Task 10E.2 -- present
# verbatim on *every* preflight response for an approved origin, success or
# failure, because Starlette precomputes this header once from the full
# configured ``allow_methods`` list rather than echoing only the requested
# method. This is exactly why a request for one allowed method (e.g. GET)
# still reveals every other allowed method (e.g. POST) in its own response
# header -- there is no way to grant one method without that grant being
# visible to a probe for a different method.
_EXPECTED_PREFLIGHT_ALLOW_METHODS = {"GET", "POST"}


async def test_preflight_from_approved_origin_requesting_get_succeeds(
    api_client: AsyncClient,
) -> None:
    response = await api_client.request(
        "OPTIONS",
        "/health",
        headers={
            "Origin": _APPROVED_ORIGIN_LOOPBACK_IP,
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    allowed_methods = _allowed_methods_from(response)
    assert allowed_methods == _EXPECTED_PREFLIGHT_ALLOW_METHODS
    assert allowed_methods.isdisjoint({"PUT", "PATCH", "DELETE"})


async def test_preflight_from_approved_origin_requesting_post_is_granted(
    api_client: AsyncClient,
) -> None:
    """Task 10E.2: POST is now granted for the two approved dashboard
    origins -- the minimal widening this checkpoint authorizes, for exactly
    the existing ``POST /api/v1/assessments/{assessment_id}/reviews`` route.
    This test asserts only the CORS *method-list* grant (via the
    routing-agnostic ``/health`` probe, matching this file's existing
    convention); it does not exercise the reviews route's own request/
    response contract (see ``tests/api/test_http_review_workflow.py``)."""
    response = await api_client.request(
        "OPTIONS",
        "/health",
        headers={
            "Origin": _APPROVED_ORIGIN_LOOPBACK_IP,
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 200
    allowed_methods = _allowed_methods_from(response)
    assert allowed_methods == _EXPECTED_PREFLIGHT_ALLOW_METHODS
    assert allowed_methods.isdisjoint({"PUT", "PATCH", "DELETE"})


async def test_preflight_from_approved_origin_requesting_put_is_not_granted(
    api_client: AsyncClient,
) -> None:
    response = await api_client.request(
        "OPTIONS",
        "/health",
        headers={
            "Origin": _APPROVED_ORIGIN_LOOPBACK_IP,
            "Access-Control-Request-Method": "PUT",
        },
    )

    allowed_methods = _allowed_methods_from(response)
    assert "PUT" not in allowed_methods
    # Starlette's CORSMiddleware treats a requested method outside
    # allow_methods as a preflight failure -- 400, not 200 -- proving PUT
    # remains unreachable from an approved-origin browser caller, not
    # merely undeclared.
    assert response.status_code == 400


async def test_preflight_from_approved_origin_requesting_patch_is_not_granted(
    api_client: AsyncClient,
) -> None:
    response = await api_client.request(
        "OPTIONS",
        "/health",
        headers={
            "Origin": _APPROVED_ORIGIN_LOOPBACK_IP,
            "Access-Control-Request-Method": "PATCH",
        },
    )

    allowed_methods = _allowed_methods_from(response)
    assert "PATCH" not in allowed_methods
    assert response.status_code == 400


async def test_preflight_from_approved_origin_requesting_delete_is_not_granted(
    api_client: AsyncClient,
) -> None:
    response = await api_client.request(
        "OPTIONS",
        "/health",
        headers={
            "Origin": _APPROVED_ORIGIN_LOOPBACK_IP,
            "Access-Control-Request-Method": "DELETE",
        },
    )

    allowed_methods = _allowed_methods_from(response)
    assert "DELETE" not in allowed_methods
    assert response.status_code == 400


async def test_preflight_from_disallowed_origin_is_not_authorized(
    api_client: AsyncClient,
) -> None:
    response = await api_client.request(
        "OPTIONS",
        "/health",
        headers={
            "Origin": _DISALLOWED_ORIGIN,
            "Access-Control-Request-Method": "GET",
        },
    )

    # Starlette short-circuits a disallowed-origin preflight with 400 --
    # a materially different shape than case 3's disallowed-simple-request
    # path (which returns the underlying route's normal 200 with the CORS
    # header simply omitted). Both paths agree on one invariant: no
    # Access-Control-Allow-Origin header is ever granted to a disallowed
    # origin.
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


async def test_preflight_from_disallowed_origin_requesting_post_is_not_authorized(
    api_client: AsyncClient,
) -> None:
    """Task 10E.2: confirms the newly-granted POST method is still bounded
    by the unchanged, two-item origin allow-list -- widening the method
    list does not widen the origin list. Mirrors
    ``test_preflight_from_disallowed_origin_is_not_authorized`` above,
    substituting the newly-approved verb for the pre-existing one."""
    response = await api_client.request(
        "OPTIONS",
        "/health",
        headers={
            "Origin": _DISALLOWED_ORIGIN,
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


async def test_preflight_allow_headers_never_echoes_an_attacker_supplied_header(
    api_client: AsyncClient,
) -> None:
    approved_response = await api_client.request(
        "OPTIONS",
        "/health",
        headers={
            "Origin": _APPROVED_ORIGIN_LOOPBACK_IP,
            "Access-Control-Request-Method": "GET",
        },
    )
    assert approved_response.status_code == 200
    granted_headers = {
        header.strip()
        for header in approved_response.headers["access-control-allow-headers"].split(",")
    }
    # Exact content: only the CORS-safelisted browser defaults, unioned
    # with this project's own configured allow-list (see module docstring)
    # -- never a broader or attacker-influenced set.
    assert granted_headers == _EXPECTED_PREFLIGHT_ALLOW_HEADERS

    attacker_response = await api_client.request(
        "OPTIONS",
        "/health",
        headers={
            "Origin": _APPROVED_ORIGIN_LOOPBACK_IP,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "X-Attacker-Header",
        },
    )
    # An attacker-supplied Access-Control-Request-Headers value is never
    # granted or echoed back -- the preflight itself fails.
    assert attacker_response.status_code == 400
    if "access-control-allow-headers" in attacker_response.headers:
        granted = {
            header.strip()
            for header in attacker_response.headers["access-control-allow-headers"].split(",")
        }
        assert "X-Attacker-Header" not in granted


# --- Task 12C: correlation-id middleware does not widen CORS ----------------
#
# ADR-0019 D8 requires a CORS-non-widening regression test for Task 12C's
# ``_CorrelationIdMiddleware`` (``backend/app/api/app.py``), registered
# *after* ``CORSMiddleware`` in ``create_app()`` so it becomes the outer
# layer (see that class's own docstring for the empirically-verified
# Starlette last-added-is-outermost ordering this depends on). The CORS
# configuration itself (``_DASHBOARD_ORIGINS``, ``_DASHBOARD_ALLOWED_METHODS``,
# ``_DASHBOARD_ALLOWED_HEADERS``, ``allow_credentials=False``) is completely
# unmodified by Task 12C -- these tests prove that on the wire, through the
# real ``api_client`` fixture with both middlewares active, not by
# re-inspecting hand-copied constants in isolation. ``_HEADER`` matches the
# canonical header-name constant already established in
# ``backend/tests/api/test_correlation_id.py``.

_HEADER = "X-Request-ID"


async def test_approved_origin_request_with_correlation_id_preserves_the_cors_grant(
    api_client: AsyncClient,
) -> None:
    """The outer ``_CorrelationIdMiddleware`` does not suppress, corrupt, or
    otherwise interfere with the inner ``CORSMiddleware``'s response for an
    approved origin, and vice versa: a real request carrying both an
    ``Origin`` header and a caller-supplied ``X-Request-ID`` header still
    gets exactly this file's existing baseline CORS grant (origin echoed,
    no credentials grant) *and* the correlation id is echoed exactly, with
    the response body completely unchanged."""
    response = await api_client.get(
        "/health",
        headers={
            "Origin": _APPROVED_ORIGIN_LOOPBACK_IP,
            _HEADER: "cors-and-correlation-id-001",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == _APPROVED_ORIGIN_LOOPBACK_IP
    assert response.headers[_HEADER] == "cors-and-correlation-id-001"
    assert response.json() == {"status": "ok"}
    # Mirrors test_no_response_ever_carries_allow_credentials_true above --
    # unchanged even on this new combined request shape.
    assert "access-control-allow-credentials" not in response.headers


async def test_correlation_id_header_is_never_exposed_via_access_control_expose_headers(
    api_client: AsyncClient,
) -> None:
    """The correlation id is physically present on the wire as a raw
    response header (a same-origin dashboard response header is visible to
    the browser by default, with no CORS exposure needed) but is never
    specially granted via ``Access-Control-Expose-Headers`` -- confirming
    the deliberate Task 12C design choice recorded alongside
    ``_CORRELATION_ID_HEADER`` in ``backend/app/api/app.py`` (never added to
    ``expose_headers``, which this module never configures at all)."""
    response = await api_client.get(
        "/health",
        headers={
            "Origin": _APPROVED_ORIGIN_LOOPBACK_IP,
            _HEADER: "expose-headers-probe-002",
        },
    )

    assert response.status_code == 200
    assert _HEADER in response.headers
    assert "access-control-expose-headers" not in response.headers


async def test_preflight_requesting_the_correlation_id_header_is_not_granted(
    api_client: AsyncClient,
) -> None:
    """``X-Request-ID`` is not in ``_DASHBOARD_ALLOWED_HEADERS`` (``Accept``,
    ``Content-Type``) nor in Starlette's own ``SAFELISTED_HEADERS`` union
    (see this file's module docstring), so a preflight naming it as an
    ``Access-Control-Request-Headers`` value is never granted -- empirically
    the identical 400-failure shape this file's own
    ``test_preflight_allow_headers_never_echoes_an_attacker_supplied_header``
    already establishes for a different non-allow-listed header name. The
    named invariant this test exists to prove either way: ``X-Request-ID``
    is never present in whatever ``access-control-allow-headers`` value (if
    any) comes back -- it is never granted as a browser-sendable
    cross-origin request header, regardless of Task 12C's own middleware
    sitting outside ``CORSMiddleware`` in the stack."""
    response = await api_client.request(
        "OPTIONS",
        "/health",
        headers={
            "Origin": _APPROVED_ORIGIN_LOOPBACK_IP,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": _HEADER,
        },
    )

    assert response.status_code == 400
    if "access-control-allow-headers" in response.headers:
        granted = {
            header.strip()
            for header in response.headers["access-control-allow-headers"].split(",")
        }
        assert _HEADER not in granted


# --- Task 12D: /ready does not widen CORS ------------------------------------
#
# ADR-0019 D8 requires a CORS-non-widening regression test for Task 12D's new
# `/ready` route (`backend/app/api/v1/routes/readiness.py`) as well. This
# proves, through a real request with both middlewares active, that `/ready`
# receives exactly the same CORS grant `/health` already receives for an
# approved origin -- no widening of `_DASHBOARD_ORIGINS`,
# `_DASHBOARD_ALLOWED_METHODS`, `_DASHBOARD_ALLOWED_HEADERS`, or
# `allow_credentials` was introduced merely by adding this route.


async def test_get_ready_with_approved_origin_gets_the_same_cors_grant_as_health(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get("/ready", headers={"Origin": _APPROVED_ORIGIN_LOOPBACK_IP})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == _APPROVED_ORIGIN_LOOPBACK_IP
    assert "access-control-allow-credentials" not in response.headers
