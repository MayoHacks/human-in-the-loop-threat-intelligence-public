"""Only the dedicated fetch package and its CLI may import networking modules."""

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[3]
APP = BACKEND / "app"
PUBLICDATA = APP / "publicdata"
FETCH_PACKAGE = APP / "publicdata_fetch"
FETCH_COMMAND = BACKEND / "scripts" / "fetch_public_dataset.py"
SUMMARY_COMMAND = BACKEND / "scripts" / "summarize_public_dataset.py"
ASSESS = APP / "netobs" / "assess"
ALLOWED = {  # 18D: parsed records only, except the one read-only snapshot loader
    ASSESS / "matching.py": {"app.publicdata.records"},
    ASSESS / "compose.py": {"app.publicdata.records"},
    ASSESS / "runner.py": {"app.publicdata.records", "app.publicdata.loader", "app.publicdata.nvd"},
    # 19A: the prebuilt index reads the same snapshots, read-only, and nothing more
    ASSESS / "prebuilt_index.py": {
        "app.publicdata.records",
        "app.publicdata.loader",
        "app.publicdata.nvd",
    },
}
ALLOWED[APP / "realeval" / "sources.py"] = {  # 17B: the evaluation's read-only snapshot reader
    "app.publicdata.kev",
    "app.publicdata.loader",
    "app.publicdata.nvd",
    "app.publicdata.records",
}
NETWORK = ("urllib", "ssl", "socket", "http")


def _imports(path: Path) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def _network_imports(path: Path) -> set[str]:
    return {
        module
        for module in _imports(path)
        if any(module == name or module.startswith(name + ".") for name in NETWORK)
    }


def test_publicdata_has_no_network_imports() -> None:
    assert all(not _network_imports(path) for path in PUBLICDATA.glob("*.py"))


def test_only_fetch_package_and_fetch_command_import_network_modules() -> None:
    paths = list(APP.rglob("*.py")) + [
        path for path in (FETCH_COMMAND, SUMMARY_COMMAND) if path.exists()
    ]
    offenders = [
        path.relative_to(BACKEND).as_posix()
        for path in paths
        if path != FETCH_COMMAND
        and not path.is_relative_to(FETCH_PACKAGE)
        and _network_imports(path)
    ]
    assert offenders == []
    assert _network_imports(FETCH_COMMAND)


def test_publicdata_boundary_allows_only_the_fetch_package_and_commands() -> None:
    offenders: list[str] = []
    for path in sorted(APP.rglob("*.py")):
        if path.is_relative_to(PUBLICDATA) or path.is_relative_to(FETCH_PACKAGE):
            continue
        allowed = ALLOWED.get(path, set())
        if any(
            (module == "app.publicdata" or module.startswith("app.publicdata."))
            and module not in allowed
            for module in _imports(path)
        ):
            offenders.append(path.relative_to(APP).as_posix())
    assert offenders == []
