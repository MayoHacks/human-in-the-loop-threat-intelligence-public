"""Structured operational logging package (Phase 12 Tasks 12B/12C;
ADR-0019).

Public surface is deliberately small -- only what ``app.api.app`` and
``backend/scripts/_shared.py`` actually need: ``configure_logging`` (called
once per process at startup), ``get_logger`` (one logger per component),
``log_event`` (the uniform, ``component``-carrying call-site helper), and
``get_correlation_id`` (Task 12C; read-only access to the active per-
request correlation id, ``None`` outside a request context). The
``context`` module's setter/reset/generation/validation helpers are
deliberately not re-exported here -- ``app.api.app``'s middleware imports
them directly from ``app.observability.context``, keeping this package's
public surface limited to what any caller may safely use.

See ``app.observability.logging`` and ``app.observability.context`` for the
full implementation and each module's own docstring for this package's
architectural constraints.
"""

from app.observability.context import get_correlation_id
from app.observability.logging import configure_logging, get_logger, log_event

__all__ = ["configure_logging", "get_correlation_id", "get_logger", "log_event"]
