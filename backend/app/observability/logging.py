"""Structured JSON operational logging (Phase 12 Task 12B; ADR-0019 D2, D3,
D19).

This module is a pure, standalone cross-cutting concern: it imports the
standard library's ``logging`` module and exactly one symbol from the rest
of this codebase (``app.config.get_log_level``) -- never
``app.review``/``app.audit``/``app.scoring``/``app.orchestration``/
``app.repositories``/``app.services`` (enforced by
``tests/unit/observability/test_architecture_boundary.py``).

Operational logs written here are diagnostic/operational material only --
they are never a substitute for ``app.audit.record_event()``'s authoritative,
append-only record of governed domain actions (ADR-0019 D2), and no log
statement in this codebase may carry a credential or a raw provider
response (ADR-0019 D3; extends ADR-0014's existing discipline).

Every log record produced through this module carries a fixed, explicit
allowlist of five always-present fields -- ``timestamp``, ``level``,
``logger``, ``event``, ``component`` -- plus two independently conditional
fields, ``correlation_id`` and ``tool_call_id``, each sourced differently and
never conflated:

- ``correlation_id`` (Phase 12 Task 12C; ADR-0019 D4/D6) is present only
  when ``app.observability.context.get_correlation_id()`` returns
  non-``None`` (i.e. only while handling an HTTP request), and always
  absent -- never ``null`` -- otherwise. ``JsonFormatter`` calls
  ``get_correlation_id()`` itself as the sole source for that field; it is
  never read from ``record.extra``/``record.__dict__``/an arbitrary
  ``extra=`` attribute, so no caller can spoof this field via
  ``logger.log(..., extra={"correlation_id": ...})``.
- ``tool_call_id`` (Phase 13 Task 13B; ADR-0020 D14) is present only when
  the caller explicitly passes ``log_event(..., tool_call_id=...)``. Unlike
  ``correlation_id``, it is deliberately sourced from the record's
  ``extra`` attribute (mirroring ``component``'s existing convention) --
  this narrower trust model is acceptable specifically because
  ``log_event()``'s ``tool_call_id`` parameter is typed ``UUID | None``, so
  only a genuine server-generated ``uuid.UUID`` (never an arbitrary
  caller-controlled string) can ever reach it, and a dedicated structural
  test pins the single production call site permitted to supply it. It is
  never an HTTP ``X-Request-ID``/``correlation_id`` -- that identifier
  remains deliberately request-scoped; ``tool_call_id`` is a distinct,
  non-identity, non-auth, non-``AuditEvent``-actor operational-metadata
  concept scoped to MCP tool calls.
"""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, TextIO
from uuid import UUID

from app.config import get_log_level
from app.observability import context

_APP_LOGGER_NAME = "app"
_DEFAULT_COMPONENT = "unknown"


