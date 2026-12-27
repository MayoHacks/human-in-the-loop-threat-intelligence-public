"""FastAPI exception handlers mapping domain/application errors to the
stable ``ErrorResponse`` envelope (Phase 3A; ADR-0009).

Every handler here calls ``app.api.v1.mappers.errors.to_error_response``
with only a fixed, stable machine-readable ``code`` and a message derived
from ``str(exc)`` (the exception's own human-authored message) -- never
``exc.__class__.__name__``, ``type(exc).__module__``, or anything from
``exc.__traceback__``. The two validation-error handlers are the
exception: rather than ``str(exc)``, they call ``exc.errors()`` (pydantic's
own structured per-field error list) and pass it through
``_sanitize_pydantic_errors``, which keeps only ``loc``/``msg``/``type``
and drops ``url``, ``ctx``, and ``input`` -- so a pydantic docs link,
an internal exception object, or a raw echo of caller-supplied input can
never leak through either path. The unhandled-exception handler is the
strictest of all: it does not call ``str(exc)`` or ``exc.errors()``
either, and returns a single fixed generic message with nothing derived
from the exception at all, so a bug in an unrelated part of the stack can
never leak an internal detail through this API.

Handlers are registered by exact exception class via
``FastAPI.add_exception_handler``. Starlette resolves the handler for a
raised exception by walking that exception's own MRO and picking the first
registered ancestor, not by registration order -- so, strictly, the order
handlers are added in ``register_exception_handlers`` does not change
dispatch. Subclass handlers are still listed before the ``DomainError``
fallback below for readability, so the mapping table this module implements
reads the same order top-to-bottom as it is documented elsewhere.
"""

from collections.abc import Awaitable, Callable
from typing import Any

import pydantic
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.v1.mappers.errors import to_error_response
from app.api.v1.routes.network_labels import register_label_handlers
from app.errors import DomainError
from app.netobs.reader import (
    AssessmentNotFoundError,
    DiscoveryDisabledError,
    ImportNotFoundError,
    ScanDisabledError,
    UnreadableImportError,
    UnsafeOutputDirectoryError,
)
from app.netobs.reports import (
    ReportInvalidError,
    ReportLimitError,
    ReportMediaTypeError,
    ReportNotFoundError,
    ReportNotSavedError,
    ReportTooLargeError,
)
from app.netscan.errors import (
    AttestationMissingError,
    NmapUnavailableError,
    NoScanRunningError,
    ScanAlreadyRunningError,
    ScanModeError,
    ScanNotCancellableError,
    ScanRequestRefusedError,
    ScanShuttingDownError,
    TargetRejectedError,
    UnknownProfileError,
)
from app.repositories.errors import (
    ArtifactIntegrityError,
    ArtifactNotFoundError,
    ArtifactPathConfinementError,
    ArtifactTooLargeError,
    ChecksumIntegrityError,
    DuplicateIdentifierError,
    ExplanationAggregateError,
    OwnershipIntegrityError,
    RecordNotFoundError,
    ReviewedPacketOwnershipError,
    ReviewedPacketRepositoryUnavailableError,
    TerminalReviewConflictError,
)
from app.review.errors import (
    AssessmentAlreadyFinalizedError,
    InvalidAssessmentRevisionError,
    NonMonotonicReviewTimestampError,
)
from app.services.errors import SyntheticDataViolationError
from app.services.training_errors import (
    ArtifactChecksumMismatchError,
    ArtifactManifestMismatchError,
    DatasetSnapshotIntegrityError,
    HoldoutAccessNotAuthorizedError,
    InferenceFeatureSetMismatchError,
    ModelNotApprovedError,
    ScenarioNotInSnapshotError,
)
from app.training.artifact import ArtifactDecodeError, ArtifactSchemaValidationError

_GENERIC_INTERNAL_ERROR_MESSAGE = "An internal error occurred while processing this request."


async def _record_not_found_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=to_error_response("record_not_found", str(exc)).model_dump(mode="json"),
    )


async def _duplicate_identifier_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=to_error_response("duplicate_identifier", str(exc)).model_dump(mode="json"),
    )


