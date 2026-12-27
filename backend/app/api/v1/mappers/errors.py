"""Constructs the stable ``ErrorResponse`` envelope.

Deliberately takes only a machine-readable ``code``, a human-readable
``message``, and optional structured ``details`` -- never an exception
instance. Deciding which ``code``/``message`` a given exception maps to is
an HTTP-layer concern (a later task's FastAPI exception handlers); this
function only builds the envelope, so it can never accidentally forward an
exception's class name, module path, or traceback into the response.
"""

from typing import Any

from app.api.v1.schemas.errors import ErrorResponse


def to_error_response(
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> ErrorResponse:
    return ErrorResponse(code=code, message=message, details=details)
