"""The repository still works with the optional ``mcp`` extra genuinely
absent (Task 13D.2; ADR-0020 D11, D19).

Builds ONE throwaway, module-scoped environment with
``uv sync --frozen --no-dev`` -- no ``mcp`` extra, no dev group (the dev
group itself carries ``mcp``) -- into a temporary directory selected via
``UV_PROJECT_ENVIRONMENT``, with any inherited ``VIRTUAL_ENV`` removed. The
developer's active ``.venv`` is never touched, and ``uv.lock`` is never
modified (``--frozen``).

**Network policy (hard rule):** the sync is OFFLINE ONLY by default --
``--offline`` plus ``--no-python-downloads`` plus ``--python <this
interpreter>``, resolving purely from the local uv cache. There is no
automatic online retry. Online resolution happens only when the developer
or CI explicitly sets ``HITL_ALLOW_NETWORK_TEST_DEPENDENCIES=1``.

**Skip guard:** a skip is permitted ONLY while constructing the isolated
environment -- uv unavailable, the offline sync cannot resolve from the
cache, the sync times out, or the sync otherwise fails. Once construction
succeeds, nothing in this module skips: a present ``mcp``/``mcp_types``,
a missing core dependency, a wrong interpreter, a failing core import, an
entry point that unexpectedly succeeds, a different missing-extra message,
a traceback, or stray stdout all FAIL.

Claims proven here, and only these:

1. In an environment without ``mcp``/``mcp_types``, ``python -c "import
   app.api.app"`` succeeds.
2. In that same environment, ``python -m scripts.run_mcp_server`` exits 1
   with exactly the bounded missing-MCP message on stderr, empty stdout,
   and no traceback.

NOT claimed: that pytest (or any dev tool) is installed there, that the
test suite runs there, that every optional feature works there, or that
dependency resolution is network-independent in general.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest

from scripts import run_mcp_server

_REPO_ROOT = Path(__file__).resolve().parents[3]
_BACKEND_DIR = _REPO_ROOT / "backend"
_NETWORK_OPT_IN_VARIABLE = "HITL_ALLOW_NETWORK_TEST_DEPENDENCIES"
_SYNC_TIMEOUT_SECONDS = 600.0
_PROBE_TIMEOUT_SECONDS = 120.0
_MAX_SKIP_DETAIL = 400

_STRIPPED_VARIABLES = (
    "VIRTUAL_ENV",
    "PYTHONPATH",
    "PYTHONHOME",
    "DATABASE_URL",
    "LOG_LEVEL",
    "REPOSITORY_BACKEND",
)


def _network_opt_in(environ: Mapping[str, str]) -> bool:
    return environ.get(_NETWORK_OPT_IN_VARIABLE) == "1"


def _locate_uv() -> str | None:
    explicit = os.environ.get("UV")
    if explicit and Path(explicit).is_file():
        return explicit
    return shutil.which("uv")


def _sync_command(uv: str, *, allow_network: bool) -> list[str]:
    command = [
        uv,
        "sync",
        "--frozen",
        "--no-dev",
        "--no-python-downloads",
        "--python",
        sys.executable,
    ]
    if not allow_network:
        command.append("--offline")
    return command


def _isolated_environ(extra: dict[str, str] | None = None) -> dict[str, str]:
    environ = {k: v for k, v in os.environ.items() if k not in _STRIPPED_VARIABLES}
    environ["PYTHONNOUSERSITE"] = "1"
    if extra:
        environ.update(extra)
    return environ


def _interpreter_in(venv_dir: Path) -> Path:
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


@dataclass(frozen=True)
class McpFreeEnvironment:
    venv_dir: Path
    python: Path


@pytest.fixture(scope="module")
def mcp_free_environment() -> Iterator[McpFreeEnvironment]:
    uv = _locate_uv()
    if uv is None:
        pytest.skip("uv is not available; cannot construct the isolated MCP-free environment")

    with tempfile.TemporaryDirectory(prefix="hitl-nomcp-", ignore_cleanup_errors=True) as tmp:
        venv_dir = Path(tmp) / "venv"
        assert venv_dir.resolve() != (_REPO_ROOT / ".venv").resolve()
        allow_network = _network_opt_in(os.environ)
        extra = {"UV_PROJECT_ENVIRONMENT": str(venv_dir)}
        if not allow_network:
            extra["UV_OFFLINE"] = "1"
        try:
            completed = subprocess.run(
                _sync_command(uv, allow_network=allow_network),
                cwd=str(_REPO_ROOT),
                env=_isolated_environ(extra),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_SYNC_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            pytest.skip("isolated-environment sync timed out")
        except OSError as exc:
            pytest.skip(f"could not launch uv for isolated-environment sync: {type(exc).__name__}")
        if completed.returncode != 0:
            mode = "network-enabled" if allow_network else "offline"
            detail = completed.stderr.strip()[-_MAX_SKIP_DETAIL:]
            pytest.skip(
                f"{mode} isolated-environment sync failed (rc={completed.returncode}); "
                f"set {_NETWORK_OPT_IN_VARIABLE}=1 to permit online resolution. uv: {detail}"
            )

        # --- construction succeeded: from here on, nothing skips. ---
        python = _interpreter_in(venv_dir)
        assert python.is_file(), "uv sync succeeded but produced no interpreter"
        yield McpFreeEnvironment(venv_dir=venv_dir, python=python)


def _run_in(
    environment: McpFreeEnvironment, args: list[str], extra: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(environment.python), *args],
        cwd=str(_BACKEND_DIR),
        env=_isolated_environ(extra),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_PROBE_TIMEOUT_SECONDS,
        check=False,
    )


# --- network policy (no environment needed) ----------------------------------------


def test_default_sync_command_is_offline_only_and_never_adds_the_mcp_extra() -> None:
    command = _sync_command("uv", allow_network=False)
    assert command[:2] == ["uv", "sync"]
    for flag in ("--frozen", "--no-dev", "--offline", "--no-python-downloads", "--python"):
        assert flag in command
    assert command[command.index("--python") + 1] == sys.executable
    assert not any(arg.startswith("--extra") or arg == "--all-extras" for arg in command)
    assert "mcp" not in command


def test_network_resolution_requires_the_exact_explicit_opt_in() -> None:
    assert _network_opt_in({}) is False
    assert _network_opt_in({_NETWORK_OPT_IN_VARIABLE: "0"}) is False
    assert _network_opt_in({_NETWORK_OPT_IN_VARIABLE: "true"}) is False
    assert _network_opt_in({_NETWORK_OPT_IN_VARIABLE: "1"}) is True
    assert "--offline" not in _sync_command("uv", allow_network=True)


# --- claims, in the constructed environment (never skipped) ------------------------


def test_isolated_environment_genuinely_lacks_mcp_and_has_core_dependencies(
    mcp_free_environment: McpFreeEnvironment,
) -> None:
    probe = (
        "import importlib.util, json, sys\n"
        "names = ['mcp', 'mcp_types', 'fastapi', 'pydantic', 'sqlalchemy', 'asyncpg']\n"
        "print(json.dumps({'prefix': sys.prefix, 'executable': sys.executable,\n"
        "    'found': {n: importlib.util.find_spec(n) is not None for n in names}}))\n"
    )
    completed = _run_in(mcp_free_environment, ["-c", probe])

    assert completed.returncode == 0, completed.stderr
    report = json.loads(completed.stdout)
    assert Path(report["prefix"]).resolve() == mcp_free_environment.venv_dir.resolve()
    assert Path(report["prefix"]).resolve() != Path(sys.prefix).resolve()
    assert report["found"] == {
        "mcp": False,
        "mcp_types": False,
        "fastapi": True,
        "pydantic": True,
        "sqlalchemy": True,
        "asyncpg": True,
    }


def test_core_application_imports_without_the_mcp_extra(
    mcp_free_environment: McpFreeEnvironment,
) -> None:
    completed = _run_in(mcp_free_environment, ["-c", "import app.api.app"])

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout == ""
    assert "Traceback" not in completed.stderr


def test_mcp_entry_point_fails_with_the_exact_bounded_missing_extra_message(
    mcp_free_environment: McpFreeEnvironment,
) -> None:
    completed = _run_in(
        mcp_free_environment,
        ["-m", "scripts.run_mcp_server"],
        extra={"REPOSITORY_BACKEND": "memory"},
    )

    assert completed.returncode == 1
    assert completed.stdout == ""
    assert "Traceback" not in completed.stderr
    assert completed.stderr.strip() == run_mcp_server._MCP_SDK_MISSING_MESSAGE
    assert len(completed.stderr.strip().splitlines()) == 1
