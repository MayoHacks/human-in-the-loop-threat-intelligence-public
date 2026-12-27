"""HTTP route modules for the v1 API (Phase 3A; ADR-0009).

Each module here defines one ``fastapi.APIRouter`` covering one resource
group. No route body contains scoring, state-transition, or audit-history
business logic -- every route maps its request DTO to an application
command via ``app.api.v1.mappers``, calls exactly one service use case
(injected via ``app.api.v1.deps``), and maps the result back to a response
DTO via the same mappers package.
"""
