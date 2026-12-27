"""Architecture-boundary test (Phase 12 Task 12D; ADR-0019 D10-D13): scans
exactly ``backend/app/api/v1/routes/readiness.py`` for any import of
``app.review``, ``app.audit``, ``app.scoring``, ``app.orchestration``,
``app.repositories``, or ``app.services`` and fails if one is found -- the
readiness route is a pure FastAPI/Starlette/SQLAlchemy connectivity probe
with no domain/persistence/service dependency of its own. Same AST-based
technique already used for ``backend/tests/unit/observability/
test_architecture_boundary.py`` and ``backend/tests/unit/claims/
test_architecture_boundary.py``.

Deliberately scoped to this one file, not the whole
``backend/app/api/v1/routes/`` directory: ``models.py`` in that same
directory already legitimately imports ``app.services.training_commands``
(a pre-existing, approved, unrelated import), so a directory-wide scan
would fail on it for reasons unrelated to this task.
"""

import ast
from pathlib import Path

_READINESS_MODULE_PATH = (
    Path(__file__).resolve().parents[2] / "app" / "api" / "v1" / "routes" / "readiness.py"
)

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


def test_readiness_route_module_exists() -> None:
    assert _READINESS_MODULE_PATH.is_file(), (
        f"expected the readiness route module at {_READINESS_MODULE_PATH}"
    )


def test_readiness_route_imports_zero_prohibited_domain_or_persistence_modules() -> None:
    assert _READINESS_MODULE_PATH.is_file(), (
        f"expected the readiness route module at {_READINESS_MODULE_PATH}"
    )
    source = _READINESS_MODULE_PATH.read_text(encoding="utf-8")
    imported = _imported_module_names(source)
    offending = {
        name
        for name in imported
        if any(name == prefix or name.startswith(prefix + ".") for prefix in _FORBIDDEN_PREFIXES)
    }
    assert not offending, f"{_READINESS_MODULE_PATH} imports forbidden module(s): {offending}"