async def _assessment_already_finalized_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=to_error_response("assessment_already_finalized", str(exc)).model_dump(mode="json"),
    )


async def _terminal_review_conflict_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=to_error_response("terminal_review_conflict", str(exc)).model_dump(mode="json"),
    )


async def _non_monotonic_review_timestamp_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=to_error_response("non_monotonic_review_timestamp", str(exc)).model_dump(
            mode="json"
        ),
    )


async def _invalid_assessment_revision_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=to_error_response("invalid_assessment_revision", str(exc)).model_dump(mode="json"),
    )


async def _synthetic_data_violation_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=to_error_response("synthetic_data_violation", str(exc)).model_dump(mode="json"),
    )


async def _domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content=to_error_response("domain_error", str(exc)).model_dump(mode="json"),
    )


# --- trusted-inference errors (ADR-0012 Task #7) ----------------------------
#
# Every handler below follows the exact same rule as the rest of this
# module: only a fixed code and str(exc) (this codebase's own
# already-reviewed-safe typed-error messages) -- never a class name, a
# module path, or anything from a traceback.


async def _model_not_approved_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=to_error_response("model_not_approved", str(exc)).model_dump(mode="json"),
    )


async def _holdout_access_not_authorized_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN,
        content=to_error_response("holdout_access_not_authorized", str(exc)).model_dump(
            mode="json"
        ),
    )


async def _scenario_not_in_snapshot_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=to_error_response("scenario_not_in_snapshot", str(exc)).model_dump(mode="json"),
    )


async def _inference_feature_set_mismatch_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=to_error_response("inference_feature_set_mismatch", str(exc)).model_dump(
            mode="json"
        ),
    )


async def _artifact_not_found_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=to_error_response("artifact_not_found", str(exc)).model_dump(mode="json"),
    )


async def _trusted_loader_failure_handler(request: Request, exc: Exception) -> JSONResponse:
    """Shared handler for every way a registered artifact can fail trust
    verification: tampering/corruption (checksum), an unexpected shape
    (decode/schema validation), a mismatch against its own registered
    manifest, an internal path-confinement violation, an oversized file, or
    an integrity check failure. All are genuine server-side data-integrity
    problems, never the caller's fault, and none is safe to describe more
    specifically than this fixed code without risking an internal detail
    leak -- ``str(exc)`` on these types is already reviewed to be safe, but
    the code itself stays generic across this whole family."""
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=to_error_response("trusted_loader_failure", str(exc)).model_dump(mode="json"),
    )


async def _dataset_snapshot_integrity_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=to_error_response("dataset_snapshot_integrity_error", str(exc)).model_dump(
            mode="json"
        ),
    )


# --- Phase 5A retrieval/explanation/claims persistence-integrity errors
# (ADR-0013, Task 5A-5) -- these read routes are the first HTTP surface that
# can observe a corrupted persisted aggregate (a checksum mismatch or an
# aggregate-shape violation), so this task adds their first HTTP handlers. A
# genuine data-integrity failure on read, never the caller's fault -- 500,
# mirroring _trusted_loader_failure_handler's identical rationale.


async def _checksum_integrity_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=to_error_response("checksum_integrity_error", str(exc)).model_dump(mode="json"),
    )


async def _ownership_integrity_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=to_error_response("ownership_integrity_error", str(exc)).model_dump(mode="json"),
    )


async def _explanation_aggregate_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=to_error_response("explanation_aggregate_error", str(exc)).model_dump(mode="json"),
    )


async def _reviewed_packet_ownership_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=to_error_response("reviewed_packet_ownership_error", str(exc)).model_dump(
            mode="json"
        ),
    )


_REVIEWED_PACKET_REPOSITORY_UNAVAILABLE_MESSAGE = (
    "The referenced packet could not be validated in this deployment."
)


