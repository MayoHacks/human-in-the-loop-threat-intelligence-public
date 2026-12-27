"""Architecture boundary for the scan runner (ADR-0032 D6, D10; ``docs/safety-and-scope.md``).

AST-based import scans (no import is executed):

1. ``app.netscan`` is the **only** package under ``app/`` and ``scripts/`` that imports
   ``subprocess``; it is the only code that starts a program.
2. ``app.netscan`` imports no networking module: only Nmap sends packets. It also imports no
   ``logging`` (so no code path can write scan content to a log), no analyst, MCP, provider, storage
   or API package, and no ``app.netobs`` module other than the three it needs for the hand-off.
3. No analyst, MCP or provider module, and no scheduled code, can reach the scan code, and **nothing
   outside ``app.netscan`` imports it yet**: the API routes arrive in work item 19D, which adds its
   modules to ``_ALLOWED_IMPORTERS`` here as a reviewed decision.
4. No ``print`` call and no ``shell=True`` appears anywhere in the package.
"""

import ast
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[3]
_APP = _BACKEND / "app"
_SCRIPTS = _BACKEND / "scripts"
_NETSCAN = _APP / "netscan"

_FORBIDDEN_IN_NETSCAN = (
    "socket",
    "ssl",
    "urllib",
    "http",
    "httpx",
    "requests",
    "aiohttp",
    "smtplib",
    "ftplib",
    "telnetlib",
    "asyncio",
    "multiprocessing",
    "logging",
    "app.analyst",
    "app.mcp",
    "app.api",
    "app.services",
    "app.repositories",
    "app.db",
    "app.adapters",
    "app.training",
    "app.evaluation",
    "app.retrieval",
    "app.orchestration",
    "app.publicdata",
    "app.publicdata_fetch",
)

_NETOBS_MODULES_NETSCAN_MAY_IMPORT = {
    "app.netobs.mode",
    "app.netobs.importer",
    "app.netobs.records",
    "app.netobs.assess.runner",
    "app.netobs.assess.store",
}
"""The existing importer and assessment, the attestation text (``records``), and the mode
(``wiring`` builds the manager only when the mode is active). Nothing else of ``app.netobs`` is
needed, so nothing else is allowed."""

