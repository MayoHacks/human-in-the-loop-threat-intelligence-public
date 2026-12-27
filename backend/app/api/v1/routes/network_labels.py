"""Device-name routes (ADR-0018 amendment, Phase 19I; ADR-0030 amendment of 2026-11-26, item 4).

Two routes under ``/api/v1/network``: ``GET /imports/{import_id}/labels`` reads the names that apply
to one import's devices, and ``POST /labels`` applies one action (set, lock, unlock, clear, link)
to one device's name. The browser sends ``import_id`` and ``asset_id`` in a JSON body; the
**server** derives the key (the device's usable hardware address, else its address) from the
import, so no key is in a URL path or query, a request, a response, an error, or a log. Responses
carry the name, its lock state, the sequence number and times, never the key.

The write route reuses the pattern of the report route: a body is checked **before** FastAPI reads
it (passive or active mode, ``application/json``, at most ``labels.MAX_REQUEST_BYTES``), the schema
refuses unknown fields, and every error here has fixed text. A write that is based on an older view
is refused with ``409`` and the refreshed view in ``details``. This is the one module of the API
that imports ``app.netobs.labels``; nothing about a name reaches an assessment, a status or a rule.
"""

from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

from fastapi import APIRouter, FastAPI, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from app.api.v1.deps import ClockDep
from app.api.v1.mappers.errors import to_error_response
from app.api.v1.routes.network import _replayed
from app.api.v1.schemas.network import (
    LabelActionRequest,
    NetworkDeviceLabel,
    NetworkLabelHistoryEntry,
    NetworkLabelSet,
)
from app.netobs import labels, reader

router = APIRouter(prefix="/network", tags=["network"])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _dto(label: labels.DeviceLabel) -> NetworkDeviceLabel:
    return NetworkDeviceLabel(
        asset_id=label.asset_id,
        name=label.name,
        locked=label.locked,
        sequence=label.sequence,
        set_at=label.set_at,
        locked_at=label.locked_at,
        identified_by=label.identified_by,
        link_available=label.link_available,
        history=tuple(
            NetworkLabelHistoryEntry(sequence=e.sequence, action=e.action, name=e.name, at=e.at)
            for e in label.history
        ),
    )


class _BoundedLabelBodyRoute(APIRoute):
    """Checks a label request before its body is read: the mode (``404`` when off), the media type
    (``415``) and the size (``413``), exactly as the report route does."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            reader.require_data_mode()
            if not request.headers.get("content-type", "").lower().startswith("application/json"):
                raise labels.LabelMediaTypeError
            declared = request.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > labels.MAX_REQUEST_BYTES:
                raise labels.LabelTooLargeError
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > labels.MAX_REQUEST_BYTES:
                    raise labels.LabelTooLargeError
            return await original(_replayed(request, bytes(body)))

        return handler


_labels_write = APIRouter(route_class=_BoundedLabelBodyRoute)


@router.get("/imports/{import_id}/labels", response_model=NetworkLabelSet)
def list_network_labels(import_id: str, response: Response) -> NetworkLabelSet:
    _no_store(response)
    reader.require_data_mode()
    shown = labels.list_labels(import_id)
    return NetworkLabelSet(
        labels=tuple(_dto(label) for label in shown.labels),
        unmatched_labels=shown.unmatched_labels,
    )


@_labels_write.post("/labels", response_model=NetworkDeviceLabel)
def apply_network_label_action(
    body: LabelActionRequest, response: Response, clock: ClockDep
) -> NetworkDeviceLabel:
    _no_store(response)
    result = labels.apply_action(
        body.import_id,
        body.asset_id,
        body.action,
        name=body.name,
        based_on=body.based_on,
        confirm_unlock=body.confirm_unlock,
        clock=clock,
    )
    return _dto(result)


router.include_router(_labels_write)

_Handler = Callable[[Request, Exception], Awaitable[JSONResponse]]


def _fixed(status_code: int, code: str, message: str | None = None) -> _Handler:
    """A handler for one label error. The messages of these errors are fixed text written in
    ``app.netobs.labels``; ``message`` overrides it where the exception text should not be shown."""

    async def handler(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status_code,
            content=to_error_response(
                code, message if message is not None else str(exc)
            ).model_dump(mode="json"),
            headers={"Cache-Control": "no-store"},
        )

    return handler


async def _stale_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, labels.LabelStaleError)
    current = _dto(exc.current).model_dump(mode="json")
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=to_error_response(
            labels.LabelStaleError.code, str(exc), {"current": current}
        ).model_dump(mode="json"),
        headers={"Cache-Control": "no-store"},
    )


def register_label_handlers(app: FastAPI) -> None:
    """Registers the handlers for the label store's errors (every message is fixed text)."""
    app.add_exception_handler(labels.LabelStaleError, _stale_handler)
    app.add_exception_handler(
        labels.LabelInvalidError,
        _fixed(status.HTTP_422_UNPROCESSABLE_CONTENT, labels.LabelInvalidError.code),
    )
    app.add_exception_handler(
        labels.LabelLockedError, _fixed(status.HTTP_409_CONFLICT, labels.LabelLockedError.code)
    )
    app.add_exception_handler(
        labels.LabelLimitError, _fixed(status.HTTP_409_CONFLICT, labels.LabelLimitError.code)
    )
    app.add_exception_handler(
        labels.LabelTooLargeError,
        _fixed(status.HTTP_413_CONTENT_TOO_LARGE, labels.LabelTooLargeError.code),
    )
    app.add_exception_handler(
        labels.LabelMediaTypeError,
        _fixed(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, labels.LabelMediaTypeError.code),
    )
    app.add_exception_handler(
        labels.LabelNotSavedError,
        _fixed(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            labels.LabelNotSavedError.code,
            "The name could not be saved.",
        ),
    )
