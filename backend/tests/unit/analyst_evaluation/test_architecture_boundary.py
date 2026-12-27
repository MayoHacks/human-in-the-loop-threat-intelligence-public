"""Architecture-boundary tests (ADR-0015, companion plan section H.17,
items 14-15).

Item 14 mirrors ``backend/tests/unit/retrieval_evaluation/
test_architecture_boundary.py``'s exact technique -- an AST-based
forbidden-import scan over the new package's own files -- extended per
this package's fuller import table (H.9): also forbids ``app.db``/
``app.adapters``/``app.analyst``/``app.training``/``app.evaluation``, not
only ``app.services``/``app.repositories``.

Item 15 is the additive, required-for-7B (security-governance-reviewer
upgrade) production-import prohibition: no file under ``backend/app/``
(excluding ``app/analyst_evaluation/`` itself) or ``backend/scripts/`` may
import ``app.analyst_evaluation`` -- a regression guard protecting Tasks
7C-7F, which will actually wire ``AnalystAgent``/a benchmark CLI. Vacuously
true today (nothing outside this new package has any reason to reference
it yet); its value is as a mechanical guard against future drift.

**Task 7D addition (ADR-0015 J.5):** ``backend/scripts/run_analyst_benchmark.py``
is the one named, exact-path exception to item 15's scripts-directory
prohibition -- it is this package's own CLI composition root and must
import ``app.analyst_evaluation.{cases,benchmark}``. The exception is
scoped by resolved file path, never by filename/glob, so no other script
gains it implicitly. **``app/analyst_evaluation/benchmark.py`` needed no
exception for the separate, unrelated "does this package import
``app.analyst``" concern (item 14)** -- ADR-0015 D1's import table never
listed ``app.analyst.agent`` among ``benchmark.py``'s allowed imports, and
the corrected design (a local structural ``Protocol`` over
``app.schemas.analyst`` types) means ``benchmark.py`` contains zero
``app.analyst`` import token at all, so the existing, unmodified
``test_analyst_evaluation_package_imports_zero_services_repositories_db``
already passes against it -- not because of a new exception, but because
none is needed.
"""

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ANALYST_EVALUATION_PACKAGE_DIR = _REPO_ROOT / "app" / "analyst_evaluation"
_APP_DIR = _REPO_ROOT / "app"
_SCRIPTS_DIR = _REPO_ROOT / "scripts"

_FORBIDDEN_MODULE_PREFIXES = (
    "app.services",
    "app.repositories",
    "app.db",
    "app.adapters",
    "app.analyst",
    "app.training",
    "app.evaluation",
)

# Task 7C (ADR-0015 D6): metrics.py is explicitly authorized to reuse
# app.evaluation.metrics.MetricValue -- the existing, already-reviewed
# value type app.retrieval_evaluation.metrics also reuses -- and only that
# exact module. Every other app.evaluation.* import (including bare
# "app.evaluation" and every other submodule) remains forbidden by the
# blanket prefix above; this is a named exact-module exception, not a
# narrowing or removal of that prefix.
_ALLOWED_EXACT_MODULES = frozenset({"app.evaluation.metrics"})

# Task 7D (ADR-0015 J.5): the one named, exact-path exception to
# ``test_no_production_package_imports_analyst_evaluation``'s scripts-dir
# prohibition -- this package's own CLI composition root. Exact-path, not a
# filename/glob match, so no other script under backend/scripts/ gains this
# exception implicitly.
_ALLOWED_ANALYST_EVALUATION_IMPORTERS = frozenset(
    {(_SCRIPTS_DIR / "run_analyst_benchmark.py").resolve()}
)


def _offending_imports(imported: set[str]) -> set[str]:
    return {
        name
        for name in imported
        if name not in _ALLOWED_EXACT_MODULES
        and any(
            name == prefix or name.startswith(f"{prefix}.")
            for prefix in _FORBIDDEN_MODULE_PREFIXES
        )
    }


