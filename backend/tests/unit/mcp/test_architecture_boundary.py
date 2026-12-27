"""Final Phase 13 Task 13D.1 architecture-boundary artifact (ADR-0020 D19).

This is the PERMANENT ``app/mcp/``-scoped structural proof D19 requires --
distinct from, and not a replacement for, the interim Task 13B/13C
checkpoint tests it deliberately overlaps in places
(``test_registered_tool_set.py``'s allowlist pin,
``test_human_authority_import_boundary.py``'s mutation-path sweep,
``test_server_lifecycle.py``'s network-zero check). Those files are kept
unchanged; this file is the single canonical reference for "is Phase 13's
architectural boundary intact."

Pure AST/source inspection only -- this module never imports or executes
any scanned target file (mirrors ``test_human_authority_boundary.py``'s and
``test_mcp_sdk_import_isolation.py``'s established technique), so it never
requires the optional ``mcp`` SDK to be installed.

Distinguishes the COMPOSITION ROOT (``app/mcp/server.py``, which legitimately
imports ``app.adapters.*``/``app.db.engine`` to build the process-lifetime
runtime and per-call repository/service handles -- ADR-0020 D12) from the
TOOL-HANDLER layer (``app/mcp/tools.py``, which must never reach persistence
directly -- ADR-0020 D3). This file asserts the composition-root imports are
present in ``server.py`` (not merely absent from a blanket ban), and absent
from ``tools.py``.

**Disclosed, accepted, non-blocking residual limitation** (mirrors
``test_human_authority_boundary.py``'s own disclosed gap, re-disclosed here
per ADR-0020 D19's explicit instruction, since this file reuses that
detector rather than reimplementing it): ``find_forbidden_import_violations``
is a literal-name AST scan of import statements. A hypothetical
``from app.api.v1.deps import get_complete_assessment_review_service``
inside ``app/mcp/`` would evade it entirely -- that module re-exports
equivalent human-review write-path capability under different names
(``ReviewRepositoryDep``, ``get_complete_assessment_review_service``,
``CompleteAssessmentReviewServiceDep``). This file is a mechanical,
import-statement-level guard, not an exhaustive proof of the human-authority
boundary.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tests.unit.test_human_authority_boundary import find_forbidden_import_violations

_APP_MCP_DIR = Path(__file__).resolve().parents[3] / "app" / "mcp"
_SERVER_PATH = _APP_MCP_DIR / "server.py"
_TOOLS_PATH = _APP_MCP_DIR / "tools.py"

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

# tools.py's own approved import surface: MCP-local schemas, the six named
# app.services.* functions (ADR-0020 D3), the one D4 readiness exception,
# and stdlib/typing/SQLAlchemy-typing-only support. Never app.adapters.*,
# app.db.engine, app.mcp.server, app.review.*, app.orchestration.*, or
# app.api.*.
_TOOLS_APPROVED_MODULE_PREFIXES: tuple[str, ...] = (
    "__future__",
    "sqlalchemy.ext.asyncio",
    "app.db.readiness",
    "app.mcp.schemas",
    "app.services",
    "app.services.assessments",
    "app.services.audit",
    "app.services.review_packet",
)

_TOOLS_FORBIDDEN_MODULE_PREFIXES: tuple[str, ...] = (
    "app.adapters",
    "app.db.engine",
    "app.mcp.server",
    "app.services.reviews",
    "app.review",
    "app.orchestration",
    "app.api",
)

# Composition-root imports server.py is EXPECTED to carry (D12) -- asserted
# present, never banned, distinguishing this file's approach from a naive
# blanket "app.adapters is forbidden under app/mcp/" rule.
_SERVER_EXPECTED_COMPOSITION_ROOT_MODULE_PREFIXES: tuple[str, ...] = (
    "app.adapters.memory",
    "app.adapters.postgres.unit_of_work",
    "app.db.engine",
)

_GENERIC_EXECUTION_FORBIDDEN_IMPORTS: frozenset[str] = frozenset({"subprocess", "shlex", "pty"})
_GENERIC_EXECUTION_FORBIDDEN_CALL_NAMES: frozenset[str] = frozenset(
    {"eval", "exec", "compile", "__import__"}
)
_GENERIC_EXECUTION_FORBIDDEN_ATTRS: frozenset[str] = frozenset({"system", "popen"})

_NETWORK_FORBIDDEN_MODULE_NAMES: frozenset[str] = frozenset(
    {"uvicorn", "socket", "http.server", "asyncio.start_server"}
)
_NETWORK_FORBIDDEN_CALL_ATTRS: frozenset[str] = frozenset(
    {"streamable_http_app", "run_sse_async", "run_streamable_http_async", "sse_app", "start_server"}
)


def _iter_mcp_source_files() -> list[Path]:
    return sorted(_APP_MCP_DIR.rglob("*.py"))


def _module_name(node: ast.Import | ast.ImportFrom) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    return [node.module] if node.module is not None else []


def _matches_any_prefix(module_name: str, prefixes: tuple[str, ...]) -> bool:
    return any(module_name == prefix or module_name.startswith(f"{prefix}.") for prefix in prefixes)


def test_scanned_package_directory_exists_and_is_non_empty() -> None:
    assert _APP_MCP_DIR.is_dir()
    assert _iter_mcp_source_files()
    assert _SERVER_PATH.is_file()
    assert _TOOLS_PATH.is_file()


# --- 1. Final six-tool allowlist + registration-source consistency ----------


def test_final_registered_tool_set_is_exactly_the_adr_0020_six_tools() -> None:
    from app.mcp.server import REGISTERED_TOOL_NAMES

    assert REGISTERED_TOOL_NAMES == _EXPECTED_SIX_TOOL_NAMES


def test_advertised_tool_definitions_match_the_registered_constant_exactly() -> None:
    """The registration source (``_tool_definitions()``) must never diverge
    from the trusted ``REGISTERED_TOOL_NAMES`` constant -- catches a
    registration source that silently advertises a different set than the
    one this and other tests pin against."""
    from app.mcp.server import REGISTERED_TOOL_NAMES, _tool_definitions

    advertised = {tool.name for tool in _tool_definitions()}
    assert advertised == REGISTERED_TOOL_NAMES == _EXPECTED_SIX_TOOL_NAMES
    assert len(_tool_definitions()) == 6, "no duplicate/aliased tool definitions"


def test_no_stub_mutation_tool_name_is_registered() -> None:
    """A seventh tool materially named like a mutation/execution capability
    must never appear in the registered set -- this test fails loudly the
    moment such a name is added, rather than relying only on the exact-set
    equality assertion above to notice."""
    from app.mcp.server import REGISTERED_TOOL_NAMES

    forbidden_name_fragments = (
        "execute",
        "run_",
        "write",
        "delete",
        "modify",
        "approve",
        "reject",
        "escalate",
        "mutate",
        "update",
        "create",
        "scan",
        "exploit",
    )
    for name in REGISTERED_TOOL_NAMES:
        for fragment in forbidden_name_fragments:
            assert fragment not in name, f"tool {name!r} contains forbidden fragment {fragment!r}"


# --- 2. server.py -> tools.py one-way dependency + import-surface split -----


def test_tools_module_never_imports_server_module() -> None:
    tree = ast.parse(_TOOLS_PATH.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for module_name in _module_name(node):
                assert module_name != "app.mcp.server", "tools.py must never import app.mcp.server"


def test_tools_module_imports_only_the_approved_surface() -> None:
    """Exact-membership check, deliberately NOT prefix-matching: a bare
    ``"app.services"`` entry (needed verbatim for ``from app.services
    import ListAssessmentReviews``) must never silently also approve an
    unrelated future ``app.services.some_new_thing`` submodule import via
    dotted-prefix expansion -- each of the three named service modules
    must be its own exact, explicit allowlist entry."""
    tree = ast.parse(_TOOLS_PATH.read_text(encoding="utf-8"))
    offenders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for module_name in _module_name(node):
            looks_relevant = module_name.startswith("app.") or module_name.startswith("sqlalchemy")
            is_approved = module_name in _TOOLS_APPROVED_MODULE_PREFIXES
            if looks_relevant and not is_approved:
                offenders.append(module_name)
    assert offenders == [], f"tools.py imported unapproved module(s): {offenders}"


def test_tools_module_never_imports_the_forbidden_composition_root_surface() -> None:
    tree = ast.parse(_TOOLS_PATH.read_text(encoding="utf-8"))
    offenders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for module_name in _module_name(node):
            if _matches_any_prefix(module_name, _TOOLS_FORBIDDEN_MODULE_PREFIXES):
                offenders.append(module_name)
    assert offenders == [], f"tools.py imported forbidden module(s): {offenders}"


def test_server_module_carries_the_expected_composition_root_imports() -> None:
    """Composition-root imports are EXPECTED here (ADR-0020 D12) -- this is
    a presence assertion, not a prohibition, distinguishing server.py's
    legitimate role from tools.py's narrower one. If this ever fails
    because these imports were removed, that is itself worth investigating
    (a lifecycle-wiring regression), not merely a passing coincidence."""
    tree = ast.parse(_SERVER_PATH.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for module_name in _module_name(node):
            for prefix in _SERVER_EXPECTED_COMPOSITION_ROOT_MODULE_PREFIXES:
                if module_name == prefix or module_name.startswith(f"{prefix}."):
                    found.add(prefix)
    expected = set(_SERVER_EXPECTED_COMPOSITION_ROOT_MODULE_PREFIXES)
    assert found == expected, f"expected composition-root imports {expected}, found only {found}"


def test_ListAssessmentReviews_is_imported_only_via_the_approved_package_root() -> None:
    """ADR-0020 D6: reached only through ``from app.services import
    ListAssessmentReviews`` -- never ``app.services.reviews`` directly, in
    either tools.py or server.py."""
    for path in (_TOOLS_PATH, _SERVER_PATH):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "app.services.reviews":
                raise AssertionError(f"{path} imports app.services.reviews directly")


# --- 3. No forbidden human-review-write-path import (final artifact) --------


def test_no_mcp_module_imports_the_human_review_write_path() -> None:
    """Reuses (never reimplements) the Phase 8 detector, extended to
    app/mcp/ -- the same detection the interim
    ``test_human_authority_import_boundary.py`` already performs. Kept
    deliberately overlapping: this is now the PERMANENT D19 artifact: that
    file remains as an independently valuable, narrower-scoped historical
    regression."""
    violations_by_file: dict[str, list[str]] = {}
    for path in _iter_mcp_source_files():
        violations = find_forbidden_import_violations(path.read_text(encoding="utf-8"))
        if violations:
            violations_by_file[str(path)] = violations
    assert not violations_by_file, violations_by_file


# --- 4. No generic execution capability --------------------------------------


def _find_generic_execution_offenses(source: str) -> list[str]:
    tree = ast.parse(source)
    offenses: list[str] = []
    forbidden_imports = _GENERIC_EXECUTION_FORBIDDEN_IMPORTS
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in forbidden_imports:
                    offenses.append(f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module in forbidden_imports:
            offenses.append(f"from {node.module} import ...")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in _GENERIC_EXECUTION_FORBIDDEN_CALL_NAMES
        ):
            offenses.append(f"call {node.func.id}(...)")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _GENERIC_EXECUTION_FORBIDDEN_ATTRS
        ):
            offenses.append(f"call *.{node.func.attr}(...)")
    return offenses


def test_no_generic_execution_capability_anywhere_under_app_mcp() -> None:
    offenders: dict[str, list[str]] = {}
    for path in _iter_mcp_source_files():
        found = _find_generic_execution_offenses(path.read_text(encoding="utf-8"))
        if found:
            offenders[str(path)] = found
    assert not offenders, offenders


# --- 5. No remote/network transport capability -------------------------------


def _find_network_offenses(source: str) -> list[str]:
    tree = ast.parse(source)
    offenses: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _NETWORK_FORBIDDEN_MODULE_NAMES:
                    offenses.append(f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module in _NETWORK_FORBIDDEN_MODULE_NAMES:
            offenses.append(f"from {node.module} import ...")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _NETWORK_FORBIDDEN_CALL_ATTRS
        ):
            offenses.append(f"call *.{node.func.attr}(...)")
    return offenses


def test_no_remote_or_network_transport_capability_anywhere_under_app_mcp() -> None:
    """Deliberately overlaps ``test_server_lifecycle.py``'s existing
    network-zero structural check (kept unchanged) -- this is the
    permanent final artifact's own self-contained copy of that proof."""
    offenders: dict[str, list[str]] = {}
    for path in _iter_mcp_source_files():
        found = _find_network_offenses(path.read_text(encoding="utf-8"))
        if found:
            offenders[str(path)] = found
    assert not offenders, offenders


# --- 6. No app.api (HTTP/frontend transport) dependency ----------------------


def test_no_mcp_module_imports_app_api() -> None:
    offenders: dict[str, str] = {}
    for path in _iter_mcp_source_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for module_name in _module_name(node):
                if module_name == "app.api" or module_name.startswith("app.api."):
                    offenders[str(path)] = module_name
    assert not offenders, offenders
