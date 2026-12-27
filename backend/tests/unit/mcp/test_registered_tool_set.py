"""Pins the exact ADR-0020 D5 six-tool registered set (mirrors the
exact-set-assertion style already used by
``backend/tests/api/test_http_health_and_openapi.py``'s OpenAPI-path pin).

**This is Task 13C's IMPLEMENTED-SURFACE protection, not the final Task
13D architecture-boundary artifact** -- that permanent, dedicated
``app/mcp/``-scoped structural test file
(``backend/tests/unit/mcp/test_architecture_boundary.py``, ADR-0020 D19)
remains Task 13D-owned and is deliberately NOT created by Task 13C. This
file exists only so no eventual seventh tool can be silently registered
without a human noticing this file fail.
"""

from app.mcp.server import REGISTERED_TOOL_NAMES, _tool_definitions

_EXPECTED_SIX_TOOL_NAMES = frozenset(
    {
        "get_system_readiness",
        "get_assessment",
        "list_assessments",
        "get_review_packet",
        "get_human_review_disposition",
        "get_audit_history",
    }
)


def test_registered_tool_names_are_exactly_the_adr_0020_six_tools() -> None:
    assert _EXPECTED_SIX_TOOL_NAMES == REGISTERED_TOOL_NAMES


def test_tool_definitions_advertise_exactly_the_registered_tool_names() -> None:
    advertised = {tool.name for tool in _tool_definitions()}
    assert advertised == REGISTERED_TOOL_NAMES
