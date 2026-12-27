"""Phase 13 Task 13B: controlled agent tool exposure (MCP adapter,
read-only capability surface).

See ``docs/adr/0020-define-phase-13-controlled-agent-tool-exposure.md``
for the full architecture decision. This package is a thin protocol
adapter over the existing, unmodified ``app/services/*`` application-
service boundary -- it never duplicates or reimplements business logic
(ADR-0020's own architecture diagram).

Deliberately empty beyond this docstring: this ``__init__.py`` never
imports the third-party ``mcp`` package (enforced by
``backend/tests/unit/mcp/test_mcp_sdk_import_isolation.py``), and never
imports anything from ``app.mcp.server`` -- importing this package must
never require the optional ``mcp`` SDK extra to be installed.
"""
