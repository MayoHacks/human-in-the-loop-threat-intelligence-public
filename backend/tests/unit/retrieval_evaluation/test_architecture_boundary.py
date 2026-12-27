"""Architecture-boundary test (ADR-0013, Task 5A-5): scans
``backend/app/retrieval_evaluation/`` for any ``app.services``/
``app.repositories`` import and fails if one is found. Same technique
already used for ``app.explanation``'s/``app.claims``'s import-direction
tests."""

import ast
from pathlib import Path

_PACKAGE_DIR = Path(__file__).resolve().parents[3] / "app" / "retrieval_evaluation"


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


def test_retrieval_evaluation_package_imports_zero_services_or_repositories_modules() -> None:
    assert _PACKAGE_DIR.is_dir(), f"expected directory at {_PACKAGE_DIR}"
    python_files = sorted(_PACKAGE_DIR.glob("*.py"))
    assert python_files, "expected at least one .py file in app/retrieval_evaluation/"

    for path in python_files:
        source = path.read_text(encoding="utf-8")
        imported = _imported_module_names(source)
        offending = {
            name
            for name in imported
            if name == "app.services"
            or name.startswith("app.services.")
            or name == "app.repositories"
            or name.startswith("app.repositories.")
        }
        assert not offending, f"{path} imports app.services/app.repositories module(s): {offending}"
