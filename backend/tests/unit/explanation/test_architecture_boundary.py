"""Architecture-boundary test (ADR-0013, Task 5A-4A, plan section H's
layering fix -- resolves architecture-reviewer finding AR-1): scans
``backend/app/explanation/`` for any ``app.services`` import and fails if
one is found. Same technique already used for the generator's
import-direction test (plan section B).

Widened 2026-08-07 during Phase 5A merge-readiness remediation:
``app.repositories`` imports are permitted only for the one already-
documented, narrow exception -- ``packet.py``'s ``ExplanationAggregateError``
(reused, not redefined, from ``app.repositories.errors`` -- see that
module's own docstring) -- so this also fails if any *other* file in the
package imports ``app.repositories``, or if ``packet.py`` imports anything
from ``app.repositories`` beyond that one name."""

import ast
from pathlib import Path

_EXPLANATION_PACKAGE_DIR = Path(__file__).resolve().parents[3] / "app" / "explanation"

# The one documented, permitted app.repositories import in this package --
# see packet.py's own module docstring.
_PERMITTED_REPOSITORY_IMPORT_FILE = "packet.py"
_PERMITTED_REPOSITORY_IMPORT_MODULE = "app.repositories.errors"
_PERMITTED_REPOSITORY_IMPORT_NAMES = frozenset({"ExplanationAggregateError"})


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


def _imported_names_from_module(source: str, module: str) -> set[str]:
    tree = ast.parse(source)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == module:
            names.update(alias.name for alias in node.names)
    return names


def test_explanation_package_imports_zero_app_services_modules() -> None:
    assert _EXPLANATION_PACKAGE_DIR.is_dir(), f"expected directory at {_EXPLANATION_PACKAGE_DIR}"
    python_files = sorted(_EXPLANATION_PACKAGE_DIR.glob("*.py"))
    assert python_files, "expected at least one .py file in app/explanation/"

    for path in python_files:
        source = path.read_text(encoding="utf-8")
        imported = _imported_module_names(source)
        offending = {
            name
            for name in imported
            if name == "app.services" or name.startswith("app.services.")
        }
        assert not offending, f"{path} imports app.services module(s): {offending}"


def test_explanation_package_repository_imports_are_limited_to_the_one_named_exception() -> None:
    python_files = sorted(_EXPLANATION_PACKAGE_DIR.glob("*.py"))
    assert python_files, "expected at least one .py file in app/explanation/"

    for path in python_files:
        source = path.read_text(encoding="utf-8")
        imported = _imported_module_names(source)
        repository_imports = {
            name
            for name in imported
            if name == "app.repositories" or name.startswith("app.repositories.")
        }
        if path.name == _PERMITTED_REPOSITORY_IMPORT_FILE:
            assert repository_imports == {_PERMITTED_REPOSITORY_IMPORT_MODULE}, (
                f"{path} imports unexpected app.repositories module(s) beyond the one "
                f"documented exception: {repository_imports}"
            )
            imported_names = _imported_names_from_module(
                source, _PERMITTED_REPOSITORY_IMPORT_MODULE
            )
            assert imported_names == _PERMITTED_REPOSITORY_IMPORT_NAMES, (
                f"{path} imports unexpected name(s) from "
                f"{_PERMITTED_REPOSITORY_IMPORT_MODULE}: "
                f"{imported_names - _PERMITTED_REPOSITORY_IMPORT_NAMES}"
            )
        else:
            assert not repository_imports, (
                f"{path} imports app.repositories module(s) outside the one documented "
                f"exception ({_PERMITTED_REPOSITORY_IMPORT_FILE}): {repository_imports}"
            )
