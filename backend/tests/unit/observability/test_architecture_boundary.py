"""Architecture-boundary test (Phase 12 Tasks 12B/12C; ADR-0019's 12B task-
ownership section): scans ``backend/app/observability/`` for any import of
``app.review``, ``app.audit``, ``app.scoring``, ``app.orchestration``,
``app.repositories``, or ``app.services`` and fails if one is found -- the
new observability package is a pure, standalone cross-cutting concern with
no domain/persistence dependency of its own. Same AST-based technique
already used for ``backend/app/claims/``'s and
``backend/app/retrieval_evaluation/``'s own ``test_architecture_boundary.py``.

Task 12C (ADR-0019 scope note also recorded in
``app/observability/context.py``'s own module docstring) widens this scan
to also cover ``__init__.py`` -- previously exempted since it only
re-exported names from an already-scanned module, but now a deliberate,
authorized durability fix since this task directly changes ``__init__.py``'s
exports (adding ``get_correlation_id``).
"""

import ast
from pathlib import Path

_OBSERVABILITY_PACKAGE_DIR = Path(__file__).resolve().parents[3] / "app" / "observability"

_FORBIDDEN_PREFIXES = (
    "app.review",
    "app.audit",
    "app.scoring",
    "app.orchestration",
    "app.repositories",
    "app.services",
)


def _imported_module_names(source: str) -> set[str]:
    tree = ast.parse(source)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            names.add(node.module)
    return names


def test_observability_package_imports_zero_prohibited_domain_or_persistence_modules() -> None:
    assert _OBSERVABILITY_PACKAGE_DIR.is_dir(), (
        f"expected directory at {_OBSERVABILITY_PACKAGE_DIR}"
    )
    python_files = sorted(_OBSERVABILITY_PACKAGE_DIR.glob("*.py"))
    assert python_files, "expected at least one .py file in app/observability/"

    for path in python_files:
        source = path.read_text(encoding="utf-8")
        imported = _imported_module_names(source)
        offending = {
            name
            for name in imported
            if any(
                name == prefix or name.startswith(prefix + ".") for prefix in _FORBIDDEN_PREFIXES
            )
        }
        assert not offending, f"{path} imports forbidden module(s): {offending}"


def test_observability_package_covers_exactly_the_named_pure_modules() -> None:
    python_files = {
        path.name for path in _OBSERVABILITY_PACKAGE_DIR.glob("*.py") if path.name != "__init__.py"
    }
    assert python_files == {"logging.py", "context.py"}
