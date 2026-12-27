"""Real-subprocess startup-configuration sanitization tests for the Phase 13
MCP server entry point (``backend/scripts/run_mcp_server.py``; Task
13D.2-P0, ADR-0020 D16's bounded-error discipline applied at the MCP
process boundary).

Unlike ``test_run_mcp_server_entry_point.py`` (in-process ``main()`` calls
under ``capsys``), every case here launches the REAL entry point as its own
subprocess (``python -m scripts.run_mcp_server``, cwd ``backend/``), exactly
as an MCP client would, and inspects the actual exit code, stdout, and
stderr. Every configuration value is a synthetic, secret-like sentinel --
the policy under test is that the MCP entry point never reflects a raw
configuration value, a DSN, a credential, or a traceback in any startup
error.

**Windows-safe process handling:** ``subprocess.run`` with
``stdin=DEVNULL`` (a server that unexpectedly started would read EOF and
exit, never block), ``capture_output=True`` (``communicate()`` drains both
pipes, so no full-pipe deadlock), and a bounded ``timeout`` (on expiry
``subprocess.run`` kills and reaps the child). Argument lists only -- never
a shell string.
"""

import os
import subprocess
import sys
from pathlib import Path

from scripts import run_mcp_server

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_TIMEOUT_SECONDS = 30.0
_MAX_STDERR_LENGTH = 300

_CONFIG_ENV_VARS = ("LOG_LEVEL", "REPOSITORY_BACKEND", "DATABASE_URL")

_LOG_LEVEL_SENTINEL = "SECRET_SENTINEL_LOGLEVEL"
_REPOSITORY_BACKEND_SENTINEL = "SECRET_SENTINEL_pw=hunter2"
_DSN_PASSWORD_SENTINEL = "SECRET_SENTINEL_DB_PASSWORD"
_DSN_HOST_SENTINEL = "sentinel-host.invalid"


def _run_entry_point(env_overrides: dict[str, str]) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key not in _CONFIG_ENV_VARS}
    env.update(env_overrides)
    return subprocess.run(
        [sys.executable, "-m", "scripts.run_mcp_server"],
        cwd=str(_BACKEND_DIR),
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_TIMEOUT_SECONDS,
        check=False,
    )


def _assert_bounded_startup_failure(
    result: subprocess.CompletedProcess[str], forbidden: tuple[str, ...]
) -> str:
    assert result.returncode == 1
    assert result.stdout == ""
    assert "Traceback" not in result.stderr
    for value in forbidden:
        assert value not in result.stderr
    message = result.stderr.strip()
    assert "\n" not in message
    assert len(message) <= _MAX_STDERR_LENGTH
    return message


def test_invalid_log_level_is_bounded_with_no_traceback_and_no_reflection() -> None:
    """Primary Task 13D.2-P0 regression: ``configure_logging()`` (and so
    ``get_log_level()``) previously ran before ``main()``'s error boundary,
    so an invalid ``LOG_LEVEL`` escaped as a raw traceback echoing the
    supplied value."""
    result = _run_entry_point({"LOG_LEVEL": _LOG_LEVEL_SENTINEL})

    message = _assert_bounded_startup_failure(result, (_LOG_LEVEL_SENTINEL,))
    assert message.startswith("configuration_error:")
    assert message == run_mcp_server._INVALID_LOG_LEVEL_MESSAGE


def test_invalid_repository_backend_is_bounded_with_no_reflection() -> None:
    result = _run_entry_point({"REPOSITORY_BACKEND": _REPOSITORY_BACKEND_SENTINEL})

    message = _assert_bounded_startup_failure(
        result, (_REPOSITORY_BACKEND_SENTINEL, "hunter2", "SECRET_SENTINEL")
    )
    assert message.startswith("configuration_error:")
    assert message == run_mcp_server._INVALID_REPOSITORY_BACKEND_MESSAGE


def test_postgres_backend_without_database_url_is_bounded_and_actionable() -> None:
    result = _run_entry_point({"REPOSITORY_BACKEND": "postgres"})

    message = _assert_bounded_startup_failure(result, ())
    assert message.startswith("configuration_error:")
    assert message == run_mcp_server._INVALID_DATABASE_URL_MESSAGE
    assert "DATABASE_URL" in message
    assert "postgresql+asyncpg://" in message


def test_wrong_scheme_database_url_never_reflects_the_dsn_or_password() -> None:
    dsn = f"postgresql://synthetic_user:{_DSN_PASSWORD_SENTINEL}@{_DSN_HOST_SENTINEL}:5432/db"
    result = _run_entry_point({"REPOSITORY_BACKEND": "postgres", "DATABASE_URL": dsn})

    message = _assert_bounded_startup_failure(
        result, (dsn, _DSN_PASSWORD_SENTINEL, _DSN_HOST_SENTINEL, "synthetic_user")
    )
    assert message.startswith("configuration_error:")
    assert message == run_mcp_server._INVALID_DATABASE_URL_MESSAGE


def test_malformed_asyncpg_database_url_maps_to_the_fixed_generic_message() -> None:
    """A correctly-schemed but malformed DSN passes ``get_database_url()``
    and only fails later, inside engine construction (a ``ValueError`` whose
    raw text would name the malformed component) -- it must still surface
    only as the fixed, generic startup message."""
    dsn = (
        f"postgresql+asyncpg://synthetic_user:{_DSN_PASSWORD_SENTINEL}"
        f"@{_DSN_HOST_SENTINEL}:not-a-port/db"
    )
    result = _run_entry_point({"REPOSITORY_BACKEND": "postgres", "DATABASE_URL": dsn})

    message = _assert_bounded_startup_failure(
        result, (dsn, _DSN_PASSWORD_SENTINEL, _DSN_HOST_SENTINEL, "not-a-port")
    )
    assert message == run_mcp_server._GENERIC_STARTUP_ERROR_MESSAGE
