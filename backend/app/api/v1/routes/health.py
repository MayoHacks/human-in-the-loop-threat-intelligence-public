"""Liveness route (Phase 3A; ADR-0009).

Deliberately top-level (``/health``, not ``/api/v1/health``) and outside
API versioning -- wired directly onto the app by ``app.api.app.create_app``,
not through ``app.api.v1.router``. No repository, clock, or service
dependency: this endpoint only reports that the process is running, so it
must never depend on any request-scoped state.
"""

from fastapi import APIRouter, status

router = APIRouter(tags=["health"])


@router.get("/health", response_model=dict[str, str], status_code=status.HTTP_200_OK)
async def health_check() -> dict[str, str]:
    return {"status": "ok"}
