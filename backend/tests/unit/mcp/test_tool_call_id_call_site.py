"""Structural single-call-site regression for ``tool_call_id`` (Task 13B
D14 fix; ADR-0020 D14/D15).

``log_event()``'s optional ``tool_call_id`` parameter is intentionally
narrow -- ADR-0020 D14 requires it precisely because ``tool_call_id`` is a
distinct, non-HTTP-scoped concept ("it is not the HTTP ``X-Request-ID``...
reusing it here would blur a protocol boundary MCP calls simply don't
have"). Nothing in ``log_event()``'s own type signature prevents a future
HTTP or CLI call site, or a second MCP event, from also passing
``tool_call_id=`` -- only a dedicated structural test can catch that
architectural drift before it ships.

This file proves, by static AST inspection (never importing or executing
scanned source), that exactly one production call site in the entire
``backend/app/``/``backend/scripts/`` tree passes ``tool_call_id=`` to
``log_event(...)``, and that it is ``app/mcp/server.py``'s
``mcp.tool.completed`` call. Mirrors
``backend/tests/unit/mcp/test_mcp_sdk_import_isolation.py``'s existing
two-directory (``_APP_DIR``/``_SCRIPTS_DIR``) scan-root convention and
``backend/tests/unit/test_human_authority_boundary.py``'s AST-only,
no-execution-of-target-source technique.

**Disclosed, accepted, non-blocking residual limitations** (mirrors
``test_human_authority_boundary.py``'s own disclosed re-export-evasion
gap): this is a literal-call-site scan of direct ``log_event(...)``
invocations, keyed on the *callee* name only. Two evasions are known and
accepted, neither present in the codebase today: (1) a future wrapper
function that itself accepts a ``tool_call_id`` parameter and forwards it
into ``log_event(...)`` would not be attributed back to its own caller by
this scan -- only to the wrapper's own call site; (2) a call site that
imports ``log_event`` under a local alias (``from
app.observability.logging import log_event as le``) and calls it as
``le(...)`` would be invisible to this scan entirely, since it matches
neither the bare-name nor attribute-form check -- unlike
``test_human_authority_boundary.py``'s own import-level check, this scan
does not track ``ImportFrom`` aliasing back to a bound local name.
"""

from __future__ import annotations

import ast
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[3]
_SCAN_ROOTS: tuple[Path, ...] = (_BACKEND_DIR / "app", _BACKEND_DIR / "scripts")

_APPROVED_FILE = (_BACKEND_DIR / "app" / "mcp" / "server.py").resolve()
_APPROVED_EVENT_LITERAL = "mcp.tool.completed"


def _is_log_event_call(func: ast.expr) -> bool:
    return (isinstance(func, ast.Name) and func.id == "log_event") or (
        isinstance(func, ast.Attribute) and func.attr == "log_event"
    )


def _extract_event_literal(node: ast.Call) -> str | None:
    """Returns the call's ``event`` argument as a plain string literal --
    checked as either the second positional argument (every real call site
    today) or an ``event=`` keyword -- or ``None`` if it is not a literal
    string at all (a non-literal event value is reported as ``None``, not
    silently ignored, so a caller asserting exact equality against it
    fails loudly)."""
    if len(node.args) >= 2:
        candidate = node.args[1]
        if isinstance(candidate, ast.Constant) and isinstance(candidate.value, str):
            return candidate.value
        return None
    for keyword in node.keywords:
        if (
            keyword.arg == "event"
            and isinstance(keyword.value, ast.Constant)
            and isinstance(keyword.value.value, str)
        ):
            return keyword.value.value
    return None


def find_log_event_calls_with_tool_call_id(source: str) -> list[str | None]:
    """Walks ``source``'s AST for every ``log_event(...)`` call (bare-name
    or attribute-qualified) that carries an explicit ``tool_call_id=``
    keyword, returning one entry per match: that call's ``event`` argument
    literal, or ``None`` if it isn't a plain string literal. Never imports
    or executes ``source`` -- ``ast.parse`` only.
    """
    tree = ast.parse(source)
    matches: list[str | None] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _is_log_event_call(node.func):
            continue
        if not any(keyword.arg == "tool_call_id" for keyword in node.keywords):
            continue
        matches.append(_extract_event_literal(node))
    return matches


