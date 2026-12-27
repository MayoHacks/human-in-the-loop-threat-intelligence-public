"""Phase 13 Task 13B -- INTERIM human-authority import-boundary safeguard
over ``app/mcp/`` (ADR-0020 D6).

**This is an INTERIM Task 13B safeguard, not the final Task 13D D19
architecture-boundary artifact** (``backend/tests/unit/mcp/
test_architecture_boundary.py``, which this task deliberately does NOT
create -- that dedicated, ``app/mcp/``-scoped file, with its own service-
boundary/read-only/tool-allowlist/adversarial-input/concurrency/E2E/
network-zero test matrix, is Task 13D-owned per ADR-0020 D19).

Reuses -- never reimplements -- ``find_forbidden_import_violations`` from
``backend/tests/unit/test_human_authority_boundary.py`` (Phase 8 Task 8F;
ADR-0016 D15), extending its detection to a THIRD scan root: ``app/mcp/``.
That function's own docstring already discloses its residual limitation
(an ``app/api/v1/deps.py``-style re-export evasion gap under a different
name); this file re-discloses the same limitation rather than claiming
exhaustive proof.
"""

from pathlib import Path

from tests.unit.test_human_authority_boundary import find_forbidden_import_violations

_MCP_PACKAGE_DIR = Path(__file__).resolve().parents[3] / "app" / "mcp"


def _iter_scanned_source_files() -> list[Path]:
    return sorted(_MCP_PACKAGE_DIR.rglob("*.py"))


def test_scanned_package_directory_exists_and_is_non_empty() -> None:
    """Guards against this test silently passing over zero files if
    ``app/mcp/`` is ever renamed or moved."""
    assert _MCP_PACKAGE_DIR.is_dir()
    assert _iter_scanned_source_files()


def test_mcp_package_never_imports_human_review_write_path() -> None:
    """The actual production assertion: sweep every ``.py`` file under
    ``app/mcp/`` and assert none of them trip
    ``find_forbidden_import_violations``'s four detection rules (direct
    ``app.review.workflow``/``app.orchestration.pipeline``/
    ``app.services.reviews`` imports, the forbidden-symbol re-export gap,
    and the supplementary plain-``import``-plus-attribute-access check).
    Source is read via ``.read_text()`` and inspected via ``ast.parse()``
    only -- never imported or executed."""
    violations_by_file: dict[str, list[str]] = {}
    for path in _iter_scanned_source_files():
        source = path.read_text(encoding="utf-8")
        violations = find_forbidden_import_violations(source)
        if violations:
            violations_by_file[str(path)] = violations

    assert not violations_by_file, (
        "app/mcp/ must never import the human-review write path: "
        f"{violations_by_file}"
    )
