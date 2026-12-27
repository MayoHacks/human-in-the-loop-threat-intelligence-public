"""Error-envelope API v1 DTO.

``ErrorResponse`` is the single stable error shape every Phase 3A endpoint
will use (wired up by a later task's FastAPI exception handlers). It is
deliberately minimal: a stable, machine-readable ``code``, a human-readable
``message``, and optional structured ``details``. It must NEVER carry a
Python exception class name, a module path, a stack trace, or any other
repository-internals leak -- there is no field here that could hold one,
and no mapper in ``app.api.v1.mappers.errors`` accepts an exception object
or its ``__traceback__``.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict


class ErrorResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    message: str
    details: dict[str, Any] | None = None
