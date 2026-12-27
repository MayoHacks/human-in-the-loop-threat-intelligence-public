"""Isolated test for the ``ReviewedPacketRepositoryUnavailableError`` HTTP
handler (Task 8E, ADR-0016 D7): proves the 500 response never leaks the
underlying exception's internal-implementation-type message verbatim.

Uses a throwaway ``FastAPI`` app with ``register_exception_handlers``
applied and one dummy route that raises the real, unmodified exception --
never the real application's routes -- so this test exercises exactly the
sanitization behaviour of ``app.api.v1.errors``, independent of any other
route or service.
"""

from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.v1.errors import register_exception_handlers
from app.repositories.errors import ReviewedPacketRepositoryUnavailableError

_PACKET_ID = uuid4()
_RAW_MESSAGE = (
    f"reviewed_packet_id {_PACKET_ID} was supplied but no "
    "HumanReviewPacketRepository was injected into CompleteAssessmentReview; "
    "refusing to persist an unvalidated packet reference."
)


def _build_dummy_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/raise-reviewed-packet-repository-unavailable")
    async def _raise() -> None:
        raise ReviewedPacketRepositoryUnavailableError(_RAW_MESSAGE)

    return app


async def test_reviewed_packet_repository_unavailable_response_is_sanitized() -> None:
    app = _build_dummy_app()
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/raise-reviewed-packet-repository-unavailable")

    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "reviewed_packet_repository_unavailable"
    raw = response.text
    assert "HumanReviewPacketRepository" not in raw
    assert "CompleteAssessmentReview" not in raw
    assert "Traceback" not in raw
    assert "traceback" not in raw
