"""Architecture boundary for network observations (ADR-0030 D5, ``docs/safety-and-scope.md``).

Three mechanical guards, all AST-based import scans (no import is executed):

1. **No egress, no execution.** ``app.netobs`` imports no module that can open a connection or
   run a program (``socket``, ``ssl``, ``urllib``, ``http``, ``httpx``, ``requests``, ``aiohttp``,
   ``smtplib``, ``ftplib``, ``telnetlib``, ``subprocess``, ``multiprocessing``, ``asyncio``), and
   nothing from the rest of the application that touches storage, models, the network, or the API.
2. **The data cannot reach an external provider.** No module under ``app/analyst`` (which holds
   the providers) or ``app/mcp`` imports ``app.netobs``.
3. **Only the approved commands, the read-only API, and two scan-runner modules use the
   package**: no other module under ``app/`` or ``scripts/`` imports ``app.netobs``. The two
   ``app.netscan`` modules (the hand-off to the importer and assessment, and the scan record's
   attestation text) are named in ``_SCAN_RUNNER`` (ADR-0032 D6, Phase 19C); ``app.netobs`` itself
   imports nothing from ``app.netscan``, which is one of the forbidden imports below.
"""

import ast
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[3]
_APP = _BACKEND / "app"
_SCRIPTS = _BACKEND / "scripts"
_NETOBS = _APP / "netobs"
_SCAN_RUNNER = {
    (_APP / "netscan" / "handoff.py").resolve(),
    (_APP / "netscan" / "record.py").resolve(),
    (_APP / "netscan" / "wiring.py").resolve(),
}
"""The only ``app.netscan`` modules allowed to import ``app.netobs``: ``handoff.py`` (the importer
and the assessment runner and writer, ADR-0032 D8), ``record.py`` (the attestation text) and
``wiring.py`` (the observations directory and the mode)."""
_IMPORT_COMMANDS = {
    (_SCRIPTS / "import_network_observations.py").resolve(),
    (_SCRIPTS / "import_asset_list.py").resolve(),
    (_SCRIPTS / "summarize_network_observations.py").resolve(),
    (_SCRIPTS / "accept_baseline.py").resolve(),
    (_SCRIPTS / "assess_network_observations.py").resolve(),
    (_SCRIPTS / "build_vulnerability_index.py").resolve(),
}

_FORBIDDEN_IN_NETOBS = (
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
    "app.netscan",
)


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


def test_netobs_imports_nothing_that_can_reach_the_network_or_run_a_program() -> None:
    offenders = {
        f"{path.relative_to(_BACKEND)}: {module}"
        for path in _NETOBS.rglob("*.py")
        for module in _imported_modules(path)
        if _matches(module, _FORBIDDEN_IN_NETOBS)
    }
    assert offenders == set()


def test_netobs_files_exist() -> None:
    assert all(
        (_NETOBS / name).is_file()
        for name in ("importer.py", "nmap_xml.py", "csv_assets.py", "summary.py")
    )


def test_analyst_providers_and_mcp_cannot_reach_the_observation_types() -> None:
    offenders = {
        f"{path.relative_to(_BACKEND)}: {module}"
        for package in (_APP / "analyst", _APP / "mcp")
        for path in package.rglob("*.py")
        for module in _imported_modules(path)
        if _matches(module, ("app.netobs",))
    }
    assert offenders == set()


_API_READERS = {
    (_APP / "api" / "app.py").resolve(),
    (_APP / "api" / "v1" / "errors.py").resolve(),
    (_APP / "api" / "v1" / "routes" / "network.py").resolve(),
    (_APP / "api" / "v1" / "routes" / "network_scan.py").resolve(),
    (_APP / "api" / "v1" / "routes" / "network_labels.py").resolve(),
}
_LABEL_ROUTES = (_APP / "api" / "v1" / "routes" / "network_labels.py").resolve()


def test_only_the_import_commands_and_the_read_only_api_import_the_package() -> None:
    importers = {
        path.resolve()
        for root in (_APP, _SCRIPTS)
        for path in root.rglob("*.py")
        if _NETOBS not in path.resolve().parents
        and any(_matches(m, ("app.netobs",)) for m in _imported_modules(path))
    }
    assert importers == _IMPORT_COMMANDS | _API_READERS | _SCAN_RUNNER


