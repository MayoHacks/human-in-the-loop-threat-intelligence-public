"""Architecture-boundary test (ADR-0013, Task 5A-4B, plan section J's
purity statement, widened 2026-08-03 per architecture-reviewer's gate-
resolution re-review, section AE): scans ``backend/app/claims/`` for any
repository-Protocol import (``app.repositories``) or ``app.services``
import and fails if one is found. Same technique already used for
``backend/app/explanation/``'s identical boundary test
(``tests/unit/explanation/test_architecture_boundary.py``) and the
generator's import-direction test (plan section B) -- widened here to
forbid `app.repositories` too, matching this task's own stronger rule.
"""

import ast
from pathlib import Path

_CLAIMS_PACKAGE_DIR = Path(__file__).resolve().parents[3] / "app" / "claims"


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


def test_claims_package_imports_zero_repository_or_app_services_modules() -> None:
    assert _CLAIMS_PACKAGE_DIR.is_dir(), f"expected directory at {_CLAIMS_PACKAGE_DIR}"
    python_files = sorted(
        path for path in _CLAIMS_PACKAGE_DIR.glob("*.py") if path.name != "__init__.py"
    )
    assert python_files, "expected at least one .py file in app/claims/"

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
        assert not offending, f"{path} imports repository/app.services module(s): {offending}"


def test_claims_package_covers_exactly_the_three_named_pure_modules() -> None:
    python_files = {
        path.name
        for path in _CLAIMS_PACKAGE_DIR.glob("*.py")
        if path.name != "__init__.py"
    }
    assert python_files == {"templates.py", "citation.py", "review_packet.py"}
