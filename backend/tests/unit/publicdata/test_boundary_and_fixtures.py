"""Boundary and fixture guards for ``app.publicdata`` (ADR-0029 D4, D5).

1. The package opens no connection and runs no program (AST import scan, nothing is executed), and
   reaches nothing from the rest of the application that touches storage, models, or the API.
2. No application module imports it; the fetch and summary commands are the only command-line
   entry points allowed to use it, plus three 18D modules: the matcher and the composer may import
   only the parsed record models (``app.publicdata.records``); the runner is the one read-only
   loader of local snapshots (it may also import ``loader`` and ``nvd``) and opens no connection.
   Phase 17 adds one more read-only reader, ``app/realeval/sources.py`` (ADR-0031 D8), which may
   import ``kev``, ``loader``, ``nvd``, and ``records`` and writes nothing.
3. Committed fixtures are invented format fixtures: every CVE id is in the reserved-looking
   ``CVE-0000-`` range and every file says it is a format fixture, so no real record is committed
   by accident (real records would also need the whole data notice beside them).
"""

import ast
import re
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[3]
_APP = _BACKEND / "app"
_PKG = _APP / "publicdata"
_FETCH_PKG = _APP / "publicdata_fetch"
_COMMANDS = {
    _BACKEND / "scripts" / "fetch_public_dataset.py",
    _BACKEND / "scripts" / "summarize_public_dataset.py",
}
_ASSESS = _APP / "netobs" / "assess"
_RECORDS = {"app.publicdata.records"}
_ALLOWED_PUBLICDATA: dict[Path, set[str]] = {
    _ASSESS / "matching.py": _RECORDS,
    _ASSESS / "compose.py": _RECORDS,
    # the one read-only loader of local snapshots for an assessment
    _ASSESS / "runner.py": _RECORDS | {"app.publicdata.loader", "app.publicdata.nvd"},
    _ASSESS / "prebuilt_index.py": _RECORDS | {"app.publicdata.loader", "app.publicdata.nvd"},
}
_REALEVAL_READER = {
    "app.publicdata.kev",
    "app.publicdata.loader",
    "app.publicdata.nvd",
    "app.publicdata.records",
}
_ALLOWED_PUBLICDATA[_APP / "realeval" / "sources.py"] = _REALEVAL_READER
_FIX = _BACKEND / "tests" / "fixtures" / "publicdata"

_FORBIDDEN = (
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
    "subprocess",
    "multiprocessing",
    "asyncio",
    "app.services",
    "app.repositories",
    "app.db",
    "app.adapters",
    "app.analyst",
    "app.mcp",
    "app.api",
    "app.training",
    "app.evaluation",
    "app.retrieval",
    "app.orchestration",
    "app.netobs",
)


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def _matches(module: str, forbidden: str) -> bool:
    return module == forbidden or module.startswith(forbidden + ".")


def test_publicdata_package_has_no_egress_or_storage_imports() -> None:
    for path in sorted(_PKG.glob("*.py")):
        for module in _imports(path):
            for bad in _FORBIDDEN:
                assert not _matches(module, bad), f"{path.name} imports {module}"


def test_nothing_else_in_the_application_imports_the_package_yet() -> None:
    offenders = []
    paths = sorted(_APP.rglob("*.py")) + sorted(path for path in _COMMANDS if path.is_file())
    for path in paths:
        if path.is_relative_to(_PKG) or path.is_relative_to(_FETCH_PKG) or path in _COMMANDS:
            continue
        imported = {
            m
            for m in _imports(path)
            if _matches(m, "app.publicdata") or _matches(m, "app.publicdata_fetch")
        }
        imported -= _ALLOWED_PUBLICDATA.get(path, set())
        if imported:
            offenders.append(str(path.relative_to(_APP)))
    assert offenders == []


def test_fixtures_are_invented_format_fixtures() -> None:
    files = [p for p in _FIX.iterdir() if p.is_file()]
    assert files, "expected committed fixtures"
    cve_re = re.compile(r"CVE-\d{4}-\d{4,}")
    for path in files:
        text = path.read_text("utf-8")
        assert "FORMAT FIXTURE" in text.upper(), f"{path.name} must say it is a format fixture"
        for cve in cve_re.findall(text):
            assert cve.startswith("CVE-0000-"), f"{path.name} has a non-fixture CVE id: {cve}"
