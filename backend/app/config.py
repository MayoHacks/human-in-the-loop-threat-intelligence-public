"""Environment-variable configuration for repository backend selection
(Phase 3B; ADR-0009).

This module only reads and validates environment strings -- it never
constructs a FastAPI app, an engine, a session, or any other object with a
lifecycle to manage (that wiring lives in ``app.api.app.create_app``, which
calls the functions here). Keeping it this narrow means backend selection
can be unit-tested with nothing more than ``monkeypatch.setenv``.

``REPOSITORY_BACKEND`` selection is deliberately explicit rather than
inferred from ``DATABASE_URL`` being present: an operator (or a stray
environment variable left over from another project) setting
``DATABASE_URL`` must never silently flip a deployment into PostgreSQL
mode. PostgreSQL is only ever used when ``REPOSITORY_BACKEND=postgres`` is
set on purpose.
"""

import os
from pathlib import Path
from typing import Literal

from app.analyst.errors import (
    PromptTemplateNotFoundError,
    UnknownAnalystProviderError,
    UntrustedPromptTemplatePathError,
)

RepositoryBackend = Literal["memory", "postgres"]

_VALID_BACKENDS: frozenset[RepositoryBackend] = frozenset({"memory", "postgres"})
_ASYNCPG_SCHEME = "postgresql+asyncpg://"

_DEFAULT_ARTIFACT_ROOT = Path(__file__).resolve().parents[1] / ".artifacts" / "models"
"""``backend/.artifacts/models``, computed relative to this file rather than
the process's current working directory, so the default is identical
whether a script/app is launched from the repository root or from
``backend/`` -- already covered by ``.gitignore``'s ``backend/.artifacts/``
entry (ADR-0012 Task #7)."""


def get_repository_backend() -> RepositoryBackend:
    """Reads ``REPOSITORY_BACKEND`` from the environment.

    Defaults to ``"memory"`` when unset. Raises ``RuntimeError`` if set to
    any value other than ``"memory"`` or ``"postgres"`` -- there is no
    silent fallback for a typo'd or unsupported backend name.
    """
    raw = os.environ.get("REPOSITORY_BACKEND", "memory")
    if raw not in _VALID_BACKENDS:
        raise RuntimeError(
            f"Invalid REPOSITORY_BACKEND={raw!r}; must be one of "
            f"{sorted(_VALID_BACKENDS)!r}."
        )
    return raw


def get_database_url() -> str:
    """Reads ``DATABASE_URL`` from the environment.

    Raises ``RuntimeError`` if the variable is unset or does not start with
    the ``postgresql+asyncpg://`` scheme this project's asyncpg-only driver
    setup requires -- a wrong driver scheme is a configuration mistake this
    must catch immediately, not one SQLAlchemy is left to fail on later with
    a less clear error. There is no default connection string: this
    project's data is synthetic-only, and there is no "convenient default"
    PostgreSQL instance to point at.
    """
    raw = os.environ.get("DATABASE_URL")
    if not raw:
        raise RuntimeError(
            "DATABASE_URL is unset. Set it to a "
            f"{_ASYNCPG_SCHEME!r}-scheme connection string to run against "
            "PostgreSQL."
        )
    if not raw.startswith(_ASYNCPG_SCHEME):
        raise RuntimeError(
            f"DATABASE_URL must start with {_ASYNCPG_SCHEME!r}; got a URL "
            "with a different scheme. This project only supports the "
            "asyncpg driver."
        )
    return raw


def get_artifact_root() -> Path:
    """Reads ``ARTIFACT_ROOT`` from the environment -- the explicit,
    trusted runtime configuration for where durable model-artifact bytes
    live (ADR-0012 Task #7). No credential of any kind is required.

    Defaults to ``backend/.artifacts/models`` when unset -- a local
    development/capstone default, not a production model-registry path
    (see ``docs/model-governance.md``). Creates the directory (``mkdir
    -p``-style; never overwrites or removes an existing directory) if it
    does not already exist, then returns its resolved, absolute path.

    Fails loudly and immediately -- never on the first artifact read/write
    -- if the configured path exists but is not a plain directory (e.g. a
    regular file) or is itself a symlink: a durable artifact root must be a
    real, unambiguous directory this process fully owns.
    """
    raw = os.environ.get("ARTIFACT_ROOT")
    root = Path(raw) if raw else _DEFAULT_ARTIFACT_ROOT
    resolved = root.resolve()
    if resolved.exists() and resolved.is_symlink():
        raise RuntimeError(
            f"ARTIFACT_ROOT={resolved} is a symlink; configure ARTIFACT_ROOT to point "
            "directly at a real directory, not a symlink to one."
        )
    if resolved.exists() and not resolved.is_dir():
        raise RuntimeError(
            f"ARTIFACT_ROOT={resolved} exists but is not a directory; configure "
            "ARTIFACT_ROOT to point at a directory (existing or not-yet-created)."
        )
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