async def _reviewed_packet_repository_unavailable_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    # Deliberately does NOT use str(exc) -- the underlying
    # ReviewedPacketRepositoryUnavailableError message (app/services/reviews.py,
    # Task 8B) names internal implementation types
    # ("HumanReviewPacketRepository"/"CompleteAssessmentReview") verbatim, which
    # must never reach an HTTP response body (mirrors
    # _unhandled_exception_handler's identical rationale immediately below).
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=to_error_response(
            "reviewed_packet_repository_unavailable",
            _REVIEWED_PACKET_REPOSITORY_UNAVAILABLE_MESSAGE,
        ).model_dump(mode="json"),
    )


def _sanitize_pydantic_errors(raw_errors: list[Any]) -> list[dict[str, Any]]:
    """Reduces raw pydantic/FastAPI error entries to only ``loc``, ``msg``,
    and ``type``.

    Each raw entry may also carry ``url`` (a link into the pydantic docs),
    ``ctx`` (which can embed internal ``ValueError``/exception instances,
    and is not reliably JSON-serialisable on its own), and ``input`` (which
    echoes the caller-supplied value verbatim, including anything sensitive
    in it). None of those three are safe or useful to a client, so they are
    dropped here for both FastAPI's own ``RequestValidationError`` and a
    bare ``pydantic.ValidationError`` raised deeper in the stack, keeping
    both paths' response shape identical.
    """
    sanitized: list[dict[str, Any]] = []
    for raw_error in raw_errors:
        loc = raw_error.get("loc", ())
        sanitized.append(
            {
                "loc": list(loc),
                "msg": raw_error.get("msg", ""),
                "type": raw_error.get("type", ""),
            }
        )
    return sanitized


async def _validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    errors: list[dict[str, Any]] = (
        _sanitize_pydantic_errors(list(exc.errors()))
        if isinstance(exc, RequestValidationError)
        else []
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=to_error_response(
            "validation_error",
            "Request validation failed.",
            details={"errors": errors},
        ).model_dump(mode="json"),
    )


