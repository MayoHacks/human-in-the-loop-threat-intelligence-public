"""No application code makes a persistent local data folder with ``tempfile.mkdtemp``.

On Windows, ``tempfile.mkdtemp`` gives the new folder a private permission list. For an
administrator-group account running in a normal window, the folder a build then renamed into place
(the pre-built vulnerability index) ended up unreadable by its own owner, so every assessment
silently fell back to the slow path (found in the first real run of the scan button, 2026-12-11).
A plain ``mkdir`` inherits the parent folder's permissions, like every other local data folder.
Temporary files (``mkstemp``) are not folders and are not affected.
"""

import ast
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[2]


def _calls_to_mkdtemp(path: Path) -> list[int]:
    tree = ast.parse(path.read_text("utf-8"))
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name == "mkdtemp":
                lines.append(node.lineno)
    return lines


def test_no_application_or_script_module_calls_mkdtemp() -> None:
    offenders = {
        f"{path.relative_to(_BACKEND)}:{line}"
        for root in (_BACKEND / "app", _BACKEND / "scripts")
        for path in root.rglob("*.py")
        for line in _calls_to_mkdtemp(path)
    }
    assert offenders == set()


def test_the_check_itself_detects_a_call(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text("import tempfile\nx = tempfile.mkdtemp()\n", encoding="utf-8")
    assert _calls_to_mkdtemp(sample) == [2]
    sample.write_text("import tempfile\n# tempfile.mkdtemp is mentioned here\n", encoding="utf-8")
    assert _calls_to_mkdtemp(sample) == []