class JsonFormatter(logging.Formatter):
    """Renders one ``logging.LogRecord`` as a single-line JSON object built
    from a fixed, explicit allowlist of five always-present keys:
    ``timestamp`` (UTC, ISO-8601, read at format time -- never
    ``record.created``), ``level`` (``record.levelname``), ``logger``
    (``record.name``), ``event`` (``record.getMessage()``), and
    ``component`` (the extra attribute every 12B call site supplies via
    ``extra={"component": ...}``; ``"unknown"`` is only a defensive
    fallback for a record that omits it) -- plus two independently
    conditional keys, ``correlation_id`` (Task 12C) and ``tool_call_id``
    (Task 13B), each added only when its own source supplies a value; never
    emitted as ``null``.

    ``correlation_id`` is sourced *exclusively* from
    ``context.get_correlation_id()``, called directly by this method --
    never from ``record.extra``/``record.__dict__``/``getattr(record,
    "correlation_id", ...)``. This is a deliberate anti-spoofing design: a
    call site cannot forge this field via ``extra={"correlation_id": ...}``,
    since that value is never consulted.

    ``tool_call_id`` is sourced via ``getattr(record, "tool_call_id", None)``
    -- the same ``extra``-based convention ``component`` already uses --
    added only when ``log_event()``'s own ``tool_call_id: UUID | None``
    parameter (typed, never a free-form string) was supplied. This is a
    narrower trust model than ``correlation_id``'s, deliberately: see this
    module's own docstring for why that asymmetry is acceptable here.

    This formatter deliberately never reads ``record.exc_info``,
    ``record.exc_text``, or ``record.stack_info``, and never dumps
    ``vars(record)``/``record.__dict__`` -- a hard security requirement
    (ADR-0019 D3), not a style choice: an exception's raw text/traceback, or
    an unexpected ``extra`` attribute attached by some other call site,
    must never be able to leak into a log line through this formatter.
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
            "component": getattr(record, "component", _DEFAULT_COMPONENT),
        }
        correlation_id = context.get_correlation_id()
        if correlation_id is not None:
            payload["correlation_id"] = correlation_id
        tool_call_id = getattr(record, "tool_call_id", None)
        if tool_call_id is not None:
            payload["tool_call_id"] = tool_call_id
        return json.dumps(payload, sort_keys=True)


class DynamicStreamHandler(logging.Handler):
    """A ``logging.Handler`` that resolves its output stream fresh on every
    ``emit()`` call via ``stream_factory`` (default ``lambda: sys.stderr``),
    rather than caching a stream reference at construction time the way
    stock ``logging.StreamHandler(stream=...)`` does.

    This is required so the handler keeps writing to the *current*
    ``sys.stderr`` even after pytest's per-test ``capsys`` fixture
    substitutes it mid-session -- ``configure_logging()`` attaches this
    handler only once per process (see its own docstring for why), so a
    handler that cached ``sys.stderr`` at that first call would keep
    writing to a stream long since replaced by a later test.
    """

    def __init__(self, stream_factory: Callable[[], TextIO] = lambda: sys.stderr) -> None:
        super().__init__()
        self._stream_factory = stream_factory

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = self.format(record)
            stream = self._stream_factory()
            stream.write(message + "\n")
            stream.flush()
        except Exception:
            self.handleError(record)


_configured = False


def configure_logging(*, level: str | None = None) -> None:
    """Attaches one ``DynamicStreamHandler``/``JsonFormatter`` pair to the
    dedicated ``"app"`` logger namespace -- never the root logger, and
    never ``uvicorn``/``uvicorn.access``/``uvicorn.error``.

    Idempotent: safe to call many times without attaching a duplicate
    handler or duplicating emitted output -- only the first call in a
    process attaches the handler; every call (including the first) still
    (re)applies the resolved level, so a later call with a different
    ``level`` (or a changed ``LOG_LEVEL`` environment variable, when
    ``level`` is omitted) still takes effect.

    Never sets ``propagate = False`` on the ``"app"`` logger: pytest's
    ``caplog`` fixture needs records to keep propagating to the root logger
    to observe them, and nothing in this module needs propagation
    disabled.

    Sets the ``"app"`` logger's level from ``level`` if given, else from
    ``app.config.get_log_level()``.
    """
    global _configured
    app_logger = logging.getLogger(_APP_LOGGER_NAME)
    resolved_level = level if level is not None else get_log_level()
    app_logger.setLevel(resolved_level)
    if _configured:
        return
    handler = DynamicStreamHandler()
    handler.setFormatter(JsonFormatter())
    app_logger.addHandler(handler)
    _configured = True


def get_logger(component: str) -> logging.Logger:
    """Returns ``logging.getLogger(f"app.{component}")`` -- a child of the
    dedicated ``"app"`` namespace, so it inherits ``configure_logging()``'s
    handler via normal Python logger propagation.
    """
    return logging.getLogger(f"{_APP_LOGGER_NAME}.{component}")


def log_event(
    logger: logging.Logger,
    event: str,
    *,
    component: str,
    level: int = logging.INFO,
    tool_call_id: UUID | None = None,
) -> None:
    """Logs ``event`` as the log record's message at ``level``, always
    attaching ``component`` via ``extra`` so ``JsonFormatter`` can populate
    its fixed ``component`` field -- keeps every Task 12B call site uniform
    and guarantees ``component`` is never omitted by a call this module's
    own callers control.

    ``tool_call_id`` (Phase 13 Task 13B; ADR-0020 D14) is an optional,
    explicitly-typed structured field, never a generic passthrough: when
    supplied, its ``str()`` form is attached via ``extra`` alongside
    ``component`` so ``JsonFormatter`` can populate its own optional
    ``tool_call_id`` key; when omitted (the default), no such key is ever
    added, and every pre-existing call site is unaffected.
    """
    extra: dict[str, Any] = {"component": component}
    if tool_call_id is not None:
        extra["tool_call_id"] = str(tool_call_id)
    logger.log(level, event, extra=extra)
