"""Request-correlation-id context storage (Phase 12 Task 12C; ADR-0019 D4,
D6).

**ADR-0019 scope note:** ADR-0019's 12C task-ownership text names only new
middleware in ``backend/app/api/app.py`` and tests in
``backend/tests/api/`` as "owned files." This module exists because the
``ContextVar`` it defines must be importable from both
``app/observability/logging.py`` (the formatter that reads it) and
``app/api/app.py`` (the middleware that sets it) without either module
importing the other -- putting it directly in ``app.py`` would force
``logging.py`` to import from ``app.api.app``, a circular import. This is
an approved planning-time scope clarification, mirroring the same already-
merged precedent for ``app/config.py`` in Task 12B (see the "Phase 12
observability configuration" comment there).

Pure standard library only -- no FastAPI/Starlette import anywhere in this
file, and no import of ``app.review``/``app.audit``/``app.scoring``/
``app.orchestration``/``app.repositories``/``app.services`` (enforced by
``tests/unit/observability/test_architecture_boundary.py``).

A correlation id is operational metadata only (ADR-0019 D4): it is never an
identity, authentication, or authorization signal, never ``reviewer_id`` or
any other actor field, and it carries no domain meaning regardless of
whether its value originated server-side or from a caller-supplied header.
It must never become a field on any domain model (ADR-0019 D5) -- this
module itself has no dependency on, or awareness of, any domain schema.
"""

from __future__ import annotations

import re
import uuid
from contextvars import ContextVar, Token

_correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)

# ADR-0019 D6: a strict, bounded grammar -- ASCII letters, digits,
# underscore, and hyphen only, 1-64 characters. A single fixed-quantifier
# character class matched via ``re.fullmatch`` below: no alternation, no
# nested/overlapping quantifiers, so this pattern carries no catastrophic-
# backtracking risk regardless of input length.
_CORRELATION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def get_correlation_id() -> str | None:
    """Returns the correlation id active in the current execution context,
    or ``None`` outside any HTTP request (CLI execution, application
    lifespan events) -- the only place this module's state should ever be
    read from, including by ``JsonFormatter.format()``."""
    return _correlation_id_var.get()


def _set_correlation_id(value: str) -> Token[str | None]:
    """Sets the active correlation id and returns the ``Token`` needed to
    restore the prior value later via ``_reset_correlation_id``.

    Private: the correlation-id middleware in ``app.api.app`` is the only
    intended caller. Never exported from ``app.observability.__init__``.
    """
    return _correlation_id_var.set(value)


def _reset_correlation_id(token: Token[str | None]) -> None:
    """Restores the correlation id to exactly whatever value (including
    ``None``) it held before the matching ``_set_correlation_id`` call, via
    ``ContextVar.reset()`` -- never merely clears it to ``None``.

    Private: the correlation-id middleware in ``app.api.app`` is the only
    intended caller. Never exported from ``app.observability.__init__``.
    """
    _correlation_id_var.reset(token)


def generate_correlation_id() -> str:
    """Generates a fresh, safe, server-side correlation id (a UUID4
    string) -- the fallback used whenever no valid caller-supplied
    ``X-Request-ID`` value is present. Has no security sensitivity of its
    own (it is the safe path, never the trust boundary) and must never be
    confused with ``_set_correlation_id``: calling this alone never affects
    the active context.
    """
    return str(uuid.uuid4())


def is_valid_correlation_id(value: str) -> bool:
    """Validates ``value`` against the strict, bounded grammar
    ``^[A-Za-z0-9_-]{1,64}$`` (ADR-0019 D6). Rejects the empty string, any
    value over 64 characters, control characters (including CR/LF),
    non-ASCII characters, and any punctuation outside ``_``/``-``. A caller-
    supplied value that fails this check must never be trusted, logged, or
    echoed back -- the caller must fall back to ``generate_correlation_id``
    instead.
    """
    return _CORRELATION_ID_PATTERN.fullmatch(value) is not None
