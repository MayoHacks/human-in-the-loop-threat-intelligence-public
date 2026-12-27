"""Entry point for the local Phase 13 MCP stdio server (Task 13B; ADR-0020).

Configures this codebase's existing structured logging
(``app.observability.configure_logging``), constructs the process-lifetime
MCP runtime, serves it over stdio until the peer disconnects, and disposes
owned resources in a ``finally``. Never starts FastAPI/uvicorn or any
network listener -- this is a local stdio subprocess only (ADR-0020 D1).

Exactly one ``asyncio.run(...)`` call, at true top level (inside ``main()``,
itself only ever called from the ``if __name__ == "__main__":`` guard) --
this process owns its own asyncio event loop, entirely separate from any
FastAPI/uvicorn process (ADR-0020 D13).

The import of ``app.mcp.server`` (and, transitively, the optional ``mcp``
SDK) is deliberately deferred to inside ``_run()`` -- itself only reached
from inside ``asyncio.run(...)`` inside ``main()``'s own ``try`` block --
so that a missing ``mcp`` SDK install surfaces as this script's own
concise, actionable ``stderr`` message and a non-zero exit, never a raw
``ModuleNotFoundError`` traceback.

**Startup configuration errors never reflect raw values (Task 13D.2-P0).**
``LOG_LEVEL``, ``REPOSITORY_BACKEND``, and (postgres mode only)
``DATABASE_URL`` are validated by ``_validate_startup_configuration()``
before the event loop starts, via the same ``app.config`` getters the
runtime itself uses. Each known failure maps to one fixed, non-interpolating
``configuration_error: ...`` message defined below -- never the getter's own
``RuntimeError`` text, which may embed the caller-supplied value. Any later
failure (including a ``RuntimeError``) maps only to the fixed generic
startup message.
"""

import asyncio
import sys
from typing import NoReturn

from app.config import get_database_url, get_repository_backend
from app.observability import configure_logging

_MCP_SDK_MISSING_MESSAGE = (
    "The optional 'mcp' package is not installed in this environment. "
    "Install it via `uv sync --extra mcp` (or `pip install '.[mcp]'`) "
    "before running this script."
)
_GENERIC_STARTUP_ERROR_MESSAGE = (
    "An internal error occurred while starting the MCP server."
)
_INVALID_LOG_LEVEL_MESSAGE = (
    "configuration_error: invalid LOG_LEVEL; must be one of "
    "CRITICAL, DEBUG, ERROR, INFO, WARNING."
)
_INVALID_REPOSITORY_BACKEND_MESSAGE = (
    "configuration_error: invalid REPOSITORY_BACKEND; must be one of memory, postgres."
)
_INVALID_DATABASE_URL_MESSAGE = (
    "configuration_error: DATABASE_URL is unset or invalid; REPOSITORY_BACKEND=postgres "
    "requires a 'postgresql+asyncpg://' connection string."
)


def _fail(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    sys.exit(1)


def _validate_startup_configuration() -> None:
    """Validates every ``app.config`` value this server reads at startup,
    before the event loop starts, mapping each known ``RuntimeError`` to a
    fixed message. ``configure_logging()``'s only ``RuntimeError`` source is
    ``app.config.get_log_level()``'s own validation."""
    try:
        configure_logging()
    except RuntimeError:
        _fail(_INVALID_LOG_LEVEL_MESSAGE)
    try:
        backend = get_repository_backend()
    except RuntimeError:
        _fail(_INVALID_REPOSITORY_BACKEND_MESSAGE)
    if backend == "postgres":
        try:
            get_database_url()
        except RuntimeError:
            _fail(_INVALID_DATABASE_URL_MESSAGE)


async def _run() -> None:
    from app.mcp.server import run_server

    await run_server()


def main() -> None:
    _validate_startup_configuration()
    try:
        asyncio.run(_run())
    except ModuleNotFoundError:
        _fail(_MCP_SDK_MISSING_MESSAGE)
    except Exception:
        _fail(_GENERIC_STARTUP_ERROR_MESSAGE)


if __name__ == "__main__":
    main()
