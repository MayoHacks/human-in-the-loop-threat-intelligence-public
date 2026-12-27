"""Import boundary of the real-evaluation package (ADR-0031 D8). AST scans; nothing is executed.

* ``app.realeval`` imports only the standard library, ``app.publicdata``, and itself, and none of
  the standard-library modules that can open a connection or run a program.
* Nothing in ``app/`` outside the package imports it, so no analyst, provider, MCP, API, database,
  service, retrieval, or orchestration code can reach it. (The one importer is the runner command
  of 17D, named in the allow-list.)
* The 17B modules write nothing: no file write, no directory creation.
"""

import ast
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[3]
_APP = _BACKEND / "app"
_PKG = _APP / "realeval"
_SCRIPTS = _BACKEND / "scripts"

_FORBIDDEN_STDLIB = {
    "socket",
    "ssl",
    "urllib",
    "http",
    "ftplib",
    "smtplib",
    "telnetlib",
    "subprocess",
    "multiprocessing",
    "asyncio",
    "shutil",
    "tempfile",
    "sqlite3",
}
_ALLOWED_INTERNAL = ("app.publicdata", "app.realeval")
_RESULT_WRITERS = {"runner.py", "report.py"}  # added by 17D; they alone may write result files
_ALLOWED_IMPORTERS: set[Path] = {(_SCRIPTS / "run_real_evaluation.py").resolve()}


def _modules(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None and node.level == 0:
            found.add(node.module)
    return found


def _matches(module: str, prefix: str) -> bool:
    return module == prefix or module.startswith(prefix + ".")


def test_the_package_exists_with_the_17b_modules() -> None:
    names = {path.name for path in _PKG.glob("*.py")}
    assert {
        "__init__.py",
        "records.py",
        "asof.py",
        "dataset.py",
        "leakage.py",
        "sources.py",
        "diagnostics.py",
    } <= names


def test_the_package_imports_only_the_standard_library_publicdata_and_itself() -> None:
    offenders: set[str] = set()
    for path in _PKG.rglob("*.py"):
        for module in _modules(path):
            top = module.split(".")[0]
            internal = any(_matches(module, allowed) for allowed in _ALLOWED_INTERNAL)
            if top not in sys.stdlib_module_names and not internal:
                offenders.add(f"{path.name}: {module}")
    assert offenders == set()  # no third-party module, nothing else from the application


def test_the_package_imports_nothing_that_reaches_the_network_or_runs_a_program() -> None:
    offenders = {
        f"{path.name}: {module}"
        for path in _PKG.rglob("*.py")
        for module in _modules(path)
        if module.split(".")[0] in _FORBIDDEN_STDLIB
    }
    assert offenders == set()


def test_nothing_outside_the_package_imports_it() -> None:
    importers = {
        path.resolve()
        for root in (_APP, _SCRIPTS)
        for path in root.rglob("*.py")
        if _PKG not in path.resolve().parents
        and any(_matches(module, "app.realeval") for module in _modules(path))
    }
    assert importers == _ALLOWED_IMPORTERS


def test_the_snapshot_readers_write_nothing() -> None:
    forbidden = (".write_text(", ".write_bytes(", ".mkdir(", ".unlink(", ".rename(", "os.replace(")
    for path in _PKG.glob("*.py"):
        if path.name in _RESULT_WRITERS:
            continue
        source = path.read_text("utf-8")
        for call in (*forbidden, "open("):
            assert call not in source, f"{path.name} contains {call}"
