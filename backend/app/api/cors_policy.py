"""The dashboard's CORS allow-list and the scan token header name, as fixed constants.

Moved out of ``app.api.app`` so the scan routes can check the exact ``Origin`` against the same
list the CORS middleware uses (ADR-0032 D9) without importing the application factory. These are
architectural constants, not settings: nothing in the environment can widen them (ADR-0018 D9).
``app.api.app`` re-exports them under its old ``_DASHBOARD_*`` names.

ADR-0018 amendment (Phase 19, 19D): the allowed request headers gain exactly one, the scan token
header. The origins and the methods are unchanged (the cancel route is a ``POST``, a verb already
allowed), and credentials stay off.
"""

SCAN_TOKEN_HEADER = "X-Scan-Token"
"""The one header the page sends on a scan request. Never ``*``; never echoed from a request."""

DASHBOARD_ORIGINS: tuple[str, ...] = ("http://127.0.0.1:5173", "http://localhost:5173")
DASHBOARD_ALLOWED_METHODS: tuple[str, ...] = ("GET", "POST")
DASHBOARD_ALLOWED_HEADERS: tuple[str, ...] = ("Accept", "Content-Type", SCAN_TOKEN_HEADER)