def _imported_module_names(source: str) -> set[str]:
    tree = ast.parse(source)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            names.add(node.module)
    return names


def test_analyst_evaluation_package_imports_zero_services_repositories_db() -> None:
    assert _ANALYST_EVALUATION_PACKAGE_DIR.is_dir(), (
        f"expected directory at {_ANALYST_EVALUATION_PACKAGE_DIR}"
    )
    python_files = sorted(_ANALYST_EVALUATION_PACKAGE_DIR.glob("*.py"))
    assert python_files, "expected at least one .py file in app/analyst_evaluation/"

    for path in python_files:
        source = path.read_text(encoding="utf-8")
        imported = _imported_module_names(source)
        offending = _offending_imports(imported)
        assert not offending, f"{path} imports forbidden module(s): {offending}"


def test_app_evaluation_metrics_is_the_sole_exception_to_the_app_evaluation_ban() -> None:
    allowed_source = "from app.evaluation.metrics import MetricValue\n"
    assert not _offending_imports(_imported_module_names(allowed_source))

    still_forbidden_sources = (
        "import app.evaluation\n",
        "from app.evaluation import metrics\n",
        "from app.evaluation.cases import EvaluationCase\n",
        "import app.evaluation.predictor\n",
        "from app.evaluation.dataset import DatasetManifest\n",
    )
    for source in still_forbidden_sources:
        offending = _offending_imports(_imported_module_names(source))
        assert offending, f"expected {source!r} to remain forbidden"


def _imports_analyst_evaluation(module_names: set[str]) -> bool:
    return any(
        name == "app.analyst_evaluation" or name.startswith("app.analyst_evaluation.")
        for name in module_names
    )


def test_no_production_package_imports_analyst_evaluation() -> None:
    offending_files: list[Path] = []

    for python_file in _APP_DIR.rglob("*.py"):
        if _ANALYST_EVALUATION_PACKAGE_DIR in python_file.parents:
            continue
        source = python_file.read_text(encoding="utf-8")
        if _imports_analyst_evaluation(_imported_module_names(source)):
            offending_files.append(python_file)

    if _SCRIPTS_DIR.is_dir():
        for python_file in _SCRIPTS_DIR.rglob("*.py"):
            if python_file.resolve() in _ALLOWED_ANALYST_EVALUATION_IMPORTERS:
                continue
            source = python_file.read_text(encoding="utf-8")
            if _imports_analyst_evaluation(_imported_module_names(source)):
                offending_files.append(python_file)

    assert not offending_files, (
        f"production/CLI file(s) import app.analyst_evaluation: {offending_files}"
    )


def test_run_analyst_benchmark_script_is_the_named_exception() -> None:
    """Confirms the exception is not dead code (the script really does
    import ``app.analyst_evaluation``) and that it is the only entry in
    ``_ALLOWED_ANALYST_EVALUATION_IMPORTERS``."""
    script_path = (_SCRIPTS_DIR / "run_analyst_benchmark.py").resolve()
    assert script_path.is_file(), f"expected {script_path} to exist"
    source = script_path.read_text(encoding="utf-8")
    assert _imports_analyst_evaluation(_imported_module_names(source)), (
        "expected run_analyst_benchmark.py to import app.analyst_evaluation"
    )
    assert frozenset({script_path}) == _ALLOWED_ANALYST_EVALUATION_IMPORTERS


def test_no_other_script_may_import_analyst_evaluation() -> None:
    """A second script (not a real file on disk, so it can never collide
    with the one named exception) importing ``app.analyst_evaluation``
    still fails ``_imports_analyst_evaluation`` directly -- proving the
    exact-path scoping (not a name/glob match) really excludes everything
    else."""
    other_script_source = "from app.analyst_evaluation.cases import build_case_set\n"
    assert _imports_analyst_evaluation(_imported_module_names(other_script_source))
    other_script_path = (_SCRIPTS_DIR / "some_other_script.py").resolve()
    assert other_script_path not in _ALLOWED_ANALYST_EVALUATION_IMPORTERS
