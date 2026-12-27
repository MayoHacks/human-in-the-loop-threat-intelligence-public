"""API version 1 (Phase 3A; ADR-0009).

- ``app.api.v1.schemas`` -- transport DTOs (request/response models), kept
  distinct from the frozen domain models in ``app.schemas``.
- ``app.api.v1.mappers`` -- explicit, total functions converting between
  those DTOs and the domain/application layers. No FastAPI routes, dependency
  injection, or error handlers live under ``app.api.v1`` yet; that is a
  later task.
"""