_ALLOWED_IMPORTERS: set[Path] = {
    (_APP / "api" / "app.py").resolve(),
    (_APP / "api" / "v1" / "errors.py").resolve(),
    (_APP / "api" / "v1" / "routes" / "network_scan.py").resolve(),
}
"""Modules outside ``app.netscan`` that may import it (work item 19D): the application factory (the
scan manager, the token, the shutdown hook), the error mapping, and the scan routes. Nothing else:
no command, no analyst, MCP or provider module, and no other API module."""


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text("utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None and node.level == 0:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def _matches(module: str, prefixes: tuple[str, ...]) -> bool:
    return any(module == p or module.startswith(p + ".") for p in prefixes)


def _python_files(*roots: Path) -> list[Path]:
    return [path for root in roots for path in root.rglob("*.py")]


def test_the_package_exists_with_its_modules() -> None:
    names = {path.name for path in _NETSCAN.glob("*.py")}
    assert {"manager.py", "processes.py", "target.py", "profiles.py", "record.py"} <= names


def test_only_netscan_imports_subprocess() -> None:
    offenders = {
        str(path.relative_to(_BACKEND))
        for path in _python_files(_APP, _SCRIPTS)
        if _NETSCAN not in path.resolve().parents
        and any(_matches(m, ("subprocess",)) for m in _imported_modules(path))
    }
    assert offenders == set()


def test_only_the_processes_module_of_netscan_imports_subprocess() -> None:
    holders = {
        path.name
        for path in _python_files(_NETSCAN)
        if any(_matches(m, ("subprocess",)) for m in _imported_modules(path))
    }
    assert holders == {"processes.py"}


def test_netscan_imports_no_networking_module_and_nothing_that_writes_a_log() -> None:
    offenders = {
        f"{path.name}: {module}"
        for path in _python_files(_NETSCAN)
        for module in _imported_modules(path)
        if _matches(module, _FORBIDDEN_IN_NETSCAN)
    }
    assert offenders == set()


def test_netscan_reaches_only_the_named_netobs_modules() -> None:
    reached = {
        module
        for path in _python_files(_NETSCAN)
        for module in _imported_modules(path)
        if _matches(module, ("app.netobs",))
    }
    allowed = tuple(_NETOBS_MODULES_NETSCAN_MAY_IMPORT)
    unexpected = {m for m in reached if m != "app.netobs" and not _matches(m, allowed)}
    assert unexpected == set()
    # and each of the four is in fact used, so the allow-list cannot drift wider than the code
    assert {m for m in allowed if any(_matches(r, (m,)) for r in reached)} == set(allowed)


def test_only_the_hand_off_and_the_record_import_netobs() -> None:
    holders = {
        path.name
        for path in _python_files(_NETSCAN)
        if any(_matches(m, ("app.netobs",)) for m in _imported_modules(path))
    }
    assert holders == {"handoff.py", "record.py", "wiring.py"}


def test_no_analyst_provider_or_mcp_module_can_reach_the_scan_code() -> None:
    offenders = {
        f"{path.relative_to(_BACKEND)}: {module}"
        for package in (_APP / "analyst", _APP / "mcp")
        for path in package.rglob("*.py")
        for module in _imported_modules(path)
        if _matches(module, ("app.netscan",))
    }
    assert offenders == set()


def test_only_the_three_named_api_modules_import_the_scan_code() -> None:
    importers = {
        path.resolve()
        for path in _python_files(_APP, _SCRIPTS)
        if _NETSCAN not in path.resolve().parents
        and any(_matches(m, ("app.netscan",)) for m in _imported_modules(path))
    }
    assert importers == _ALLOWED_IMPORTERS


def test_no_command_and_no_scheduled_code_imports_the_scan_code() -> None:
    scripts = {
        path.name
        for path in _python_files(_SCRIPTS)
        if any(_matches(m, ("app.netscan",)) for m in _imported_modules(path))
    }
    assert scripts == set()


def test_netscan_never_prints_and_never_uses_a_shell() -> None:
    for path in _python_files(_NETSCAN):
        tree = ast.parse(path.read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"print", "eval", "exec"}, f"{path.name}: {node.func.id}"
            if isinstance(node, ast.keyword) and node.arg == "shell":
                assert isinstance(node.value, ast.Constant) and node.value.value is False, (
                    f"{path.name}: shell must be False"
                )
        text = path.read_text("utf-8")
        for forbidden in ("os.system", "os.popen", "shell=True", "Popen(shell"):
            assert forbidden not in text, f"{path.name}: {forbidden}"


def test_no_module_outside_netscan_can_run_a_program_in_any_other_way() -> None:
    """The ``subprocess`` rule is not the only way to start a program: ``os.system``, ``os.popen``,
    the ``os.spawn*`` and ``os.exec*`` families, ``os.startfile``, ``ctypes`` and ``pty`` are all
    absent from every application and script module outside ``app.netscan``."""
    banned_attributes = {"system", "popen", "startfile"}
    banned_prefixes = ("spawn", "exec")
    banned_modules = ("ctypes", "pty", "pexpect", "webbrowser")
    offenders: set[str] = set()
    for path in _python_files(_APP, _SCRIPTS):
        if _NETSCAN in path.resolve().parents:
            continue
        name = str(path.relative_to(_BACKEND))
        tree = ast.parse(path.read_text("utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "os"
                and (node.attr in banned_attributes or node.attr.startswith(banned_prefixes))
            ):
                offenders.add(f"{name}: os.{node.attr}")
        offenders.update(
            f"{name}: {m}" for m in _imported_modules(path) if _matches(m, banned_modules)
        )
    assert offenders == set()


def test_the_import_scans_are_complete_no_relative_or_dynamic_import_exists() -> None:
    """The scans above read absolute ``import`` statements. They would miss a relative import
    (``from ..netscan import x``) or ``__import__`` / ``importlib.import_module``, so none of those
    appears anywhere in the application or the scripts outside ``app.netscan``."""
    offenders: set[str] = set()
    for path in _python_files(_APP, _SCRIPTS):
        if _NETSCAN in path.resolve().parents:
            continue
        name = str(path.relative_to(_BACKEND))
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level > 0:
                offenders.add(f"{name}: relative import")
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name) and func.id == "__import__":
                    offenders.add(f"{name}: __import__")
                if isinstance(func, ast.Attribute) and func.attr == "import_module":
                    offenders.add(f"{name}: import_module")
    assert offenders == set()
