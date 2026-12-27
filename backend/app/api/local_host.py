"""Answer only requests addressed to this computer.

The API has no login and is meant to be reached only from the machine it runs on. Listening on
``127.0.0.1`` does not by itself keep a web page out: a site whose name is re-pointed at
``127.0.0.1`` (DNS rebinding) reaches the server as if it were same-origin, so CORS does not apply.
Such a request still carries the site's name in ``Host``, so every request is refused unless
``Host`` names ``localhost``, ``127.0.0.1``, or ``[::1]``.

This applies to every path. A refusal under the scan routes is also written to the scan record, as
those routes' own guard does (ADR-0032 D9); that guard still runs behind this one. The rule is
written out here because only the three named API modules may import the scan code; a test keeps
the two copies in step.
"""

import re
from collections.abc import Awaitable, Callable

from starlette import status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.api.v1.mappers.errors import to_error_response

_SCAN_ROUTES = "/api/v1/network/scan/"
_LOCAL_HOST = re.compile(r"(localhost|127\.0\.0\.1|\[::1\])(:[0-9]{1,5})?", re.IGNORECASE)

also_allowed: frozenset[str] = frozenset()
"""Extra exact ``Host`` values. Always empty when the application runs; only the test suite, whose
in-process clients use placeholder names, sets it."""


def is_local_host(host: str | None) -> bool:
    """``localhost``, ``127.0.0.1`` or ``[::1]``, with an optional port."""
    return host is not None and _LOCAL_HOST.fullmatch(host) is not None


class LocalHostMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        hosts = request.headers.getlist("host")  # exactly one, or none is accepted
        host = hosts[0] if len(hosts) == 1 else None
        if host in also_allowed or is_local_host(host):
            return await call_next(request)
        if request.url.path.startswith(_SCAN_ROUTES):
            # Present only when the application started in ``active`` mode.
            manager = getattr(request.app.state, "scan_manager", None)
            if manager is not None:
                manager.record_refusal("host_not_local")
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content=to_error_response(
                "host_not_local", "This API only answers requests addressed to this computer."
            ).model_dump(mode="json"),
            headers={"Cache-Control": "no-store"},
        )
