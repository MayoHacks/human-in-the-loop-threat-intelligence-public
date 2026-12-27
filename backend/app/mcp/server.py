"""MCP stdio adapter: process-lifetime runtime bootstrap, composition-root
wiring, and closed tool registration/dispatch (Phase 13 Tasks 13B/13C;
ADR-0020 D1, D3-D6, D9-D16).

This module -- along with ``backend/scripts/run_mcp_server.py`` -- is one of
exactly two places in this codebase permitted to import the third-party
``mcp``/``mcp_types`` packages (enforced by
``backend/tests/unit/mcp/test_mcp_sdk_import_isolation.py``). No other
``app.*`` module may import either package, directly or transitively.

Three clearly separated concerns live in this one file:

1. **Process-lifetime runtime** (``McpRuntime``/``build_runtime``): resolves
   the repository backend exactly once (ADR-0020 D12) and owns either one
   process-lifetime set of in-memory repository bundles (memory mode) or
   one process-lifetime ``AsyncEngine``/session factory pair (postgres
   mode). Memory mode's ``memory_retrieval_bundle``/``memory_analyst_bundle``
   (Task 13C addition) are the ``get_review_packet`` tool's process-lifetime
   equivalent of the base ``memory_bundle`` -- built once at startup, never
   per tool call, mirroring the base bundle's existing lifecycle exactly.
2. **Composition-root wiring** (the ``_open_*`` helpers below): each opens
   one short-lived repository/service handle per tool call from the one
   shared, process-lifetime session factory -- mirrors
   ``app.api.v1.deps``'s per-repository/per-service accessor pattern
   exactly, never a fourth persistence path (ADR-0020 D3). This is the one
   place in this module permitted to import ``app.adapters.postgres.*``/
   ``app.adapters.memory*`` -- never ``app.mcp.tools``.
   ``_open_get_review_packet_service`` is the Task 13C three-bundle case
   (per the Task 13C implementation brief's three-bundle composition
   requirement, ADR-0020 D3/D12): for one ``get_review_packet`` invocation
   it opens the THREE sibling short-lived composition contexts
   ``GetHumanReviewPacket`` needs -- the base ``RepositoryBundle``
   (``reviews``), the ``RetrievalRepositoryBundle``
   (``human_review_packets``), and the ``AnalystRepositoryBundle``
   (``analyst_outputs``/``verification_results``) -- all sharing the SAME
   process-lifetime session factory in postgres mode; never a second engine,
   never a new session factory, never a lifecycle redesign.

   No composition-root helper below ever annotates an intermediate value
   with the review repository's Protocol type -- each helper constructs and
   yields a fully-wired SERVICE (``ListAssessmentReviews``/
   ``GetHumanReviewPacket``), passing the relevant bundle attribute straight
   into that service's constructor. This sidesteps ever needing that
   forbidden identifier under ``app/mcp/`` at all (see module-level note
   below), including the concrete-adapter-union spelling: a bundle
   attribute typed against the Protocol cannot be re-annotated to a
   concrete adapter subtype without an unsound cast, so a repository-typed
   composition-root helper was not created for it.

   CRITICAL: the write-capable review repository's Protocol identifier must
   never appear anywhere under ``backend/app/mcp/`` -- not in an import, a
   type annotation, or a comment/docstring (enforced by
   ``backend/tests/unit/mcp/test_human_authority_import_boundary.py``'s
   AST sweep for the ImportFrom/attribute-access forms, and observed as a
   hard authoring rule for every other occurrence, including prose, in this
   package).
3. **Tool dispatch** (``_dispatch_tool_call``): validates each tool's input
   schema, opens the composition-root context it needs, delegates the
   actual service call and output mapping to the matching
   ``app.mcp.tools.*`` handler, and maps a handful of typed domain/
   application errors to the bounded ADR-0020 D16 error taxonomy. Imports
   ONLY the approved application services (to construct them; see above),
   MCP-local schemas (``app.mcp.schemas``), ``app.mcp.tools`` (the six
   handlers), and the one ADR-approved infrastructure exception
   (``app.db.readiness.check_postgres_connectivity``) -- never
   ``app.services.reviews``/``app.review.workflow``/
   ``app.orchestration.pipeline`` or any other mutation path (ADR-0020 D6).

Stdio only (ADR-0020 D1): this module never opens an HTTP/SSE transport, a
socket listener, or any remote transport -- ``create_server`` never calls
``Server.streamable_http_app``/``run_sse_async``/``run_streamable_http_async``,
and ``serve_stdio`` uses only ``mcp.server.stdio.stdio_server`` (the
process's own stdin/stdout, no network primitive of any kind).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import mcp_types as types
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel.server import Server
from mcp.server.stdio import stdio_server
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

# --- composition-root wiring imports (never used by tool-dispatch code below) --
from app.adapters.memory import InMemoryRepositoryBundle, build_in_memory_repository_bundle
from app.adapters.memory_analyst import (
    InMemoryAnalystRepositoryBundle,
    build_in_memory_analyst_repository_bundle,
)
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
    build_in_memory_retrieval_repository_bundle,
)
from app.adapters.postgres.analyst_unit_of_work import AnalystPostgresUnitOfWork
from app.adapters.postgres.retrieval_unit_of_work import RetrievalPostgresUnitOfWork
from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.config import RepositoryBackend, get_database_url, get_repository_backend
from app.db.engine import build_async_engine, build_session_factory

# --- tool-dispatch imports: ONLY these sources are approved -------------------
from app.mcp import tools
from app.mcp.schemas import (
    AssessmentOutput,
    AuditHistoryOutput,
    GetAssessmentInput,
    GetAuditHistoryInput,
    GetHumanReviewDispositionInput,
    GetReviewPacketInput,
    HumanReviewDispositionOutput,
    ListAssessmentsInput,
    ListAssessmentsOutput,
    ReviewPacketOutput,
    SystemReadinessOutput,
)

# --- shared (observability; not a forbidden import for either concern) ------
from app.observability import get_logger, log_event
from app.repositories.errors import RecordNotFoundError
from app.repositories.interfaces import AssessmentRepository, AuditRepository
from app.services import ListAssessmentReviews
from app.services.assessments import GetAssessment, ListAssessments
from app.services.audit import GetAssessmentAuditHistory
from app.services.review_packet import GetHumanReviewPacket

_SERVER_NAME = "human-in-the-loop-threat-intelligence-mcp"
_SERVER_VERSION = "0.1.0"

_GET_SYSTEM_READINESS_TOOL = "get_system_readiness"
_GET_ASSESSMENT_TOOL = "get_assessment"
_LIST_ASSESSMENTS_TOOL = "list_assessments"
_GET_REVIEW_PACKET_TOOL = "get_review_packet"
_GET_HUMAN_REVIEW_DISPOSITION_TOOL = "get_human_review_disposition"
_GET_AUDIT_HISTORY_TOOL = "get_audit_history"

REGISTERED_TOOL_NAMES: frozenset[str] = frozenset(
    {
        _GET_SYSTEM_READINESS_TOOL,
        _GET_ASSESSMENT_TOOL,
        _LIST_ASSESSMENTS_TOOL,
        _GET_REVIEW_PACKET_TOOL,
        _GET_HUMAN_REVIEW_DISPOSITION_TOOL,
        _GET_AUDIT_HISTORY_TOOL,
    }
)
"""The exact ADR-0020 D5 six-tool allowlist, now fully implemented as of
Task 13C. This is Task 13C's IMPLEMENTED-SURFACE protection (mirroring
``test_http_health_and_openapi.py``'s exact-path-set precedent) -- not the
final Task 13D architecture-boundary artifact (``backend/tests/unit/mcp/
test_architecture_boundary.py``, which Task 13C deliberately does not
create; that remains Task 13D-owned per ADR-0020 D19)."""

_GENERIC_INTERNAL_ERROR_MESSAGE = "An internal error occurred while processing this tool call."


# =====================================================================
# 1. Process-lifetime runtime (bootstrap; ADR-0020 D12/D13)
# =====================================================================


@dataclass
class McpRuntime:
    """The one process-lifetime resource bundle an MCP server process owns,
    constructed exactly once by ``build_runtime()``.

    Memory mode (``backend == "memory"``): ``memory_bundle`` is set, plus
    (Task 13C) ``memory_retrieval_bundle``/``memory_analyst_bundle`` --
    every process-lifetime in-memory bundle ``get_review_packet`` needs on
    top of the base bundle ``get_assessment``/``list_assessments``/
    ``get_human_review_disposition``/``get_audit_history`` already share.
    ``engine``/``session_factory`` are ``None`` -- no Postgres engine is
    ever constructed in this mode.

    Postgres mode (``backend == "postgres"``): ``engine``/
    ``session_factory`` are set exactly once here and reused by every tool
    call for the remainder of the process's lifetime; every memory-mode
    field is ``None``. Every tool call that needs a database read opens its
    own short-lived unit(s) of work from ``session_factory`` (see the
    ``_open_*`` composition-root helpers below) -- sessions are never
    shared across concurrent tool calls.
    """

    backend: RepositoryBackend
    memory_bundle: InMemoryRepositoryBundle | None
    engine: AsyncEngine | None
    session_factory: async_sessionmaker[AsyncSession] | None
    memory_retrieval_bundle: InMemoryRetrievalRepositoryBundle | None = None
    memory_analyst_bundle: InMemoryAnalystRepositoryBundle | None = None

    async def shutdown(self) -> None:
        """Disposes any owned engine exactly once. Safe to call even in
        memory mode (a no-op there, since no engine was ever constructed)."""
        if self.engine is not None:
            await self.engine.dispose()


def build_runtime() -> McpRuntime:
    """Constructs the one process-lifetime ``McpRuntime`` for this server
    process (ADR-0020 D12). Reads ``REPOSITORY_BACKEND`` exactly once, via
    ``app.config.get_repository_backend`` -- never inferred from
    ``DATABASE_URL``'s mere presence, mirroring every other backend-
    selection call site in this codebase (``app.api.app.create_app``,
    ``backend/scripts/_shared.py``)."""
    backend = get_repository_backend()
    if backend == "postgres":
        engine = build_async_engine(get_database_url())
        session_factory = build_session_factory(engine)
        return McpRuntime(
            backend=backend,
            memory_bundle=None,
            engine=engine,
            session_factory=session_factory,
        )
    memory_bundle = build_in_memory_repository_bundle()
    return McpRuntime(
        backend=backend,
        memory_bundle=memory_bundle,
        engine=None,
        session_factory=None,
        memory_retrieval_bundle=build_in_memory_retrieval_repository_bundle(
            reviews=memory_bundle.reviews
        ),
        memory_analyst_bundle=build_in_memory_analyst_repository_bundle(),
    )


# =====================================================================
# 2. Composition-root wiring (mirrors app.api.v1.deps's accessor pattern)
# =====================================================================


@asynccontextmanager
async def _open_assessment_repository(runtime: McpRuntime) -> AsyncIterator[AssessmentRepository]:
    """Opens one short-lived repository handle for a single tool call.

    Postgres mode opens one ``PostgresUnitOfWork`` (one transaction) from
    the process-lifetime session factory, exactly as one HTTP request does
    today via ``app.api.v1.deps.get_repository_bundle`` -- never a second
    engine or session factory. Memory mode yields the process-lifetime
    ``InMemoryRepositoryBundle``'s ``assessments`` repository unchanged.
    """
    if runtime.session_factory is not None:
        async with PostgresUnitOfWork(runtime.session_factory) as bundle:
            yield bundle.assessments
    else:
        assert runtime.memory_bundle is not None, "memory mode must have a memory_bundle"
        yield runtime.memory_bundle.assessments


@asynccontextmanager
async def _open_audit_repository(runtime: McpRuntime) -> AsyncIterator[AuditRepository]:
    """Sibling to ``_open_assessment_repository`` above, same pattern,
    for the append-only ``AuditRepository`` (``get_audit_history``)."""
    if runtime.session_factory is not None:
        async with PostgresUnitOfWork(runtime.session_factory) as bundle:
            yield bundle.audit
    else:
        assert runtime.memory_bundle is not None, "memory mode must have a memory_bundle"
        yield runtime.memory_bundle.audit


@asynccontextmanager
async def _open_get_assessment_service(runtime: McpRuntime) -> AsyncIterator[GetAssessment]:
    async with _open_assessment_repository(runtime) as assessments:
        yield GetAssessment(assessments)


@asynccontextmanager
async def _open_list_assessments_service(runtime: McpRuntime) -> AsyncIterator[ListAssessments]:
    async with _open_assessment_repository(runtime) as assessments:
        yield ListAssessments(assessments)


@asynccontextmanager
async def _open_get_assessment_audit_history_service(
    runtime: McpRuntime,
) -> AsyncIterator[GetAssessmentAuditHistory]:
    async with _open_audit_repository(runtime) as audit:
        yield GetAssessmentAuditHistory(audit)


@asynccontextmanager
async def _open_list_assessment_reviews_service(
    runtime: McpRuntime,
) -> AsyncIterator[ListAssessmentReviews]:
    """Constructs the fully-wired ``ListAssessmentReviews`` service directly
    from the opened bundle's own review-repository attribute -- never a
    standalone repository-typed intermediate (see module docstring)."""
    if runtime.session_factory is not None:
        async with PostgresUnitOfWork(runtime.session_factory) as bundle:
            yield ListAssessmentReviews(bundle.reviews)
    else:
        assert runtime.memory_bundle is not None, "memory mode must have a memory_bundle"
        yield ListAssessmentReviews(runtime.memory_bundle.reviews)


@asynccontextmanager
async def _open_get_review_packet_service(
    runtime: McpRuntime,
) -> AsyncIterator[GetHumanReviewPacket]:
    """Task 13C implementation brief (HARD requirement; ADR-0020 D3/D12):
    for ONE
    ``get_review_packet`` invocation, opens the THREE required sibling
    short-lived composition contexts ``GetHumanReviewPacket`` needs -- the
    base ``RepositoryBundle`` (``reviews``), the ``RetrievalRepositoryBundle``
    (``human_review_packets``), and the ``AnalystRepositoryBundle``
    (``analyst_outputs``/``verification_results``) -- all sharing the SAME
    process-lifetime session factory in postgres mode (never a second
    engine, never a new session factory). Memory mode uses the
    corresponding process-lifetime in-memory bundles built once by
    ``build_runtime`` (never rebuilt per call)."""
    if runtime.session_factory is not None:
        async with (
            PostgresUnitOfWork(runtime.session_factory) as base_bundle,
            RetrievalPostgresUnitOfWork(runtime.session_factory) as retrieval_bundle,
            AnalystPostgresUnitOfWork(runtime.session_factory) as analyst_bundle,
        ):
            yield GetHumanReviewPacket(
                retrieval_bundle.human_review_packets,
                analyst_bundle.analyst_outputs,
                analyst_bundle.verification_results,
                base_bundle.reviews,
            )
    else:
        assert runtime.memory_bundle is not None, "memory mode must have a memory_bundle"
        assert runtime.memory_retrieval_bundle is not None, (
            "memory mode must have a memory_retrieval_bundle"
        )
        assert runtime.memory_analyst_bundle is not None, (
            "memory mode must have a memory_analyst_bundle"
        )
        yield GetHumanReviewPacket(
            runtime.memory_retrieval_bundle.human_review_packets,
            runtime.memory_analyst_bundle.analyst_outputs,
            runtime.memory_analyst_bundle.verification_results,
            runtime.memory_bundle.reviews,
        )


# =====================================================================
# MCP protocol wiring (tools/list, tools/call)
# =====================================================================


def _tool_definitions() -> list[types.Tool]:
    return [
        types.Tool(
            name=_GET_SYSTEM_READINESS_TOOL,
            description=(
                "Bounded process/dependency readiness signal, mirroring GET /ready's "
                "exact semantics. Never a business/domain/mission readiness concept. "
                "Accepts no arguments."
            ),
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            output_schema=SystemReadinessOutput.model_json_schema(),
        ),
        types.Tool(
            name=_GET_ASSESSMENT_TOOL,
            description="Fetches one existing assessment by id. Read-only.",
            input_schema=GetAssessmentInput.model_json_schema(),
            output_schema=AssessmentOutput.model_json_schema(),
        ),
        types.Tool(
            name=_LIST_ASSESSMENTS_TOOL,
            description=(
                "Lists assessment summaries, bounded to at most `limit` (default 50, max "
                "200) items after the underlying unbounded read. Read-only."
            ),
            input_schema=ListAssessmentsInput.model_json_schema(),
            output_schema=ListAssessmentsOutput.model_json_schema(),
        ),
        types.Tool(
            name=_GET_REVIEW_PACKET_TOOL,
            description=(
                "Fetches the composed evidence/claims/citations/analyst-narrative-if-"
                "eligible/deterministic-verification packet for one assessment -- the "
                "same packet a human reviewer sees. Read-only; never a review decision."
            ),
            input_schema=GetReviewPacketInput.model_json_schema(),
            output_schema=ReviewPacketOutput.model_json_schema(),
        ),
        types.Tool(
            name=_GET_HUMAN_REVIEW_DISPOSITION_TOOL,
            description=(
                "Fetches the existing, authoritative HumanReview history for one "
                "assessment. Read-only visibility -- never creates, modifies, approves, "
                "rejects, or escalates a review."
            ),
            input_schema=GetHumanReviewDispositionInput.model_json_schema(),
            output_schema=HumanReviewDispositionOutput.model_json_schema(),
        ),
        types.Tool(
            name=_GET_AUDIT_HISTORY_TOOL,
            description=(
                "Fetches the append-only AuditEvent history for one assessment. "
                "Read-only -- never appends a new AuditEvent."
            ),
            input_schema=GetAuditHistoryInput.model_json_schema(),
            output_schema=AuditHistoryOutput.model_json_schema(),
        ),
    ]


async def _handle_list_tools(
    ctx: ServerRequestContext[McpRuntime], params: types.PaginatedRequestParams | None
) -> types.ListToolsResult:
    return types.ListToolsResult(tools=_tool_definitions())


def _success_result(output: BaseModel) -> types.CallToolResult:
    payload = output.model_dump(mode="json")
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload, sort_keys=True))],
        structured_content=payload,
        is_error=False,
    )


def _success_list_result(items: list[BaseModel]) -> types.CallToolResult:
    """Sibling to ``_success_result`` for the three list-returning tools:
    wraps the bounded item list under a single ``items`` key (an MCP tool
    result's structured content is conventionally an object, not a bare
    array) -- mirrors each list tool's declared ``ListAssessmentsOutput``/
    ``HumanReviewDispositionOutput``/``AuditHistoryOutput`` wire envelope."""
    payload = {"items": [item.model_dump(mode="json") for item in items]}
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload, sort_keys=True))],
        structured_content=payload,
        is_error=False,
    )


def _bounded_error_result(code: str, message: str) -> types.CallToolResult:
    """Every mapped error carries a fixed, stable machine-readable ``code``
    and a bounded, sanitized ``message`` -- never a raw exception string,
    stack trace, SQL fragment, DSN, or credential (ADR-0020 D16)."""
    body = json.dumps({"code": code, "message": message}, sort_keys=True)
    return types.CallToolResult(content=[types.TextContent(type="text", text=body)], is_error=True)


async def _dispatch_tool_call(
    runtime: McpRuntime, tool_name: str, arguments: dict[str, Any]
) -> types.CallToolResult:
    if tool_name == _GET_SYSTEM_READINESS_TOOL:
        if arguments:
            return _bounded_error_result(
                "validation_error", "get_system_readiness accepts no arguments."
            )
        output = await tools.get_system_readiness(runtime.session_factory)
        return _success_result(output)

    if tool_name == _GET_ASSESSMENT_TOOL:
        try:
            payload = GetAssessmentInput.model_validate(arguments)
        except ValidationError:
            return _bounded_error_result("validation_error", "Request validation failed.")
        try:
            async with _open_get_assessment_service(runtime) as service:
                assessment_output = await tools.get_assessment(service, payload)
        except RecordNotFoundError as exc:
            return _bounded_error_result("record_not_found", str(exc))
        return _success_result(assessment_output)

    if tool_name == _LIST_ASSESSMENTS_TOOL:
        try:
            list_payload = ListAssessmentsInput.model_validate(arguments)
        except ValidationError:
            return _bounded_error_result("validation_error", "Request validation failed.")
        async with _open_list_assessments_service(runtime) as list_service:
            summaries = await tools.list_assessments(list_service, list_payload)
        return _success_list_result(list(summaries))

    if tool_name == _GET_REVIEW_PACKET_TOOL:
        try:
            packet_payload = GetReviewPacketInput.model_validate(arguments)
        except ValidationError:
            return _bounded_error_result("validation_error", "Request validation failed.")
        try:
            async with _open_get_review_packet_service(runtime) as packet_service:
                packet_output = await tools.get_review_packet(packet_service, packet_payload)
        except RecordNotFoundError as exc:
            return _bounded_error_result("record_not_found", str(exc))
        return _success_result(packet_output)

    if tool_name == _GET_HUMAN_REVIEW_DISPOSITION_TOOL:
        try:
            disposition_payload = GetHumanReviewDispositionInput.model_validate(arguments)
        except ValidationError:
            return _bounded_error_result("validation_error", "Request validation failed.")
        async with _open_list_assessment_reviews_service(runtime) as reviews_service:
            reviews = await tools.get_human_review_disposition(
                reviews_service, disposition_payload
            )
        return _success_list_result(list(reviews))

    if tool_name == _GET_AUDIT_HISTORY_TOOL:
        try:
            audit_payload = GetAuditHistoryInput.model_validate(arguments)
        except ValidationError:
            return _bounded_error_result("validation_error", "Request validation failed.")
        async with _open_get_assessment_audit_history_service(runtime) as audit_service:
            events = await tools.get_audit_history(audit_service, audit_payload)
        return _success_list_result(list(events))

    return _bounded_error_result("unknown_tool", "Unknown tool.")


async def _handle_call_tool(
    ctx: ServerRequestContext[McpRuntime], params: types.CallToolRequestParams
) -> types.CallToolResult:
    """Dispatches one ``tools/call`` request, always emitting exactly one
    fixed-literal ``mcp.tool.completed`` event (success or failure; ADR-0020
    D15 -- no interpolation, no tool name, no other caller-controlled data
    ever enters the event string), and always returning a bounded result --
    an unexpected adapter defect is caught here as a last line of defense
    and mapped to a fixed, generic ``internal_error`` result, never a raw
    exception detail (ADR-0020's error-boundary category 3). Only
    ``Exception`` is ever caught, never ``BaseException`` -- a
    cancellation/``KeyboardInterrupt``/``SystemExit`` is never swallowed.

    ADR-0020 D14: a fresh, server-generated ``tool_call_id`` (UUID4) is
    generated once per call and passed to ``log_event()``'s own optional
    ``tool_call_id`` parameter, which attaches it as trusted structured
    operational metadata on the ``mcp.tool.completed`` record --
    non-identity, non-auth, never an ``AuditEvent`` actor, never returned to
    the caller (see ``_success_result``/``_success_list_result``/
    ``_bounded_error_result``, none of which ever receives it). An
    unrecognized ``tool_name`` is still never logged, trusted or not
    (ADR-0020 D15): only ``tool_call_id`` is passed to ``log_event()`` here.
    """
    runtime = ctx.lifespan_context
    tool_call_id = uuid4()
    tool_name = params.name
    arguments = params.arguments or {}
    try:
        try:
            result = await _dispatch_tool_call(runtime, tool_name, arguments)
        except Exception:
            result = _bounded_error_result("internal_error", _GENERIC_INTERNAL_ERROR_MESSAGE)
    finally:
        log_event(
            get_logger("mcp"), "mcp.tool.completed", component="mcp", tool_call_id=tool_call_id
        )
    return result


def _lifespan(
    runtime: McpRuntime,
) -> Callable[[Server[McpRuntime]], AbstractAsyncContextManager[McpRuntime]]:
    @asynccontextmanager
    async def _run(_: Server[McpRuntime]) -> AsyncIterator[McpRuntime]:
        yield runtime

    return _run


def create_server(runtime: McpRuntime) -> Server[McpRuntime]:
    """Builds the MCP protocol server bound to ``runtime``. Registers
    exactly the six ADR-0020 D5 tool handlers -- ``tools/list``/
    ``tools/call`` -- and nothing else (no resources, no prompts, no
    completion, no auth). Never opens any transport itself; see
    ``serve_stdio``."""
    return Server(
        _SERVER_NAME,
        version=_SERVER_VERSION,
        lifespan=_lifespan(runtime),
        on_list_tools=_handle_list_tools,
        on_call_tool=_handle_call_tool,
    )


async def serve_stdio(runtime: McpRuntime) -> None:
    """Serves ``runtime`` over stdio until the peer disconnects (ADR-0020
    D1). Uses only ``mcp.server.stdio.stdio_server`` -- the process's own
    stdin/stdout -- never an HTTP/SSE transport, a socket listener, or any
    other remote transport."""
    server = create_server(runtime)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


async def run_server() -> None:
    """Full server lifecycle: construct the runtime, log
    ``mcp.server.started`` (after construction, before accepting calls),
    serve stdio until the peer disconnects, then -- in a ``finally``, so it
    runs on every exit path -- dispose owned resources and log
    ``mcp.server.stopped`` exactly once, only after that disposal has
    completed (ADR-0020 D14/D15). The sole intended caller is
    ``backend/scripts/run_mcp_server.py``."""
    runtime = build_runtime()
    log_event(get_logger("mcp"), "mcp.server.started", component="mcp")
    try:
        await serve_stdio(runtime)
    finally:
        await runtime.shutdown()
        log_event(get_logger("mcp"), "mcp.server.stopped", component="mcp")