# --- Phase 6 analyst provider configuration (ADR-0014, Task 6A) ---

AnalystProviderName = Literal["deterministic", "anthropic"]

_VALID_ANALYST_PROVIDERS: frozenset[AnalystProviderName] = frozenset({"deterministic", "anthropic"})

_ANALYST_PROMPTS_DIR = Path(__file__).resolve().parents[0] / "analyst" / "prompts"
"""``backend/app/analyst/prompts``, computed relative to this file rather
than the process's current working directory -- the same rationale as
``_DEFAULT_ARTIFACT_ROOT`` above. Note this uses ``parents[0]`` (this
file's own directory, ``backend/app``), not ``parents[1]`` as
``_DEFAULT_ARTIFACT_ROOT`` uses for ``backend/.artifacts`` -- ``app.analyst``
is a subpackage of ``app`` itself, one level shallower than
``backend/.artifacts``, which sits beside (not inside) ``app``. Every
prompt-template path resolved by ``get_analyst_prompt_template_path()``
must fall inside this directory; no
arbitrary/untrusted prompt-file loading is ever permitted."""

_DEFAULT_ANALYST_PROMPT_TEMPLATE_PATH = _ANALYST_PROMPTS_DIR / "analyst_v1.txt"
"""Task 6B owns the actual ``analyst_v1.txt`` template content; this
constant only names the default resolution target."""


def get_analyst_provider() -> AnalystProviderName:
    """Reads ``ANALYST_PROVIDER`` from the environment.

    Defaults to ``"deterministic"`` when unset. Raises
    ``UnknownAnalystProviderError`` for any other value -- provider
    selection is explicit opt-in only, never inferred from
    ``ANTHROPIC_API_KEY``'s presence.
    """
    raw = os.environ.get("ANALYST_PROVIDER", "deterministic")
    if raw not in _VALID_ANALYST_PROVIDERS:
        raise UnknownAnalystProviderError(raw)
    return raw


def get_anthropic_api_key() -> str | None:
    """Reads ``ANTHROPIC_API_KEY`` from the environment. No default.

    Returns ``None`` when unset -- this function never raises; callers
    that require the key (``AnthropicAnalystProvider`` construction) raise
    ``AnthropicCredentialMissingError`` themselves when this returns
    ``None`` and ``anthropic`` is the selected provider.
    """
    return os.environ.get("ANTHROPIC_API_KEY") or None


def get_analyst_model_id() -> str | None:
    """Reads ``ANALYST_MODEL_ID`` from the environment. No default.

    Returns ``None`` when unset; callers that require it raise
    ``AnthropicModelIdMissingError`` themselves.
    """
    return os.environ.get("ANALYST_MODEL_ID") or None


def get_analyst_prompt_template_path() -> Path:
    """Reads ``ANALYST_PROMPT_TEMPLATE_PATH`` from the environment.

    Defaults to ``backend/app/analyst/prompts/analyst_v1.txt`` when unset.
    Raises ``UntrustedPromptTemplatePathError`` if the resolved path falls
    outside ``backend/app/analyst/prompts/``; raises
    ``PromptTemplateNotFoundError`` if the resolved (and confined) path
    does not exist as a file. Never permits arbitrary/untrusted
    prompt-file loading.
    """
    raw = os.environ.get("ANALYST_PROMPT_TEMPLATE_PATH")
    path = Path(raw) if raw else _DEFAULT_ANALYST_PROMPT_TEMPLATE_PATH
    resolved = path.resolve()
    confined_root = _ANALYST_PROMPTS_DIR.resolve()
    try:
        resolved.relative_to(confined_root)
    except ValueError:
        raise UntrustedPromptTemplatePathError(str(resolved)) from None
    if not resolved.is_file():
        raise PromptTemplateNotFoundError(str(resolved))
    return resolved


# --- Phase 12 observability configuration (ADR-0019, Task 12B) ---

_VALID_LOG_LEVELS: frozenset[str] = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


def get_log_level() -> str:
    """Reads ``LOG_LEVEL`` from the environment.

    Defaults to ``"INFO"`` when unset. Accepts the standard Python
    ``logging`` level names -- ``DEBUG``/``INFO``/``WARNING``/``ERROR``/
    ``CRITICAL`` -- case-insensitively; the value is upper-cased before
    validation, and the returned value is always the canonical upper-case
    form. Raises ``RuntimeError`` for any other value -- there is no silent
    fallback for a typo'd log level, mirroring
    ``get_repository_backend()``/``get_database_url()`` above.
    """
    raw = os.environ.get("LOG_LEVEL", "INFO").upper()
    if raw not in _VALID_LOG_LEVELS:
        raise RuntimeError(
            f"Invalid LOG_LEVEL={raw!r}; must be one of {sorted(_VALID_LOG_LEVELS)!r}."
        )
    return raw
