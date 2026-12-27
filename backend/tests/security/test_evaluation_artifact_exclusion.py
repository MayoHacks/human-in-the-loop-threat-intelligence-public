"""Generated evaluation artifacts must never be tracked by Git (ADR-0011).

Phase 4A's benchmark/report artifacts are always reproducible from a dataset
manifest's seed and a benchmark run's recorded config (see
``docs/evaluation.md``), so nothing under ``backend/.artifacts/`` is ever
committed. This is a static, always-runnable check -- it does not require
that directory to exist (no Phase 4A code writes to it yet), only that Git
is configured to ignore it if and when something does.
"""

import subprocess
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ARTIFACT_DIR = _REPO_ROOT / "backend" / ".artifacts"


def test_gitignore_excludes_the_evaluation_artifact_directory() -> None:
    gitignore_text = (_REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "backend/.artifacts/" in gitignore_text


def test_evaluation_artifact_directory_is_not_tracked_by_git() -> None:
    result = subprocess.run(
        ["git", "ls-files", "backend/.artifacts"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "", (
        "backend/.artifacts/ has tracked files in Git -- generated evaluation "
        "artifacts must never be committed:\n" + result.stdout
    )


def test_evaluation_artifact_directory_is_git_ignored_if_present() -> None:
    if not _ARTIFACT_DIR.exists():
        return
    result = subprocess.run(
        ["git", "check-ignore", "--quiet", str(_ARTIFACT_DIR)],
        cwd=_REPO_ROOT,
        check=False,
    )
    assert result.returncode == 0, "backend/.artifacts/ exists on disk but is not git-ignored"
