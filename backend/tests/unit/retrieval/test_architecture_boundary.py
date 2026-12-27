"""Architecture-boundary test (ADR-0013, Task 5A-3; docs/architecture.md's
module-tree purity claim, corrected 2026-08-07 during Phase 5A merge-
readiness remediation): scans ``backend/app/retrieval/`` for any
``app.services`` import and fails if one is found. ``app.repositories``
imports are permitted only for the one already-documented, narrow exception
-- ``lexical.py``'s constructor-injected ``EvidenceChunkRepository``/
``EvidenceDocumentRepository`` Protocol types (see that module's own
docstring for why) -- so this test also fails if any *other* file in the
package imports ``app.repositories``, or if ``lexical.py`` imports anything
from ``app.repositories`` beyond that named pair. Same technique already
used for ``backend/app/explanation/``'s and ``backend/app/claims/``'s
identical boundary tests.
"""

import ast
from pathlib import Path

_RETRIEVAL_PACKAGE_DIR = Path(__file__).resolve().parents[3] / "app" / "retrieval"

# The one documented, permitted app.repositories import in this package --
# see lexical.py's own "Why LexicalRetriever also needs an
# EvidenceDocumentRepository" docstring section.
_PERMITTED_REPOSITORY_IMPORT_FILE = "lexical.py"
_PERMITTED_REPOSITORY_IMPORT_MODULE = "app.repositories.retrieval_interfaces"
_PERMITTED_REPOSITORY_IMPORT_NAMES = frozenset(
    {"EvidenceChunkRepository", "EvidenceDocumentRepository"}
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


def _imported_names_from_module(source: str, module: str) -> set[str]:
    tree = ast.parse(source)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == module:
            names.update(alias.name for alias in node.names)
    return names


def test_retrieval_package_imports_zero_app_services_modules() -> None:
    assert _RETRIEVAL_PACKAGE_DIR.is_dir(), f"expected directory at {_RETRIEVAL_PACKAGE_DIR}"
    python_files = sorted(
        path for path in _RETRIEVAL_PACKAGE_DIR.glob("*.py") if path.name != "__init__.py"
    )
    assert python_files, "expected at least one .py file in app/retrieval/"

    for path in python_files:
        source = path.read_text(encoding="utf-8")
        imported = _imported_module_names(source)
        offending = {
            name for name in imported if name == "app.services" or name.startswith("app.services.")
        }
        assert not offending, f"{path} imports app.services module(s): {offending}"


def test_retrieval_package_repository_imports_are_limited_to_the_one_named_exception() -> None:
    python_files = sorted(
        path for path in _RETRIEVAL_PACKAGE_DIR.glob("*.py") if path.name != "__init__.py"
    )
    assert python_files, "expected at least one .py file in app/retrieval/"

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
