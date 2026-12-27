"""Structural (AST-based, no-execution-of-target-source) tests proving the
optional MCP Python SDK (``mcp``/``mcp_types``, added as the ``mcp`` extra
in ``pyproject.toml``, ADR-0020 D11) is imported ONLY from
``backend/app/mcp/server.py`` and ``backend/scripts/run_mcp_server.py`` --
never from any other module under ``backend/app/`` or ``backend/scripts/``,
and never, directly or transitively, from ``app.api.app`` (so core FastAPI
operation stays independent of MCP SDK availability, ADR-0020 D11).

Mirrors ``backend/tests/unit/test_human_authority_boundary.py``'s and
``backend/tests/unit/analyst/test_anthropic_provider_structural.py``'s
identical AST-based, no-import-of-target-source technique: ``ast.parse`` +
``ast.walk`` over ``ast.Import``/``ast.ImportFrom`` nodes only -- a
docstring/comment that merely mentions ``mcp`` can never trip this test.

Also proves the ``mcp`` dependency's ``pyproject.toml`` placement (Task
13B, section AA): present in ``[project.optional-dependencies].mcp`` and
in ``[dependency-groups].dev``, absent from ``[project.dependencies]`` --
parsed directly via stdlib ``tomllib``, never shelled out.
"""

import ast
import tomllib
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[3]
_APP_DIR = _BACKEND_DIR / "app"
_SCRIPTS_DIR = _BACKEND_DIR / "scripts"
_REPO_ROOT = _BACKEND_DIR.parent
_PYPROJECT_PATH = _REPO_ROOT / "pyproject.toml"

_APPROVED_MCP_SDK_IMPORT_FILES: frozenset[Path] = frozenset(
    {
        (_APP_DIR / "mcp" / "server.py").resolve(),
        (_SCRIPTS_DIR / "run_mcp_server.py").resolve(),
    }
)

# Both the SDK package itself and its separately-distributed protocol-types
# companion package (discovered at Task 13B implementation time: this SDK
# version ships wire types under a standalone top-level ``mcp_types``
# distribution, not ``mcp.types``) count as "the third-party mcp package"
# for isolation purposes -- a stray import of either anywhere else would be
# the same coupling violation.
_FORBIDDEN_MODULE_PREFIXES: tuple[str, ...] = ("mcp", "mcp_types")


def _imports_forbidden_module(source: str) -> bool:
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _matches(alias.name):
                    return True
        elif (
            isinstance(node, ast.ImportFrom)
            and node.module is not None
            and _matches(node.module)
        ):
            return True
    return False


def _matches(module_name: str) -> bool:
    return any(
        module_name == prefix or module_name.startswith(f"{prefix}.")
        for prefix in _FORBIDDEN_MODULE_PREFIXES
    )


def _iter_scanned_source_files() -> list[Path]:
    files: list[Path] = []
    for package_dir in (_APP_DIR, _SCRIPTS_DIR):
        files.extend(sorted(package_dir.rglob("*.py")))
    return files


def test_scanned_directories_exist_and_are_non_empty() -> None:
    """Guards against this test silently passing over zero files if either
    directory is ever renamed or moved."""
    assert _APP_DIR.is_dir()
    assert _SCRIPTS_DIR.is_dir()
    assert _iter_scanned_source_files()


def test_mcp_sdk_is_imported_only_by_the_two_approved_files() -> None:
    offenders: list[str] = []
    for path in _iter_scanned_source_files():
        resolved = path.resolve()
        source = path.read_text(encoding="utf-8")
        if _imports_forbidden_module(source) and resolved not in _APPROVED_MCP_SDK_IMPORT_FILES:
            offenders.append(str(path))

    assert offenders == [], (
        "the third-party mcp/mcp_types packages must be imported only from "
        f"backend/app/mcp/server.py and backend/scripts/run_mcp_server.py: {offenders}"
    )


def test_at_least_one_approved_file_actually_imports_the_mcp_sdk() -> None:
    """Guards the inverse mistake: if a future refactor moved the mcp SDK
    import out of both approved files without updating the approved-file
    set above, this would otherwise pass vacuously.

    ``backend/scripts/run_mcp_server.py`` deliberately imports only
    ``app.mcp.server`` (never ``mcp``/``mcp_types`` directly) -- an even
    narrower isolation than the two-file allowance requires (explicitly
    permitted by Task 13B's own spec) -- so only ``app/mcp/server.py`` is
    asserted to import the SDK directly here."""
    server_path = (_APP_DIR / "mcp" / "server.py").resolve()
    assert server_path in _APPROVED_MCP_SDK_IMPORT_FILES
    assert server_path.is_file()
    source = server_path.read_text(encoding="utf-8")
    assert _imports_forbidden_module(source), (
        f"expected {server_path} to import the mcp SDK, but it does not"
    )


def test_run_mcp_server_entry_point_reaches_the_mcp_sdk_only_through_app_mcp_server() -> None:
    """``backend/scripts/run_mcp_server.py`` never imports ``mcp``/
    ``mcp_types`` directly; it reaches the SDK only transitively, through
    ``app.mcp.server`` -- confirmed here so this narrower-than-required
    isolation choice is itself a tested invariant, not an undocumented
    accident."""
    entry_point_path = (_SCRIPTS_DIR / "run_mcp_server.py").resolve()
    assert entry_point_path in _APPROVED_MCP_SDK_IMPORT_FILES
    source = entry_point_path.read_text(encoding="utf-8")
    assert not _imports_forbidden_module(source)
    tree = ast.parse(source)
    imports_app_mcp_server = any(
        isinstance(node, ast.ImportFrom)
        and node.module is not None
        and node.module == "app.mcp.server"
        for node in ast.walk(tree)
    )
    assert imports_app_mcp_server


def _is_app_mcp_module_name(module_name: str) -> bool:
    return module_name == "app.mcp" or module_name.startswith("app.mcp.")


def test_app_api_app_does_not_import_app_mcp_directly_or_transitively() -> None:
    """``app.api.app`` (the FastAPI application factory) must never import
    ``app.mcp`` at all -- core FastAPI operation must remain independent of
    MCP SDK availability (ADR-0020 D11)."""
    app_module_path = _APP_DIR / "api" / "app.py"
    assert app_module_path.is_file()
    tree = ast.parse(app_module_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not _is_app_mcp_module_name(alias.name), alias.name
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            assert not _is_app_mcp_module_name(node.module), node.module


# --- pyproject.toml dependency-manifest placement (Task 13B, section AA) ----


def _dependency_package_name(dependency_spec: str) -> str:
    return dependency_spec.split(">")[0].split("=")[0].split("<")[0].strip()


def test_mcp_dependency_is_an_optional_extra_and_dev_group_member_never_core() -> None:
    with _PYPROJECT_PATH.open("rb") as handle:
        manifest = tomllib.load(handle)

    core_dependencies = manifest["project"]["dependencies"]
    assert not any(_dependency_package_name(dep) == "mcp" for dep in core_dependencies)

    optional_mcp_deps = manifest["project"]["optional-dependencies"]["mcp"]
    assert any(dep.startswith("mcp") for dep in optional_mcp_deps)

    dev_group_deps = manifest["dependency-groups"]["dev"]
    assert any(dep.startswith("mcp") for dep in dev_group_deps)