def test_the_api_may_import_only_the_reader_the_reports_and_for_labels_the_label_module() -> None:
    """ADR-0018 amendments (18E, 18H, 19I): of ``app.netobs`` the API imports ``reader`` (read-only)
    and ``reports`` (the writer of local reports) and nothing else, so the import path, the parsers,
    and the records stay out of the web process's reach. Only the label routes' module also imports
    ``labels`` (the writer of the person's device names)."""
    for path in _API_READERS:
        allowed = ["app.netobs.reader", "app.netobs.reports"]
        if path == _LABEL_ROUTES:
            allowed.append("app.netobs.labels")
        for module in _imported_modules(path):
            if module == "app.netobs":  # the bare package from ``from app.netobs import reader``
                continue
            if _matches(module, ("app.netobs",)):
                assert _matches(module, tuple(allowed)), f"{path.name} imports {module}"


def test_only_the_label_routes_the_report_writer_and_tests_import_the_label_store() -> None:
    """ADR-0030 amendment 2026-11-26 (19I, items 4g and 4j): a name never influences a device type,
    a status, a finding, or a rule, and the store that holds the identity key has two readers: the
    label routes (the person's own act through the application) and the report writer (which copies
    the current name into a report). Nothing under ``app/netobs/assess``, no command, no scan-runner
    module, and no analyst, provider, or MCP module can reach it."""
    store = "app.netobs.labels"
    importers = {
        path.resolve()
        for root in (_APP, _SCRIPTS)
        for path in root.rglob("*.py")
        if any(_matches(m, (store,)) for m in _imported_modules(path))
    }
    assert importers == {_LABEL_ROUTES, (_NETOBS / "reports.py").resolve()}
    for path in (_NETOBS / "assess").rglob("*.py"):
        imported = _imported_modules(path)
        assert not any(_matches(m, (store, "app.netobs.reports")) for m in imported), path.name
        assert "app.netobs.filelock" not in imported, path.name


def test_only_the_labels_module_knows_the_labels_directory() -> None:
    holders = {
        path.name for path in _NETOBS.rglob("*.py") if "LABELS_DIR" in path.read_text("utf-8")
    }
    assert holders == {"labels.py"}
    for command in _IMPORT_COMMANDS:
        offending = [m for m in _imported_modules(command) if _matches(m, ("app.netobs.labels",))]
        assert offending == [], command.name


def test_the_reader_imports_nothing_that_can_write_or_reach_the_network() -> None:
    forbidden = ("socket", "ssl", "urllib", "http", "subprocess", "shutil", "tempfile")
    for module in _imported_modules(_NETOBS / "reader.py"):
        assert not _matches(module, forbidden), module
    source = (_NETOBS / "reader.py").read_text("utf-8")
    for call in (".write_text(", ".write_bytes(", ".mkdir(", ".unlink(", ".rename(", "open("):
        assert call not in source, call


def test_only_the_reports_module_knows_the_reports_directory_and_no_command_imports_it() -> None:
    """ADR-0018 amendment (18H): the report writer is one module; the import and assessment
    commands never import it, and it imports nothing that can reach the network (the first test)."""
    holders = {
        path.name for path in _NETOBS.rglob("*.py") if "REPORTS_DIR" in path.read_text("utf-8")
    }
    assert holders == {"reports.py"}
    for command in _IMPORT_COMMANDS:
        offending = [m for m in _imported_modules(command) if _matches(m, ("app.netobs.reports",))]
        assert offending == [], command.name


def test_only_the_assessment_command_and_the_scan_hand_off_write_assessments() -> None:
    """ADR-0018 amendment (18F), extended by ADR-0032 D6 (Phase 19C): the assessment writer is
    reached only by the assessment command and by the scan runner's hand-off module (and by tests);
    the API reads a saved assessment through ``reader`` and never writes one itself."""
    writer = "app.netobs.assess.store"
    importers = {
        path.resolve()
        for root in (_APP, _SCRIPTS)
        for path in root.rglob("*.py")
        if any(_matches(m, (writer,)) for m in _imported_modules(path))
    }
    assert importers == {
        (_SCRIPTS / "assess_network_observations.py").resolve(),
        (_APP / "netscan" / "handoff.py").resolve(),
    }