async def _pydantic_validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Translates a bare ``pydantic.ValidationError`` escaping from domain-
    model construction (e.g. ``HumanReview``'s own validators, raised deep
    inside ``app.review.workflow.submit_review``) into the same 422
    ``validation_error`` envelope as FastAPI's own request-body validation.

    Tradeoff: a ``pydantic.ValidationError`` surfacing this deep in the
    stack is *usually* caller-supplied bad input (e.g. an empty rationale
    or a missing escalation reason) that a domain validator rightly
    rejected, but it could in principle also indicate an internal
    construction bug elsewhere in the service layer feeding the model bad
    data of its own making. 422 is chosen anyway, because returning an
    opaque 500 for what is, in the overwhelming majority of cases, a
    well-understood and actionable client input error is the worse failure
    mode; a construction bug of the latter kind should be caught by tests,
    not discovered by a client staring at a generic 500.
    """
    errors: list[dict[str, Any]] = (
        _sanitize_pydantic_errors(list(exc.errors()))
        if isinstance(exc, pydantic.ValidationError)
        else []
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=to_error_response(
            "validation_error",
            "Request validation failed.",
            details={"errors": errors},
        ).model_dump(mode="json"),
    )


async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    # Deliberately ignores `exc` entirely beyond routing to this handler --
    # no str(exc), no exc.__class__.__name__, no traceback. See module
    # docstring.
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=to_error_response("internal_error", _GENERIC_INTERNAL_ERROR_MESSAGE).model_dump(
            mode="json"
        ),
    )


async def _network_discovery_disabled_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=to_error_response("network_discovery_disabled", str(exc)).model_dump(mode="json"),
        headers={"Cache-Control": "no-store"},
    )


async def _assessment_not_found_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=to_error_response("assessment_not_found", str(exc)).model_dump(mode="json"),
        headers={"Cache-Control": "no-store"},
    )


async def _import_not_found_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=to_error_response("import_not_found", str(exc)).model_dump(mode="json"),
        headers={"Cache-Control": "no-store"},
    )


async def _network_data_unavailable_handler(request: Request, exc: Exception) -> JSONResponse:
    # A fixed message only: never the exception text, which could name a path.
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content=to_error_response(
            "network_data_unavailable", "The local network data could not be read."
        ).model_dump(mode="json"),
        headers={"Cache-Control": "no-store"},
    )


def _report_handler(
    status_code: int, code: str, *, fixed: str | None = None
) -> Callable[[Request, Exception], Awaitable[JSONResponse]]:
    """A handler for one report error. The messages of these errors are fixed text written in
    ``app.netobs.reports``; ``fixed`` overrides it where the exception text should not be shown."""

    async def handler(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status_code,
            content=to_error_response(code, fixed if fixed is not None else str(exc)).model_dump(
                mode="json"
            ),
            headers={"Cache-Control": "no-store"},
        )

    return handler


_TARGET_MESSAGES = {
    "target_malformed": "The network must be written like 192.0.2.0/24 (a /24 or smaller).",
    "target_not_private": "Only private networks (10.x, 172.16-31.x, 192.168.x) can be scanned.",
    "target_too_large": "The network is larger than a /24 (256 addresses).",
    "target_outside_allowed_range": "That network is not one this computer is attached to.",
    "no_allowed_range": "No private network attached to this computer was found.",
}


def _scan_handler(
    status_code: int, *, code: str | None = None, message: str | None = None
) -> Callable[[Request, Exception], Awaitable[JSONResponse]]:
    """A handler for one scan error. The messages are fixed text from ``app.netscan.errors`` (or
    the table above); ``code`` defaults to the error's own stable code, or its refusal reason.
    Nothing from the request, a scan, or the filesystem is ever included."""

    async def handler(request: Request, exc: Exception) -> JSONResponse:
        reason = getattr(exc, "reason", None)
        chosen: str = (
            code
            or (reason if isinstance(reason, str) else None)
            or str(getattr(exc, "code", "scan_error"))
        )
        return JSONResponse(
            status_code=status_code,
            content=to_error_response(
                chosen, message if message is not None else str(exc)
            ).model_dump(mode="json"),
            headers={"Cache-Control": "no-store"},
        )

    return handler


async def _scan_request_refused_handler(request: Request, exc: Exception) -> JSONResponse:
    reason = str(getattr(exc, "reason", ""))
    status_code = {
        "content_type_not_json": status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        "body_too_large": status.HTTP_413_CONTENT_TOO_LARGE,
        "body_invalid": status.HTTP_400_BAD_REQUEST,
    }.get(reason, status.HTTP_403_FORBIDDEN)
    return await _scan_handler(status_code)(request, exc)


async def _target_rejected_handler(request: Request, exc: Exception) -> JSONResponse:
    message = _TARGET_MESSAGES.get(getattr(exc, "reason", ""), "The scan target was refused.")
    return await _scan_handler(status.HTTP_422_UNPROCESSABLE_CONTENT, message=message)(request, exc)


def _register_scan_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ScanDisabledError, _scan_handler(status.HTTP_404_NOT_FOUND))
    app.add_exception_handler(ScanModeError, _scan_handler(status.HTTP_404_NOT_FOUND))
    app.add_exception_handler(ScanRequestRefusedError, _scan_request_refused_handler)
    app.add_exception_handler(TargetRejectedError, _target_rejected_handler)
    app.add_exception_handler(
        AttestationMissingError, _scan_handler(status.HTTP_422_UNPROCESSABLE_CONTENT)
    )
    app.add_exception_handler(
        UnknownProfileError, _scan_handler(status.HTTP_422_UNPROCESSABLE_CONTENT)
    )
    app.add_exception_handler(
        NmapUnavailableError, _scan_handler(status.HTTP_503_SERVICE_UNAVAILABLE)
    )
    app.add_exception_handler(ScanAlreadyRunningError, _scan_handler(status.HTTP_409_CONFLICT))
    app.add_exception_handler(NoScanRunningError, _scan_handler(status.HTTP_409_CONFLICT))
    app.add_exception_handler(ScanNotCancellableError, _scan_handler(status.HTTP_409_CONFLICT))
    app.add_exception_handler(
        ScanShuttingDownError, _scan_handler(status.HTTP_503_SERVICE_UNAVAILABLE)
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Registers every handler above on ``app``, most specific first."""
    _register_scan_handlers(app)
    register_label_handlers(app)
    app.add_exception_handler(RecordNotFoundError, _record_not_found_handler)
    app.add_exception_handler(DiscoveryDisabledError, _network_discovery_disabled_handler)
    app.add_exception_handler(ImportNotFoundError, _import_not_found_handler)
    app.add_exception_handler(AssessmentNotFoundError, _assessment_not_found_handler)
    app.add_exception_handler(
        ReportNotFoundError, _report_handler(status.HTTP_404_NOT_FOUND, "report_not_found")
    )
    app.add_exception_handler(
        ReportInvalidError,
        _report_handler(status.HTTP_422_UNPROCESSABLE_CONTENT, "report_invalid"),
    )
    app.add_exception_handler(
        ReportLimitError, _report_handler(status.HTTP_409_CONFLICT, "report_limit_reached")
    )
    app.add_exception_handler(
        ReportTooLargeError,
        _report_handler(status.HTTP_413_CONTENT_TOO_LARGE, "report_too_large"),
    )
    app.add_exception_handler(
        ReportMediaTypeError,
        _report_handler(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "report_unsupported_media_type"),
    )
    app.add_exception_handler(
        ReportNotSavedError,
        _report_handler(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "report_not_saved",
            fixed="The report could not be saved.",
        ),
    )
    app.add_exception_handler(UnreadableImportError, _network_data_unavailable_handler)
    app.add_exception_handler(UnsafeOutputDirectoryError, _network_data_unavailable_handler)
    app.add_exception_handler(DuplicateIdentifierError, _duplicate_identifier_handler)
    app.add_exception_handler(TerminalReviewConflictError, _terminal_review_conflict_handler)
    app.add_exception_handler(
        AssessmentAlreadyFinalizedError, _assessment_already_finalized_handler
    )
    app.add_exception_handler(
        NonMonotonicReviewTimestampError, _non_monotonic_review_timestamp_handler
    )
    app.add_exception_handler(InvalidAssessmentRevisionError, _invalid_assessment_revision_handler)
    app.add_exception_handler(SyntheticDataViolationError, _synthetic_data_violation_handler)
    app.add_exception_handler(ModelNotApprovedError, _model_not_approved_handler)
    app.add_exception_handler(
        HoldoutAccessNotAuthorizedError, _holdout_access_not_authorized_handler
    )
    app.add_exception_handler(ScenarioNotInSnapshotError, _scenario_not_in_snapshot_handler)
    app.add_exception_handler(
        InferenceFeatureSetMismatchError, _inference_feature_set_mismatch_handler
    )
    app.add_exception_handler(DatasetSnapshotIntegrityError, _dataset_snapshot_integrity_handler)
    app.add_exception_handler(ChecksumIntegrityError, _checksum_integrity_handler)
    app.add_exception_handler(OwnershipIntegrityError, _ownership_integrity_handler)
    app.add_exception_handler(ExplanationAggregateError, _explanation_aggregate_handler)
    app.add_exception_handler(ReviewedPacketOwnershipError, _reviewed_packet_ownership_handler)
    app.add_exception_handler(
        ReviewedPacketRepositoryUnavailableError, _reviewed_packet_repository_unavailable_handler
    )
    app.add_exception_handler(ArtifactNotFoundError, _artifact_not_found_handler)
    app.add_exception_handler(ArtifactChecksumMismatchError, _trusted_loader_failure_handler)
    app.add_exception_handler(ArtifactManifestMismatchError, _trusted_loader_failure_handler)
    app.add_exception_handler(ArtifactDecodeError, _trusted_loader_failure_handler)
    app.add_exception_handler(ArtifactSchemaValidationError, _trusted_loader_failure_handler)
    app.add_exception_handler(ArtifactPathConfinementError, _trusted_loader_failure_handler)
    app.add_exception_handler(ArtifactTooLargeError, _trusted_loader_failure_handler)
    app.add_exception_handler(ArtifactIntegrityError, _trusted_loader_failure_handler)
    app.add_exception_handler(DomainError, _domain_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(pydantic.ValidationError, _pydantic_validation_error_handler)
    app.add_exception_handler(Exception, _unhandled_exception_handler)