def _iter_scanned_source_files() -> list[Path]:
    files: list[Path] = []
    for root in _SCAN_ROOTS:
        files.extend(sorted(root.rglob("*.py")))
    return files


def test_scanned_roots_exist_and_are_non_empty() -> None:
    """Guards against this test silently passing over zero files if either
    scan root is ever renamed or moved."""
    for root in _SCAN_ROOTS:
        assert root.is_dir(), f"expected directory at {root}"
    assert _iter_scanned_source_files()


def test_tool_call_id_is_passed_to_log_event_from_exactly_one_approved_call_site() -> None:
    matches: list[tuple[Path, str | None]] = []
    for path in _iter_scanned_source_files():
        source = path.read_text(encoding="utf-8")
        for event_literal in find_log_event_calls_with_tool_call_id(source):
            matches.append((path, event_literal))

    assert len(matches) == 1, (
        "tool_call_id= must be passed to log_event() from exactly one "
        f"production call site (ADR-0020 D14); found: {matches}"
    )
    matched_path, matched_event = matches[0]
    assert matched_path.resolve() == _APPROVED_FILE, (
        f"tool_call_id= must be passed only from {_APPROVED_FILE}, found in {matched_path}"
    )
    assert matched_event == _APPROVED_EVENT_LITERAL, (
        f"the sole approved tool_call_id= call site must log the fixed literal "
        f"{_APPROVED_EVENT_LITERAL!r}, found {matched_event!r}"
    )


# --- self-test: proves the AST helper itself, independent of the real tree --


def test_helper_detects_a_bare_name_call_with_tool_call_id_and_matching_event() -> None:
    source = (
        "log_event(get_logger('mcp'), 'mcp.tool.completed', "
        "component='mcp', tool_call_id=tool_call_id)\n"
    )
    assert find_log_event_calls_with_tool_call_id(source) == ["mcp.tool.completed"]


def test_helper_detects_an_attribute_qualified_call() -> None:
    source = (
        "observability.log_event(logger, 'mcp.tool.completed', "
        "component='mcp', tool_call_id=x)\n"
    )
    assert find_log_event_calls_with_tool_call_id(source) == ["mcp.tool.completed"]


def test_helper_ignores_a_log_event_call_without_tool_call_id() -> None:
    source = "log_event(logger, 'other.event', component='api')\n"
    assert find_log_event_calls_with_tool_call_id(source) == []


def test_helper_ignores_an_unrelated_function_sharing_the_keyword_name() -> None:
    source = "some_other_function(logger, 'mcp.tool.completed', tool_call_id=x)\n"
    assert find_log_event_calls_with_tool_call_id(source) == []


def test_helper_still_reports_a_mismatched_event_literal() -> None:
    """A call carrying ``tool_call_id=`` but a DIFFERENT event literal is
    still detected -- the helper reports what it finds; the production
    sweep test's own equality assertion is what fails it."""
    source = "log_event(logger, 'mcp.server.started', component='mcp', tool_call_id=x)\n"
    assert find_log_event_calls_with_tool_call_id(source) == ["mcp.server.started"]


def test_helper_reports_none_for_a_non_literal_event_argument() -> None:
    source = "log_event(logger, some_dynamic_event, component='mcp', tool_call_id=x)\n"
    assert find_log_event_calls_with_tool_call_id(source) == [None]


def test_helper_detects_event_passed_as_a_keyword_argument() -> None:
    source = "log_event(logger, component='mcp', event='mcp.tool.completed', tool_call_id=x)\n"
    assert find_log_event_calls_with_tool_call_id(source) == ["mcp.tool.completed"]
